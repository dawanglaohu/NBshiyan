import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { PrismaClient, type AnalyticsEvent } from '@prisma/client';
import type { Locator, Page } from '@playwright/test';
import { authenticator } from 'otplib';
import { siteDayUtcBounds, siteLocalDate } from '../src/lib/analytics/day-boundaries';
import { StatsDTOSchema, type StatsDTO, type StatsSource } from '../src/lib/contracts/ops';
import { AUTH_ROUTES } from '../src/lib/navigation/routes';
import { BASE } from './base-url';
import { expect, readResponseJson, test } from './fixtures';
import { E2E_TOTP } from './shared-admin';

const enabled = process.env.M7T3_E2E === '1';
const databaseName = enabled ? requireIsolatedDatabase() : undefined;
const origin = new URL(BASE).origin;
const productLink = '[data-testid="products-link"]:visible';
const homeLink = '[data-testid="home-link"]:visible';
const modelAsset = /\/models\/[^?]+\.glb(?:\?.*)?$/;
const coreKinds = {
  page_views: 'page_view',
  product_views: 'product_view',
  model_starts: 'model_view_start',
  model_successes: 'model_load_success',
  model_failures: 'model_load_failure',
} as const;

function requireIsolatedDatabase() {
  let url: URL;
  try {
    url = new URL(process.env.DATABASE_URL ?? '');
  } catch {
    throw new Error('M7T3_E2E requires a dedicated local PostgreSQL URL');
  }
  if (!['postgres:', 'postgresql:'].includes(url.protocol)
      || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
      || !/^\/m7t3_analytics_e2e(?:_[a-z0-9]+)?$/.test(url.pathname)
      || url.searchParams.has('schema')) {
    throw new Error('M7T3_E2E requires a fresh m7t3_analytics_e2e database without a schema parameter');
  }
  return url.pathname.slice(1);
}

function source(dto: StatsDTO, name: StatsSource) {
  const item = dto.sources.find((entry) => entry.source === name);
  if (!item) throw new Error(`Missing stats source: ${name}`);
  return item;
}

function watchPosts(page: Page) {
  const eventIds = new Set<string>();
  let requests = 0;
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.origin !== origin || url.pathname !== '/api/analytics/events' || request.method() !== 'POST') return;
    requests += 1;
    const body = request.postDataJSON() as { events: { eventId: string }[] };
    for (const event of body.events) eventIds.add(event.eventId);
  });
  return { eventIds, count: () => requests };
}

async function setConsent(page: Page, button: Locator, granted: boolean) {
  const write = page.waitForResponse((res) =>
    res.url() === `${origin}/api/analytics/consent` && res.request().method() === 'POST');
  await button.click();
  expect((await write).status()).toBe(200);
  await expect(page.locator('html')).toHaveAttribute('data-analytics-collecting', String(granted));
  expect((await page.context().cookies()).some(({ name }) => name === 'pj_analytics')).toBe(granted);
}

async function catalog(page: Page) {
  await page.locator(productLink).click();
  await expect(page).toHaveURL(/\/en\/products$/);
  await page.mouse.move(320, 260);
  return page.locator('article.card').first().getByTestId('product-viewport');
}

async function statsAfter(page: Page, action: () => Promise<unknown>, productSlug?: string) {
  const sent = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.origin === origin && url.pathname === '/api/admin/stats' && request.method() === 'GET'
      && url.searchParams.get('productSlug') === (productSlug ?? null);
  }, { timeout: 30_000 });
  await action();
  const result = await (await sent).response();
  if (!result) throw new Error('The stats request completed without a response');
  expect(result.status()).toBe(200);
  expect(result.headers()['cache-control']).toContain('no-store');
  return StatsDTOSchema.parse(await readResponseJson(result, page.context()));
}

function verifyRollup(dto: StatsDTO, rows: AnalyticsEvent[], productSlug?: string) {
  const facts = productSlug ? rows.filter((row) => row.productSlug === productSlug) : rows;
  const terminals = facts.filter(({ kind }) => kind === 'model_load_success' || kind === 'model_load_failure');
  const starts = facts.filter(({ kind }) => kind === 'model_view_start');
  const samples = terminals.flatMap(({ durationMs }) => durationMs === null ? [] : [durationMs]);
  for (const [name, kind] of Object.entries(coreKinds)) {
    if (productSlug && name === 'page_views') {
      expect(source(dto, name)).toMatchObject({ state: 'no_data', value: null });
      continue;
    }
    expect(source(dto, name as keyof typeof coreKinds).value).toBe(facts.filter((row) => row.kind === kind).length);
  }
  expect(source(dto, 'visitors').value).toBe(new Set(facts.map((row) => row.browserHash)).size);
  expect(source(dto, 'mean_load_duration_ms')).toMatchObject({
    value: samples.length ? samples.reduce((total, item) => total + item, 0) / samples.length : null,
    loadDurationSamples: samples.length,
  });
  expect(dto.modelSuccessRate).toEqual({
    value: starts.length ? terminals.filter(({ kind }) => kind === 'model_load_success').length / starts.length : null,
    coverage: 'full',
  });
}

if (enabled) test('M7-T3 E-42/E-61/E-63: browser consent and real GLB through scheduled rollup to the visible stats filters',
  async ({ page, browser, request }, testInfo) => {
    test.setTimeout(360_000);
    const schedule = readFileSync('deploy/cron.nbshiyan', 'utf8').split(/\r?\n/)
      .filter((line) => line.startsWith('*/5 ') && line.includes("jobKey:'analytics-aggregate'"));
    expect(schedule).toHaveLength(1);
    expect(schedule[0]).toContain('/api/admin/cron/operations');
    const cronSecret = process.env.CRON_SECRET;
    if (!cronSecret) throw new Error('The isolated app requires CRON_SECRET');

    const db = new PrismaClient();
    const email = `m7t3-${Date.now()}@example.test`;
    const password = 'e2e-only-M7T3-Passw0rd!';
    const frames = process.env.M7T3_GIF_FRAMES;
    async function capture(where: Page, name: string) {
      if (!frames) return;
      mkdirSync(frames, { recursive: true });
      await where.screenshot({ path: path.join(frames, `${name}.png`), animations: 'disabled' });
    }
    const visitor = await browser.newContext({ baseURL: BASE });
    const collect = await visitor.newPage();
    await collect.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (route) => route.abort());
    const posts = watchPosts(collect);
    const rollup = async () => {
      const result = await request.post('/api/admin/cron/operations', {
        headers: { authorization: `Bearer ${cronSecret}` },
        data: { jobKey: 'analytics-aggregate' },
        timeout: 55_000,
      });
      expect(result.status()).toBe(200);
      const body = await result.json();
      expect(body).toMatchObject({ jobKey: 'analytics-aggregate', status: 'SUCCEEDED' });
      return body;
    };
    const waitForFlush = async () => {
      await expect(collect.locator('html')).toHaveAttribute('data-analytics-queue', '0', { timeout: 20_000 });
      await expect.poll(() => db.analyticsEvent.count()).toBe(posts.eventIds.size);
    };

    let releaseAsset: () => void = () => {};
    try {
      const [identity] = await db.$queryRaw<{ database: string; version: number }[]>`
        SELECT current_database() AS database, current_setting('server_version_num')::int AS version
      `;
      expect(identity?.database).toBe(databaseName);
      expect(Math.trunc((identity?.version ?? 0) / 10_000)).toBe(17);
      expect(await db.analyticsEvent.count()).toBe(0);
      execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
        stdio: 'ignore',
        env: {
          ...process.env,
          ADMIN_SEED_EMAIL: email,
          ADMIN_SEED_PASSWORD: password,
          ADMIN_SEED_NAME: 'E2E M7-T3',
          ADMIN_SEED_ROLE: 'ADMIN',
          ADMIN_SEED_TOTP_SECRET: E2E_TOTP,
        },
      });
      await Promise.all([page.setViewportSize({ width: 1440, height: 900 }), collect.setViewportSize({ width: 1440, height: 900 })]);
      await collect.goto('/en');
      const banner = collect.getByRole('region', { name: 'Cookie consent' });
      await expect(banner).toBeVisible();
      await capture(collect, '01-consent');
      await setConsent(collect, banner.getByRole('button', { name: 'Reject all' }), false);
      const rejectedModel = await catalog(collect);
      await expect(rejectedModel).toHaveAttribute('data-framed', '1', { timeout: 60_000 });
      const slug = await rejectedModel.getAttribute('data-slug');
      if (!slug) throw new Error('The operated product viewport must identify its product');
      const rotate = collect.locator('article.card').first().getByTestId('model-rotate-right');
      const azimuth = await rejectedModel.getAttribute('data-azimuth');
      await rotate.click();
      await expect.poll(() => rejectedModel.getAttribute('data-azimuth')).not.toBe(azimuth);
      expect(posts.count()).toBe(0);
      expect(await db.analyticsEvent.count()).toBe(0);

      await collect.locator(homeLink).click();
      await capture(collect, '02-choice');
      await collect.locator('#cookie-settings-link').click();
      const settings = collect.getByRole('dialog', { name: 'Cookie settings' });
      await setConsent(collect, settings.getByRole('button', { name: 'Accept all' }), true);
      await capture(collect, '03-consented');

      await page.goto('/en');
      await page.getByTestId(AUTH_ROUTES.login.entryId).click();
      await page.getByTestId('login-mode-password').click();
      await page.getByTestId('login-email').fill(email);
      await page.getByTestId('login-password').fill(password);
      await page.getByTestId('login-totp').fill(authenticator.generate(E2E_TOTP));
      await page.getByTestId('login-submit').click();
      const navigation = page.getByRole('navigation', { name: '后台导航' });
      await navigation.locator('a[href="/admin/inquiries"]').click();
      await expect(page).toHaveURL(/\/admin\/inquiries$/);
      const statsLink = navigation.getByTestId('stats-link');
      await rollup();
      const empty = await statsAfter(page, () => statsLink.click());
      await expect(page).toHaveURL(/\/admin\/stats$/);
      expect(empty.modelSuccessRate).toEqual({ value: null, coverage: 'full' });
      expect(source(empty, 'mean_load_duration_ms')).toMatchObject({ state: 'no_data', value: null, loadDurationSamples: 0 });
      await expect(page.getByTestId('stats-model-success-rate')).toHaveAttribute('data-source-state', 'no_data');
      await expect(page.getByTestId('stats-source-visitors')).toContainText('授权');

      // A new document isolates the loader cache while retaining the real consent cookie.
      await collect.reload();
      await expect(collect.locator('html')).toHaveAttribute('data-analytics-collecting', 'true');
      await collect.route(modelAsset, (route) => route.abort('failed'));
      const failedModel = await catalog(collect);
      await expect(failedModel).toHaveAttribute('data-slug', slug);
      await expect(failedModel.getByTestId('model-fallback')).toHaveAttribute('data-reason', 'LOAD_ERROR', { timeout: 45_000 });
      await expect.poll(() => db.analyticsEvent.count({ where: { productSlug: slug, failureReason: 'LOAD_ERROR' } })).toBeGreaterThan(0);
      await waitForFlush();
      const firstRound = await rollup();
      const failed = await statsAfter(page, () => page.getByTestId('stats-refresh').click());
      const failedRows = await db.analyticsEvent.findMany();
      verifyRollup(failed, failedRows);
      expect(source(failed, 'model_starts').value).toBeGreaterThan(0);
      expect(failed.modelSuccessRate?.value).toBe(0);
      await expect(page.getByTestId('stats-value-model_success_rate')).toHaveText('0%');

      await collect.unroute(modelAsset);
      await collect.goto('/en');
      await expect(collect.locator('html')).toHaveAttribute('data-analytics-collecting', 'true');
      const holdAsset = new Promise<void>((resolve) => { releaseAsset = resolve; });
      await collect.route(modelAsset, async (route) => {
        await holdAsset;
        await route.abort('failed').catch(() => {});
      });
      const timedModel = await catalog(collect);
      await expect(timedModel).toHaveAttribute('data-slug', slug);
      await expect(timedModel.getByTestId('model-fallback')).toHaveAttribute('data-reason', 'TIMEOUT', { timeout: 60_000 });
      await expect.poll(() => db.analyticsEvent.count({ where: { productSlug: slug, failureReason: 'TIMEOUT' } })).toBeGreaterThan(0);
      releaseAsset();
      await collect.unroute(modelAsset);
      const modelResponse = collect.waitForResponse((res) => modelAsset.test(res.url()) && res.ok());
      await timedModel.getByTestId('model-retry').click();
      await modelResponse;
      await expect(timedModel).toHaveAttribute('data-framed', '1', { timeout: 60_000 });
      await expect.poll(() => db.analyticsEvent.count({ where: { productSlug: slug, kind: 'model_load_success' } })).toBeGreaterThan(0);
      await waitForFlush();
      await capture(collect, '04-real-glb');

      await collect.locator('#cookie-settings-link').click();
      await setConsent(collect, settings.getByRole('button', { name: 'Reject all' }), false);
      const beforeRevokedNavigation = posts.count();
      // End the fault-injection document before measuring ordinary use after revocation.
      await collect.goto('/en');
      await expect(collect.locator('html')).toHaveAttribute('data-analytics-collecting', 'false');
      const revokedModel = await catalog(collect);
      await expect(revokedModel).toHaveAttribute('data-framed', '1', { timeout: 60_000 });
      expect(posts.count()).toBe(beforeRevokedNavigation);
      const facts = await db.analyticsEvent.findMany();
      expect(new Set(facts.map((row) => row.eventId))).toEqual(posts.eventIds);
      expect(new Set(facts.map((row) => row.browserHash)).size).toBe(1);
      expect(facts.some((row) => row.kind === 'page_view' && row.path === '/en/products')).toBe(true);
      const starts = facts.filter((row) => row.kind === 'model_view_start');
      const terminals = facts.filter((row) => row.kind === 'model_load_success' || row.kind === 'model_load_failure');
      expect(terminals.map((row) => row.viewId)).toEqual([...new Set(terminals.map((row) => row.viewId))]);
      for (const terminal of terminals) {
        const start = starts.find((row) => row.viewId === terminal.viewId);
        expect(terminal.viewId).toBeTruthy();
        expect(start).toMatchObject({ productSlug: terminal.productSlug, navigationId: terminal.navigationId });
        expect(facts.some((row) => row.kind === 'product_view' && row.productSlug === start?.productSlug
          && row.navigationId === start?.navigationId)).toBe(true);
        expect(terminal.durationMs).toBeGreaterThanOrEqual(0);
      }
      expect(terminals.filter((row) => row.productSlug === slug).map((row) => row.failureReason))
        .toEqual(expect.arrayContaining(['LOAD_ERROR', 'TIMEOUT', null]));

      const finalRound = await rollup();
      const totals = await statsAfter(page, () => page.getByTestId('stats-refresh').click());
      const visitors = source(totals, 'visitors');
      const day = siteLocalDate(new Date(visitors.queriedAt), visitors.timezone);
      const bounds = siteDayUtcBounds(day, visitors.timezone);
      expect(facts.every((row) => row.occurredAt.getTime() >= Date.parse(bounds.startUtc) && row.occurredAt.getTime() < Date.parse(bounds.endUtc)),
        'The isolated run must fit one site day').toBe(true);
      verifyRollup(totals, facts);
      const daily = await db.analyticsDaily.findUniqueOrThrow({
        where: { localDate_timezoneRevision_dimension: {
          localDate: day, timezoneRevision: visitors.timezoneRevision, dimension: `product:${slug}`,
        } },
      });
      expect(daily.modelSuccesses).toBe(terminals.filter((row) => row.productSlug === slug && row.kind === 'model_load_success').length);
      const job = await db.jobState.findUniqueOrThrow({ where: { key: 'analytics-aggregate' } });
      const aggregatedAt = daily.aggregatedAt.toISOString();
      expect(visitors.lastSucceededAt).toBe(aggregatedAt);
      expect(job.summary).toMatchObject({ times: { aggregatedAt }, versions: { timezoneRevision: visitors.timezoneRevision } });
      expect(job.lastSucceededAt?.getTime()).toBeGreaterThanOrEqual(daily.aggregatedAt.getTime());
      await expect(page.getByTestId('stats-value-visitors')).toHaveText(String(visitors.value));
      await page.getByTestId('stats-section-core').scrollIntoViewIfNeeded();
      await capture(page, '05-site-daily');
      const filter = page.getByTestId('stats-filter-product');
      const filtered = await statsAfter(page, () => filter.selectOption(slug), slug);
      verifyRollup(filtered, facts, slug);
      await expect(page.getByTestId('stats-source-page_views')).toHaveAttribute('data-source-state', 'no_data');
      await expect(page.getByTestId('stats-duration-samples'))
        .toContainText(String(source(filtered, 'mean_load_duration_ms').loadDurationSamples));
      await expect(page.getByTestId('stats-value-model_starts')).toHaveText(String(source(filtered, 'model_starts').value));
      await page.getByTestId('stats-source-model_starts').scrollIntoViewIfNeeded();
      await capture(page, '06-product-daily');

      const probe = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
      for (const [width, height] of [[1920, 1080], [1440, 900], [390, 844]]) {
        await page.setViewportSize({ width, height });
        const measurement = await page.evaluate((script) => {
          (0, eval)(script);
          const { densityProbe } = globalThis as unknown as {
            densityProbe(options: Record<string, string | number>): { contentFound: boolean; verdict: Record<string, string> };
          };
          const select = document.querySelector('[data-testid="stats-filter-product"]')!;
          return {
            density: densityProbe({ type: 'work', density: 7, gutter: 16, gap: 16, pad: 16, main: 'main.adm-main' }),
            controlHeight: select.getBoundingClientRect().height,
            controlFont: getComputedStyle(select).fontSize,
            overflowX: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
          };
        }, probe);
        await testInfo.attach(`density-${width}x${height}.json`, { body: JSON.stringify(measurement, null, 2), contentType: 'application/json' });
        expect(measurement.density.contentFound).toBe(true);
        expect(measurement.density.verdict.overflow).toBe('pass');
        expect(Object.values(measurement.density.verdict)).not.toContain('fail');
        expect(measurement.overflowX).toBe(0);
        expect(measurement.controlHeight).toBeGreaterThanOrEqual(width === 390 ? 44 : 36);
      }
      const rejectedCleanup = await request.post('/api/admin/cron/operations', {
        headers: { authorization: `Bearer ${cronSecret}` },
        data: { jobKey: 'analytics-retention', dryRun: false },
      });
      expect(rejectedCleanup.status()).toBe(200);
      const retention = await rejectedCleanup.json();
      expect(retention).toMatchObject({ status: 'FAILED', counts: { deletedCount: 0 } });
      expect(await db.analyticsEvent.count()).toBe(facts.length);

      await testInfo.attach('analytics-chain.json', {
        body: JSON.stringify({
          day, firstRound, finalRound, retention, jobGeneration: job.generation,
          aggregatedAt, jobSucceededAt: job.lastSucceededAt, productSlug: slug,
          site: totals.sources.filter(({ source: name }) => name in coreKinds || name === 'visitors' || name === 'mean_load_duration_ms'),
          product: filtered.sources.filter(({ source: name }) => name in coreKinds || name === 'visitors' || name === 'mean_load_duration_ms'),
          modelSuccessRate: { empty: empty.modelSuccessRate, failed: failed.modelSuccessRate, final: filtered.modelSuccessRate },
          views: starts.map((row) => ({
            viewId: row.viewId, productSlug: row.productSlug, start: row.eventId,
            terminal: terminals.find((end) => end.viewId === row.viewId)?.kind,
            failureReason: terminals.find((end) => end.viewId === row.viewId)?.failureReason,
            durationMs: terminals.find((end) => end.viewId === row.viewId)?.durationMs,
          })),
        }, null, 2),
        contentType: 'application/json',
      });
    } finally {
      releaseAsset();
      await visitor.close();
      await db.$disconnect();
    }
  });
