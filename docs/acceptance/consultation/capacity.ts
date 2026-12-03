import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { availableParallelism, release } from 'node:os';
import { BASE } from '../../../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../../../scripts/e2e-edge-auth';
import { ChatSyncDTOSchema, ConversationReceivedDTOSchema } from '../../../src/lib/contracts/chat';

const concurrencyLevels = [1, 8, 24];
const waves = 5;
const chat = '/api/chat/conversations';
const appPid = Number(process.env.M7T4_APP_PID);
const postgresPid = Number(process.env.M7T4_PG_PID);
const database = new URL(process.env.DATABASE_URL ?? '');
if (process.platform !== 'linux' || !['127.0.0.1', 'localhost'].includes(database.hostname) ||
    database.pathname !== '/m7t4_consultation_e2e' || ![appPid, postgresPid].every((pid) => Number.isSafeInteger(pid) && pid > 1)) {
  throw new Error('Provide isolated Linux app and PostgreSQL PIDs and the dedicated database URL');
}
if (!['127.0.0.1', 'localhost'].includes(new URL(BASE).hostname)) throw new Error('Loopback origin required');

type Metric = { endpoint: string; status: number; ms: number; valid: boolean };
type Sample = ReturnType<typeof memory>;

function numberFrom(contents: string, field: string) {
  const value = new RegExp('^' + field + ':\\s+(\\d+)', 'm').exec(contents)?.[1];
  if (value === undefined) throw new Error('Missing Linux memory metric ' + field);
  return Number(value);
}

function memory() {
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

async function hit(metrics: Metric[], endpoint: string, pathname: string, init?: RequestInit) {
  const start = performance.now();
  const metric = { endpoint, status: 0, ms: 0, valid: false };
  metrics.push(metric);
  try {
    const response = await fetch(BASE + pathname, { ...init, signal: AbortSignal.timeout(15_000) });
    metric.status = response.status;
    const text = await response.text();
    metric.valid = response.status === 200;
    return { response, text, metric };
  } catch {
    return null;
  } finally {
    metric.ms = performance.now() - start;
  }
}

function decodeJson(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return undefined;
  }
}

async function visit(metrics: Metric[], index: number, active: boolean) {
  const headers = {
    Origin: BASE, 'content-type': 'application/json',
    'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.19.115.' + (index + 1),
  };
  const contact = await hit(metrics, 'GET /contact?product', '/en/contact?product=corrugated-boxes');
  if (contact) contact.metric.valid &&= contact.text.includes('inquiry-email-entry');
  if (!active) return;
  const session = await hit(metrics, 'POST /chat/session', '/api/chat/session', {
    method: 'POST', headers, body: JSON.stringify({ locale: 'en' }),
  });
  const cookie = session?.response.headers.getSetCookie().find((value) => value.startsWith('pj_chat='))?.split(';', 1)[0];
  if (!session || !session.metric.valid || !cookie) {
    if (session) session.metric.valid = false;
    return;
  }
  const sent = await hit(metrics, 'POST /chat/conversations', chat, {
    method: 'POST', headers: { ...headers, Cookie: cookie },
    body: JSON.stringify({
      clientConversationId: randomUUID(), clientMessageId: randomUUID(), bodyText: 'Isolated M7-T4 capacity sample.',
      locale: 'en', sourcePath: '/en/products', productSlug: 'corrugated-boxes',
    }),
  });
  if (!sent || !sent.metric.valid) return;
  const receipt = ConversationReceivedDTOSchema.safeParse(decodeJson(sent.text));
  sent.metric.valid = receipt.success && !receipt.data.duplicate && receipt.data.message.seq === 1;
  if (!receipt.success) return;
  const sync = await hit(metrics, 'GET /chat/conversations/:id', chat + '/' + receipt.data.conversationId + '?afterSeq=0', {
    headers: { ...headers, Cookie: cookie },
  });
  if (!sync || !sync.metric.valid) return;
  const page = ChatSyncDTOSchema.safeParse(decodeJson(sync.text));
  sync.metric.valid = page.success && page.data.messages.some(({ id }) => id === receipt.data.message.id);
}

async function measure(active: boolean, concurrency: number) {
  const metrics: Metric[] = [];
  const startMemory = memory();
  const samples: Sample[] = [startMemory];
  const interval = setInterval(() => samples.push(memory()), 100);
  try {
    for (let wave = 0; wave < waves; wave++) {
      await Promise.all(Array.from({ length: concurrency }, (_, index) => visit(metrics, index, active)));
    }
  } finally {
    clearInterval(interval);
  }
  const endMemory = memory();
  samples.push(endMemory);
  return {
    workload: active ? 'contact-plus-chat' : 'contact-only-chat-still-enabled', concurrency, waves,
    startMemory, endMemory, appRssPeakKiB: Math.max(...samples.map((sample) => sample.appRssKiB)),
    postmasterRssPeakKiB: Math.max(...samples.map((sample) => sample.postgresPostmasterRssKiB)),
    systemAvailableMinimumKiB: Math.min(...samples.map((sample) => sample.systemAvailableKiB)),
    endpoints: summarize(metrics),
  };
}

async function main() {
  const startedAt = new Date().toISOString();
  await visit([], 100, true);
  const results = [];
  for (const concurrency of concurrencyLevels) {
    results.push(await measure(false, concurrency), await measure(true, concurrency));
  }
  const cgroup = /^0::(.*)$/m.exec(readFileSync('/proc/' + appPid + '/cgroup', 'utf8'))?.[1];
  const memoryMax = cgroup && readFileSync('/sys/fs/cgroup' + cgroup + '/memory.max', 'utf8').trim();
  console.log(JSON.stringify({
    startedAt, finishedAt: new Date().toISOString(), node: process.version, kernel: release(), logicalCpus: availableParallelism(),
    origin: BASE, memoryMax, postgresVersion: process.env.M7T4_PG_VERSION,
    connectionLimit: database.searchParams.get('connection_limit'), poolTimeout: database.searchParams.get('pool_timeout'),
    closedSwitchMeasured: false, results,
  }, null, 2));
}

void main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : 'Capacity probe failed');
  process.exitCode = 1;
});