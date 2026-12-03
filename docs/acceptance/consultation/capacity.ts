import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { availableParallelism, release } from 'node:os';
import { PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { BASE } from '../../../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../../../scripts/e2e-edge-auth';
import { ChatSessionDTOSchema, ConversationReceivedDTOSchema, MessageReceivedDTOSchema } from '../../../src/lib/contracts/chat';
import { IdSchema } from '../../../src/lib/contracts/common';

const concurrencyLevels = [1, 8, 24];
const waves = 5;
const seedCount = concurrencyLevels.reduce((total, count) => total + count, 0);
const chat = '/api/chat/conversations';
const contact = '/en/contact?product=corrugated-boxes';
const mode = z.enum(['seed', 'enabled', 'disabled']).parse(process.env.M7T4_CAPACITY_MODE);
const fixturePath = z.string().min(1).parse(process.env.M7T4_CAPACITY_SESSIONS);
const database = new URL(process.env.DATABASE_URL ?? '');
if (process.platform !== 'linux' || !['127.0.0.1', 'localhost'].includes(database.hostname) ||
    database.pathname !== '/m7t4_consultation_e2e' || new URL(BASE).hostname !== 'localhost') {
  throw new Error('Use the dedicated Linux loopback app and m7t4_consultation_e2e database');
}

const SeedSchema = z.object({ cookie: z.string().regex(/^pj_chat=[A-Za-z0-9_-]+$/), conversationId: IdSchema, messageId: IdSchema });
type Seed = z.infer<typeof SeedSchema>;
type Metric = { endpoint: string; status: number; ms: number; valid: boolean };
type Traffic = { metrics: Metric[]; inFlight: number; maxInFlight: number };

function numberFrom(contents: string, field: string) {
  const value = new RegExp('^' + field + ':\\s+(\\d+)', 'm').exec(contents)?.[1];
  if (value === undefined) throw new Error('Missing Linux memory metric ' + field);
  return Number(value);
}

function memory(appPid: number, postgresPid: number) {
  const app = readFileSync('/proc/' + appPid + '/status', 'utf8');
  const postgres = readFileSync('/proc/' + postgresPid + '/status', 'utf8');
  const system = readFileSync('/proc/meminfo', 'utf8');
  return {
    appRssKiB: numberFrom(app, 'VmRSS'), postgresPostmasterRssKiB: numberFrom(postgres, 'VmRSS'),
    systemAvailableKiB: numberFrom(system, 'MemAvailable'), systemTotalKiB: numberFrom(system, 'MemTotal'),
  };
}

function percentile(sorted: number[], fraction: number) {
  return Math.round(sorted[Math.ceil(sorted.length * fraction) - 1] * 10) / 10;
}

function summarize(metrics: Metric[]) {
  return Object.fromEntries([...new Set(metrics.map((metric) => metric.endpoint))].map((endpoint) => {
    const matching = metrics.filter((metric) => metric.endpoint === endpoint);
    const sorted = matching.map(({ ms }) => ms).sort((a, b) => a - b);
    return [endpoint, {
      samples: matching.length, invalid: matching.filter(({ valid }) => !valid).length,
      statuses: Object.fromEntries([...new Set(matching.map(({ status }) => status))]
        .map((status) => [status, matching.filter((metric) => metric.status === status).length])),
      p50Ms: percentile(sorted, .50), p95Ms: percentile(sorted, .95),
      p99Ms: percentile(sorted, .99), maxMs: percentile(sorted, 1),
    }];
  }));
}

async function hit(traffic: Traffic, endpoint: string, pathname: string, init?: RequestInit) {
  const start = performance.now();
  const metric = { endpoint, status: 0, ms: 0, valid: false };
  traffic.metrics.push(metric);
  traffic.inFlight++;
  traffic.maxInFlight = Math.max(traffic.maxInFlight, traffic.inFlight);
  try {
    const response = await fetch(BASE + pathname, { ...init, signal: AbortSignal.timeout(15_000) });
    metric.status = response.status;
    return { response, text: await response.text(), metric };
  } catch {
    return null;
  } finally {
    metric.ms = performance.now() - start;
    traffic.inFlight--;
  }
}

function json(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return undefined;
  }
}

function post(index: number, data: object, cookie?: string): RequestInit {
  return {
    method: 'POST',
    headers: {
      Origin: BASE, 'content-type': 'application/json', 'x-edge-auth': E2E_EDGE_AUTH_SECRET,
      'cf-connecting-ip': '198.19.115.' + (index + 1), ...(cookie ? { Cookie: cookie } : {}),
    },
    body: JSON.stringify(data),
  };
}

function message() {
  return { clientMessageId: randomUUID(), bodyText: 'Isolated M7-T4 R1 capacity sample.' };
}

function firstMessage() {
  return { ...message(), clientConversationId: randomUUID(), locale: 'en', sourcePath: '/en/products', productSlug: 'corrugated-boxes' };
}

function newTraffic(): Traffic {
  return { metrics: [], inFlight: 0, maxInFlight: 0 };
}

async function seedSessions() {
  const seeds: Seed[] = [];
  for (let index = 0; index < seedCount; index++) {
    const traffic = newTraffic();
    const distinctAddress = index + 100;
    const session = await hit(traffic, 'session', '/api/chat/session', post(distinctAddress, { locale: 'en' }));
    assert.ok(session && session.response.status === 200, 'Seed session must come from the enabled application');
    const cookie = session.response.headers.getSetCookie().find((value) => value.startsWith('pj_chat='))?.split(';', 1)[0];
    assert.ok(cookie);
    const first = await hit(traffic, 'first message', chat, post(distinctAddress, firstMessage(), cookie));
    assert.ok(first && first.response.status === 200, 'Seed conversation must come from the enabled application');
    const { conversationId, message } = ConversationReceivedDTOSchema.parse(json(first.text));
    seeds.push(SeedSchema.parse({ cookie, conversationId, messageId: message.id }));
  }
  writeFileSync(fixturePath, JSON.stringify(seeds), { flag: 'wx', mode: 0o600 });
  console.log(JSON.stringify({ seededRealSessions: seeds.length }));
}

function denied(result: NonNullable<Awaited<ReturnType<typeof hit>>>) {
  const parsed = z.object({ error: z.literal('service_unavailable'), requestId: z.string().min(1) }).safeParse(json(result.text));
  return result.metric.status === 503 && parsed.success &&
    result.response.headers.getSetCookie().length === 0 &&
    result.response.headers.get('cache-control') === 'private, no-store';
}

async function visit(traffic: Traffic, seed: Seed, index: number, enabled: boolean) {
  const page = await hit(traffic, 'GET /contact?product', contact);
  if (page) {
    page.metric.valid = page.metric.status === 200 && page.text.includes('inquiry-email-entry') &&
      page.text.includes(enabled ? 'contact-human-chat' : 'contact-chat-unavailable');
  }

  const session = await hit(traffic, 'POST /chat/session', '/api/chat/session', post(index, { locale: 'en' }));
  if (session) {
    session.metric.valid = enabled
      ? session.metric.status === 200 && ChatSessionDTOSchema.safeParse(json(session.text)).success &&
        session.response.headers.getSetCookie().some((value) => value.startsWith('pj_chat='))
      : denied(session);
  }
  const first = await hit(traffic, 'POST /chat/conversations', chat, post(index, firstMessage(), seed.cookie));
  if (first) {
    const receipt = ConversationReceivedDTOSchema.safeParse(json(first.text));
    first.metric.valid = enabled
      ? first.metric.status === 200 && receipt.success && !receipt.data.duplicate && receipt.data.message.seq === 1
      : denied(first);
  }
  const append = await hit(traffic, 'POST /chat/conversations/:id/messages', chat + '/' + seed.conversationId + '/messages',
    post(index, message(), seed.cookie));
  if (append) {
    const receipt = MessageReceivedDTOSchema.safeParse(json(append.text));
    append.metric.valid = enabled
      ? append.metric.status === 200 && receipt.success && !receipt.data.duplicate && receipt.data.message.seq > 1
      : denied(append);
  }
}

async function measure(seeds: Seed[], offset: number, enabled: boolean, snapshot: () => ReturnType<typeof memory>) {
  const traffic = newTraffic();
  const startMemory = snapshot();
  const samples = [startMemory];
  const interval = setInterval(() => samples.push(snapshot()), 100);
  try {
    for (let wave = 0; wave < waves; wave++) {
      await Promise.all(seeds.map((seed, index) => visit(traffic, seed, offset + index, enabled)));
    }
  } finally {
    clearInterval(interval);
  }
  const endMemory = snapshot();
  samples.push(endMemory);
  return {
    concurrency: seeds.length, waves, peakInFlight: traffic.maxInFlight,
    startMemory, endMemory, appRssPeakKiB: Math.max(...samples.map((sample) => sample.appRssKiB)),
    postmasterRssPeakKiB: Math.max(...samples.map((sample) => sample.postgresPostmasterRssKiB)),
    systemAvailableMinimumKiB: Math.min(...samples.map((sample) => sample.systemAvailableKiB)),
    endpoints: summarize(traffic.metrics),
  };
}

async function counts(db: PrismaClient) {
  const [sessions, conversations, messages, notifications] = await db.$transaction([
    db.chatVisitorSession.count(), db.chatConversation.count(), db.chatMessage.count(), db.chatNotification.count(),
  ]);
  return { sessions, conversations, messages, notifications };
}

async function main() {
  if (mode === 'seed') return seedSessions();
  const appPid = z.coerce.number().int().min(2).parse(process.env.M7T4_APP_PID);
  const postgresPid = z.coerce.number().int().min(2).parse(process.env.M7T4_PG_PID);
  const seeds = z.array(SeedSchema).length(seedCount).parse(JSON.parse(readFileSync(fixturePath, 'utf8')));
  const enabled = mode === 'enabled';
  const startedAt = new Date().toISOString();
  const db = new PrismaClient();
  try {
    const warm = await hit(newTraffic(), 'warm contact', contact);
    assert.equal(warm?.response.status, 200);
    const before = await counts(db);
    const results = [];
    let offset = 0;
    for (const concurrency of concurrencyLevels) {
      results.push(await measure(seeds.slice(offset, offset + concurrency), offset, enabled, () => memory(appPid, postgresPid)));
      offset += concurrency;
    }
    const after = await counts(db);
    const delta = {
      sessions: after.sessions - before.sessions, conversations: after.conversations - before.conversations,
      messages: after.messages - before.messages, notifications: after.notifications - before.notifications,
    };
    const writes = enabled ? seedCount * waves : 0;
    const resourceGroup = /^0::(.*)$/m.exec(readFileSync('/proc/' + appPid + '/cgroup', 'utf8'))?.[1];
    const memoryMax = resourceGroup && readFileSync('/sys/fs/cgroup' + resourceGroup + '/memory.max', 'utf8').trim();
    console.log(JSON.stringify({
      mode, startedAt, finishedAt: new Date().toISOString(), node: process.version, kernel: release(),
      logicalCpus: availableParallelism(), origin: BASE, memoryMax, postgresVersion: process.env.M7T4_PG_VERSION,
      connectionLimit: database.searchParams.get('connection_limit'), poolTimeout: database.searchParams.get('pool_timeout'),
      database: { before, after, delta }, results,
    }, null, 2));
    assert.deepEqual(delta, { sessions: writes, conversations: writes, messages: 2 * writes, notifications: 2 * writes });
    for (const result of results) {
      assert.equal(result.peakInFlight, result.concurrency);
      for (const endpoint of Object.values(result.endpoints)) {
        assert.equal(endpoint.samples, result.concurrency * waves);
        assert.equal(endpoint.invalid, 0);
      }
    }
  } finally {
    await db.$disconnect();
  }
}

void main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : 'Capacity probe failed');
  process.exitCode = 1;
});