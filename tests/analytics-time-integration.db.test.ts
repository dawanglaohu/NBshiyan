import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import { after, before, beforeEach, describe, test } from 'node:test';
import { PrismaClient } from '@prisma/client';
import { createConsentPost } from '../src/app/api/analytics/consent/post';
import { createEventsPost } from '../src/app/api/analytics/events/post';
import { shiftLocalDate } from '../src/lib/analytics/aggregate-plan';
import { siteDayUtcBounds } from '../src/lib/analytics/day-boundaries';
import { CONSENT_VERSION } from '../src/lib/consent';
import { AnalyticsReceiptDTOSchema, AnalyticsSettingsUpdateDTOSchema } from '../src/lib/contracts/analytics';
import { AppErrorDTOSchema } from '../src/lib/contracts/errors';
import { StatsDTOSchema, type StatsDTO, type StatsSource } from '../src/lib/contracts/ops';
import { runDailyAggregateRound } from '../src/lib/server/analytics/aggregate';
import { createRetentionCandidateRepo } from '../src/lib/server/analytics/retention-plan';
import { createAnalyticsSettingsService, handlePatchAnalyticsSettings } from '../src/lib/server/analytics/settings';
import { createJobServices } from '../src/lib/server/composition';
import { loadServerConfig } from '../src/lib/server/config';
import type { FinalResponse } from '../src/lib/server/http/metrics';
import { createJobLeaseRepo } from '../src/lib/server/jobs/lease-repo';
import { ANALYTICS_AGGREGATE_KEY, createOperationsHandler } from '../src/lib/server/jobs/registry';
import { createStatsService, handleGetStats } from '../src/lib/server/ops/stats-service';

const dedicated = process.env.M7T3_TEST_DATABASE_URL;
if (process.env.M7T3_REQUIRE_DATABASE === 'true' && !dedicated) {
  throw new Error('M7T3_TEST_DATABASE_URL is required');
}
const schema = 'm7t3_' + randomUUID().replaceAll('-', '');
const databaseUrl = dedicated ? isolatedUrl(dedicated) : undefined;

function isolatedUrl(value: string): URL {
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error('Invalid M7T3_TEST_DATABASE_URL');
  }
  if (!['postgres:', 'postgresql:'].includes(parsed.protocol)
      || !['127.0.0.1', 'localhost', '[::1]'].includes(parsed.hostname)
      || !/^\/m7t3_analytics_db(?:_[a-z0-9]+)?$/.test(parsed.pathname)
      || parsed.searchParams.has('schema')) {
    throw new Error('Use a dedicated local m7t3_analytics_db database without a schema parameter');
  }
  parsed.search = '';
  parsed.searchParams.set('schema', schema);
  parsed.searchParams.set('connection_limit', '5');
  return parsed;
}

const tz = 'America/New_York';
const revision = 2;
const cronSecret = 'm7t3-test-only-operations-secret';
const secret = Buffer.alloc(32, 7);
const origin = process.env.APP_ORIGIN ?? 'http://localhost:3100';
const env = { APP_ENV: 'test', APP_ORIGIN: origin };
const config = loadServerConfig(env);
const gate = { user: { id: 'm7t3-analytics-admin', role: 'ADMIN' as const } };
const statsSources = 'page_views,visitors,product_views,model_starts,model_successes,model_failures,mean_load_duration_ms';
const counter = {
  async recordFinalResponse<T>(response: FinalResponse<T>) {
    return { ...response, recorded: false };
  },
};

function jsonRequest(path: string, method: 'POST' | 'PATCH', body: unknown, headers: Record<string, string> = {}) {
  return new Request(origin + path, {
    method,
    headers: { origin, 'content-type': 'application/json', ...headers },
    body: JSON.stringify(body),
  });
}

function pageView(occurredAt: string) {
  return {
    eventId: randomUUID(), navigationId: randomUUID(), occurredAt,
    kind: 'page_view', locale: 'en', path: '/en',
  };
}

function source(dto: StatsDTO, name: StatsSource) {
  const item = dto.sources.find((entry) => entry.source === name);
  assert.ok(item, `Missing stats source ${name}`);
  return item;
}

describe('M7-T3: isolated PostgreSQL with production analytics HTTP handlers', {
  skip: !databaseUrl && 'M7T3_TEST_DATABASE_URL not provided',
  timeout: 120_000,
}, () => {
  let db: PrismaClient;
  let created = false;
  let now: Date;
  const clock = () => now;

  before(async () => {
    assert.ok(databaseUrl);
    db = new PrismaClient({ datasources: { db: { url: databaseUrl.toString() } } });
    const [connection] = await db.$queryRaw<{ database: string; version: number }[]>`
      SELECT current_database() AS database, current_setting('server_version_num')::int AS version
    `;
    assert.ok(connection);
    assert.equal(connection.database, databaseUrl.pathname.slice(1));
    assert.equal(Math.trunc(connection.version / 10_000), 17);
    await db.$executeRawUnsafe(`CREATE SCHEMA "${schema}"`);
    created = true;
    const cli = createRequire(import.meta.url).resolve('prisma/build/index.js');
    execFileSync(process.execPath, [cli, 'db', 'push', '--skip-generate'], {
      env: { ...process.env, DATABASE_URL: databaseUrl.toString() },
      timeout: 60_000,
      stdio: 'pipe',
    });
    const [scope] = await db.$queryRaw<{ schema: string }[]>`SELECT current_schema() AS schema`;
    assert.equal(scope?.schema, schema);
    await db.user.create({ data: {
      ...gate.user, email: 'm7t3-admin@example.test', name: 'M7-T3 stats fixture', passwordHash: 'unused-by-handler-tests',
    } });
  });

  after(async () => {
    if (!db) return;
    try {
      if (created) await db.$executeRawUnsafe(`DROP SCHEMA "${schema}" CASCADE`);
    } finally {
      await db.$disconnect();
    }
  });

  beforeEach(async () => {
    await db.$transaction([
      db.analyticsDaily.deleteMany(), db.analyticsAggregateDayState.deleteMany(), db.analyticsDayChange.deleteMany(),
      db.analyticsDailyRollup.deleteMany(), db.analyticsRollupDay.deleteMany(), db.analyticsEvent.deleteMany(),
      db.siteSetting.deleteMany(), db.jobState.deleteMany(),
    ]);
    now = new Date('2026-04-15T12:00:00.000Z');
    await db.siteSetting.create({ data: {
      key: 'analytics.settings',
      value: { timezone: tz, timezoneRevision: revision, version: 1, changedAt: now.toISOString(), updatedBy: null },
    } });
  });

  async function consentCookie() {
    const consent = createConsentPost({ db, config, env, secret, clock });
    const response = await consent(jsonRequest('/api/analytics/consent', 'POST', { analytics: true, consentVersion: CONSENT_VERSION }));
    assert.equal(response.status, 200);
    const cookie = response.headers.get('set-cookie')?.split(';')[0];
    assert.ok(cookie?.startsWith('pj_analytics=') && cookie);
    return cookie;
  }

  function ingest(cookie: string, events: unknown[]) {
    return createEventsPost({ db, config, env, secret, clock })(
      jsonRequest('/api/analytics/events', 'POST', { events }, { cookie }),
    );
  }

  async function stats(from: string, to = from, query: Record<string, string> = {}, legacyBefore?: string, readDb = db) {
    const search = new URLSearchParams({ from, to, sources: statsSources, ...query });
    const response = await handleGetStats(new Request(origin + '/api/admin/stats?' + search), gate, {
      stats: createStatsService({
        db: readDb, clock, analyticsConfigured: () => true, aggregateJobRegistered: () => true,
        resolveLegacyBefore: () => legacyBefore ?? null,
      }),
      apiCounter: counter,
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('cache-control'), 'private, no-store');
    return StatsDTOSchema.parse(await response.json());
  }

  async function operations(jobKey: string = ANALYTICS_AGGREGATE_KEY, dryRun?: boolean, expectedStatus = 200) {
    const handler = createOperationsHandler({
      services: createJobServices({ db, clock, deleteAuthorized: false }).jobs,
      secret: cronSecret, clock,
    });
    const response = await handler(jsonRequest('/api/admin/cron/operations', 'POST', { jobKey, dryRun }, {
      authorization: 'Bearer ' + cronSecret,
    }));
    assert.equal(response.status, expectedStatus);
    return response.json() as Promise<{ status?: string; error?: string; counts?: { candidateCount: number; deletedCount: number } }>;
  }

  async function seedDaily(day: string, pageViews: number, expiresAt = '2027-04-08T04:00:00.000Z') {
    return db.analyticsDaily.create({ data: {
      localDate: day, timezoneRevision: revision, timezone: tz, dimension: 'site', visitors: pageViews, pageViews,
      productViews: 0, chatStarts: 0, modelStarts: 0, modelSuccesses: 0, modelFailures: 0,
      durationMsSum: 0n, loadDurationSamples: 0, aggregatedAt: now, expiresAt: new Date(expiresAt),
    } });
  }

  const transitions = [
    { day: '2026-03-08', start: '2026-03-08T05:00:00.000Z', end: '2026-03-09T04:00:00.000Z',
      middle: ['2026-03-08T06:59:59.999Z', '2026-03-08T07:00:00.000Z'], hours: 23 },
    { day: '2026-11-01', start: '2026-11-01T04:00:00.000Z', end: '2026-11-02T05:00:00.000Z',
      middle: ['2026-11-01T05:30:00.000Z', '2026-11-01T06:30:00.000Z'], hours: 25 },
  ];
  for (const { day, start, end, middle, hours } of transitions) {
    test(`E-56: ${hours}h New York day includes the start, excludes next midnight, and accepts exactly 48h late`, async () => {
      const bounds = siteDayUtcBounds(day, tz);
      assert.deepEqual([bounds.startUtc, bounds.endUtc], [start, end]);
      assert.equal(Date.parse(end) - Date.parse(start), hours * 3_600_000);
      const previous = shiftLocalDate(day, -1);
      const next = shiftLocalDate(day, 1);
      const beforeStart = new Date(Date.parse(start) - 1).toISOString();
      const beforeEnd = new Date(Date.parse(end) - 1).toISOString();
      now = new Date(Date.parse(end) + 60_000);
      const cookie = await consentCookie();
      const events = [beforeStart, start, ...middle, beforeEnd, end].map(pageView);
      const first = await ingest(cookie, events);
      assert.equal(first.status, 200);
      assert.deepEqual(AnalyticsReceiptDTOSchema.parse(await first.json()).acceptedIds, events.map(({ eventId }) => eventId));
      assert.equal((await operations()).status, 'SUCCEEDED');
      for (const [date, count] of [[previous, 1], [day, 4], [next, 1]] as const) {
        const pages = source(await stats(date), 'page_views');
        assert.deepEqual([pages.value, pages.coverage, pages.timezone, pages.timezoneRevision], [count, 'full', tz, revision]);
      }

      now = new Date(Date.parse(start) + 48 * 3_600_000);
      const edge = pageView(start);
      const late = await ingest(cookie, [edge]);
      assert.equal(late.status, 200);
      assert.deepEqual(AnalyticsReceiptDTOSchema.parse(await late.json()).acceptedIds, [edge.eventId]);
      const rejected = await ingest(cookie, [pageView(beforeStart)]);
      assert.equal(rejected.status, 400);
      assert.equal(AppErrorDTOSchema.parse(await rejected.json()).error, 'event_time_out_of_range');
      assert.equal(await db.analyticsEvent.count(), 7);
      assert.equal(source(await stats(day), 'page_views').coverage, 'partial');
      assert.equal((await operations()).status, 'SUCCEEDED');
      const updated = source(await stats(day), 'page_views');
      assert.deepEqual([updated.value, updated.coverage, updated.timezoneRevision], [5, 'full', revision]);
      assert.equal(updated.dataThrough, now.toISOString());
    });
  }

  test('E-81: a newer operations round wins the expired lease and the old round cannot publish', async () => {
    const start = '2026-04-15T11:00:00.000Z';
    const today = '2026-04-15';
    const cookie = await consentCookie();
    assert.equal((await ingest(cookie, [pageView(start)])).status, 200);
    assert.equal((await operations()).status, 'SUCCEEDED');
    const old = await createJobLeaseRepo({ db, clock }).claim({ key: ANALYTICS_AGGREGATE_KEY, owner: 'm7t3-expired' });
    assert.ok(old.acquired);
    assert.equal(old.timezoneRevision, revision);
    assert.equal((await operations(ANALYTICS_AGGREGATE_KEY, undefined, 409)).error, 'job_busy');
    assert.equal(source(await stats(today), 'page_views').value, 1);

    const oldCutoff = now;
    let publishedDuringRead = false;
    const observedDb = db.$extends({
      query: {
        analyticsDaily: {
          async findMany({ args, query }) {
            const rows = await query(args);
            assert.equal(args.where?.timezoneRevision, revision);
            assert.equal(publishedDuringRead, false);
            now = new Date(old.lockedUntil);
            assert.equal((await ingest(cookie, [pageView(now.toISOString())])).status, 200);
            assert.equal((await operations()).status, 'SUCCEEDED');
            publishedDuringRead = true;
            return rows;
          },
        },
      },
    });
    // The new publish occurs after the GET reads the day rows and before it reads
    // JobState and markers. A mixed snapshot would mark the previous PV partial.
    const inFlight = source(await stats(today, today, {}, undefined, observedDb as unknown as PrismaClient), 'page_views');
    assert.equal(publishedDuringRead, true);
    assert.deepEqual([inFlight.value, inFlight.coverage, inFlight.lastSucceededAt], [1, 'full', oldCutoff.toISOString()]);
    const job = () => db.jobState.findUniqueOrThrow({ where: { key: ANALYTICS_AGGREGATE_KEY } });
    const watermark = () => db.analyticsRollupDay.findUniqueOrThrow({ where: { siteDate: today } });
    const daily = () => db.analyticsDaily.findMany({ orderBy: [{ localDate: 'asc' }, { dimension: 'asc' }] });
    const published = await job();
    const complete = await watermark();
    const metrics = await daily();
    assert.equal(published.generation, old.generation + 1);
    assert.equal(published.lastSucceededAt?.toISOString(), now.toISOString());
    assert.equal(complete.eventCount, 2);
    assert.equal(complete.timezoneRevision, revision);
    const siteDay = metrics.find((row) => row.localDate === today && row.dimension === 'site');
    assert.equal(siteDay?.expiresAt.toISOString(), '2027-05-15T04:00:00.000Z');

    const late = await runDailyAggregateRound({
      db, now: oldCutoff, clock, siteTimezone: tz, timezoneRevision: old.timezoneRevision,
      currentDate: today, baseDates: [today], generation: old.generation, leaseOwner: 'm7t3-expired',
    });
    assert.deepEqual([late.status, late.errorCode, late.committed], ['failed', 'version_conflict', []]);
    assert.deepEqual(await job(), published);
    assert.deepEqual(await watermark(), complete);
    assert.deepEqual(await daily(), metrics);
    const readback = source(await stats(today), 'page_views');
    assert.deepEqual([readback.value, readback.coverage, readback.lastSucceededAt], [2, 'full', now.toISOString()]);
  });

  test('E-48/E-56: staged aggregation, marker defaults and old row timezone survive a settings revision', async () => {
    const modern = '2026-03-08';
    const legacy = '2026-03-07';
    const cutover = '2026-03-09';
    await seedDaily(modern, 3);
    await db.analyticsAggregateDayState.create({ data: {
      localDate: modern, timezoneRevision: revision, timezone: tz, markerVersions: { '2026-03-08': '1' },
    } });
    for (const [siteDate, count] of [[legacy, 7], [modern, 99]] as const) {
      await db.analyticsDailyRollup.create({ data: { siteDate, kind: 'page_view', locale: 'en', count, uniqueBrowsers: 1 } });
      await db.analyticsRollupDay.create({ data: { siteDate, timezoneRevision: revision, eventCount: count, completedAt: now } });
    }
    await db.analyticsDayChange.createMany({ data: [
      { utcDate: '2026-03-07', version: 9n }, { utcDate: '2026-03-08', version: 1n },
    ] });
    assert.equal(source(await stats(legacy, modern, {}, cutover), 'page_views').value, 10);
    assert.equal(source(await stats(legacy, modern), 'page_views').value, 3);
    assert.equal(source(await stats(modern), 'page_views').coverage, 'full');

    const settings = await handlePatchAnalyticsSettings(
      jsonRequest('/api/admin/settings/analytics', 'PATCH', { timezone: 'Asia/Tokyo', expectedVersion: 1 }),
      gate,
      { analyticsSettings: createAnalyticsSettingsService({ db, clock }), apiCounter: counter },
    );
    assert.equal(settings.status, 200);
    const update = AnalyticsSettingsUpdateDTOSchema.parse(await settings.json());
    assert.equal(update.timezoneRevision, revision + 1);
    assert.equal(update.recomputableFrom, '2026-03-16T15:00:00.000Z');
    const pending = await stats(legacy, modern, {}, cutover);
    assert.equal(pending.recomputableFrom, update.recomputableFrom);
    const pendingPages = source(pending, 'page_views');
    assert.deepEqual(
      [pendingPages.state, pendingPages.value, pendingPages.coverage, pendingPages.timezone, pendingPages.timezoneRevision],
      ['no_data', null, 'unavailable', 'Asia/Tokyo', revision + 1],
    );

    assert.equal((await operations()).status, 'SUCCEEDED');
    const current = await stats(legacy, modern, {}, cutover);
    assert.equal(current.recomputableFrom, null);
    assert.equal(source(current, 'page_views').value, null);
    assert.equal(await db.analyticsDaily.count({ where: { localDate: { lte: modern }, timezoneRevision: revision + 1 } }), 0);

    const old = { timezoneRevision: String(revision) };
    const prior = source(await stats(modern, modern, old), 'page_views');
    assert.deepEqual([prior.timezone, prior.timezoneRevision, prior.value, prior.coverage], [tz, revision, 3, 'full']);
    await db.analyticsDayChange.create({ data: { utcDate: '2026-03-09', version: 1n } });
    assert.equal(source(await stats(modern, modern, old), 'page_views').coverage, 'partial');
    await db.analyticsDayChange.update({ where: { utcDate: '2026-03-09' }, data: { version: 0n } });
    assert.equal(source(await stats(modern, modern, old), 'page_views').coverage, 'full');
  });

  test('E-63: a consented start without a terminal contributes to rate and contributes zero duration samples', async () => {
    const cookie = await consentCookie();
    const date = '2026-04-15';
    const visit = pageView(now.toISOString());
    const slug = 'corrugated-boxes';
    const starter = (viewId: string) => ({ ...visit, eventId: randomUUID(), kind: 'model_view_start',
      path: '/en/products', productSlug: slug, viewId });
    const first = starter(randomUUID());
    assert.equal((await ingest(cookie, [first])).status, 200);
    assert.equal((await operations()).status, 'SUCCEEDED');
    const product = { productSlug: slug };
    const zero = await stats(date, date, product);
    assert.deepEqual(zero.modelSuccessRate, { value: 0, coverage: 'full' });
    assert.deepEqual([source(zero, 'mean_load_duration_ms').value, source(zero, 'mean_load_duration_ms').loadDurationSamples], [null, 0]);

    const second = starter(randomUUID());
    const success = { ...second, eventId: randomUUID(), kind: 'model_load_success', durationMs: 500 };
    assert.equal((await ingest(cookie, [second, success])).status, 200);
    assert.equal((await operations()).status, 'SUCCEEDED');
    const mixed = await stats(date, date, product);
    assert.deepEqual(mixed.modelSuccessRate, { value: 0.5, coverage: 'full' });
    assert.deepEqual([source(mixed, 'mean_load_duration_ms').value, source(mixed, 'mean_load_duration_ms').loadDurationSamples], [500, 1]);
    assert.deepEqual([source(mixed, 'page_views').state, source(mixed, 'page_views').value], ['no_data', null]);
  });

  test('E-48/E-88: exact 30-day and 13-month candidates remain intact without a deletion grant', async () => {
    now = new Date('2026-11-02T05:00:00.000Z');
    const edge = Date.parse('2026-10-03T05:00:00.000Z');
    await db.analyticsEvent.createMany({ data: [-1, 0, 1].map((offset) => ({
      eventId: 'retention-' + offset, semanticKey: 'retention-key-' + offset, payloadHash: 'synthetic',
      browserHash: 'isolated-browser', kind: 'page_view', locale: 'en', path: '/en',
      occurredAt: new Date('2026-10-02T22:00:00.000Z'), receivedAt: new Date(edge + offset),
    })) });
    await seedDaily('2025-10-01', 1, '2026-11-01T04:00:00.000Z');
    await seedDaily('2025-10-02', 2, '2026-11-02T05:00:00.000Z');
    await seedDaily('2025-10-03', 3, '2026-11-03T05:00:00.000Z');
    const candidateRepo = createRetentionCandidateRepo({ db, now, siteTimezone: tz });
    const counts = await candidateRepo.counts();
    assert.deepEqual([counts.events, counts.daily, counts.totalAll], [2, 2, 4]);
    assert.deepEqual(await candidateRepo.eventIds(10), ['retention--1', 'retention-0']);
    const raw = () => db.analyticsEvent.findMany({ orderBy: { receivedAt: 'asc' } });
    const daily = () => db.analyticsDaily.findMany({ orderBy: { localDate: 'asc' } });
    const originalRaw = await raw();
    const originalDaily = await daily();
    assert.ok(originalDaily.every((row) => !('browserHash' in row) && !('viewId' in row) && !('eventId' in row)));

    const dry = await operations('analytics-retention');
    assert.deepEqual([dry.status, dry.counts?.candidateCount, dry.counts?.deletedCount], ['SUCCEEDED', 2, 0]);
    const denied = await operations('analytics-retention', false);
    assert.deepEqual([denied.status, denied.counts?.candidateCount, denied.counts?.deletedCount], ['FAILED', 2, 0]);
    const state = await db.jobState.findUniqueOrThrow({ where: { key: 'analytics-retention' } });
    assert.equal(state.lastErrorCode, 'forbidden');
    assert.deepEqual(await raw(), originalRaw);
    assert.deepEqual(await daily(), originalDaily);
    assert.equal(source(await stats('2025-10-02'), 'page_views').value, null);
    assert.equal(source(await stats('2025-10-03'), 'page_views').value, 3);
    const replay = await ingest(await consentCookie(), [pageView('2026-10-02T22:00:00.000Z')]);
    assert.equal(replay.status, 400);
    assert.equal(AppErrorDTOSchema.parse(await replay.json()).error, 'event_time_out_of_range');
    assert.deepEqual(await raw(), originalRaw);
  });
});
