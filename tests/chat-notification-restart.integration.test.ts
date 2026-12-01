import assert from 'node:assert/strict';
import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { lookup } from 'node:dns/promises';
import { once } from 'node:events';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { userInfo } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer, type TLSSocket } from 'node:tls';
import { request } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { initializeRunAuth, loadRunAuth } from '../e2e/run-auth';
import { siteLocalDate } from '../src/lib/analytics/day-boundaries';
import { AnalyticsSettingsDTOSchema } from '../src/lib/contracts/analytics';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { AdminChatSyncDTOSchema, ConversationReceivedDTOSchema } from '../src/lib/contracts/chat';
import { StatsDTOSchema } from '../src/lib/contracts/ops';

const enabled = process.env.M7T7_RESTART_ACCEPTANCE === '1';
const base = 'http://localhost:3000';
const key = 'chat-notifications';
const cronPath = '/api/admin/cron/operations';
const mailPath = '/api/admin/mail/config';
const recipient = 'm7t7-chat-inbox@example.test';
const visitorEmail = 'm7t7-private-visitor@example.test';
const visitorText = 'm7t7-private-message';
const smtpUser = 'm7t7-smtp-fixture';
const smtpPass = 'm7t7-smtp-fixture-password';
const publicSite = 'https://packjoyu.example.test';

type Outcome = 'SENT' | 'FAILED' | 'UNKNOWN';

async function until<T>(probe: () => Promise<T | undefined>, timeout: number, label: string): Promise<T> {
  const deadline = Date.now() + timeout;
  do {
    const result = await probe();
    if (result !== undefined) return result;
    await delay(150);
  } while (Date.now() < deadline);
  throw new Error(label);
}

async function stop(child: ChildProcess) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, 'exit');
  const hardStop = setTimeout(() => child.kill('SIGKILL'), 5_000);
  try {
    child.kill('SIGTERM');
    await exited;
  } finally {
    clearTimeout(hardStop);
  }
}

async function startSink(directory: string, host: string) {
  const cert = join(directory, 'smtp.pem');
  const privateKey = join(directory, 'smtp-key.pem');
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
    '-subj', '/CN=' + host, '-addext', 'subjectAltName=DNS:' + host, '-keyout', privateKey, '-out', cert],
  { stdio: 'ignore' });
  const expected = new Map<string, { outcome: Outcome; conversationId: string }>();
  const observed = new Map<string, { outcome: Outcome; protectedLink: boolean; privateData: boolean }>();
  const sockets = new Set<TLSSocket>();
  const server = createServer({
    cert: await readFile(cert), key: await readFile(privateKey), minVersion: 'TLSv1.2',
  }, (socket) => {
    sockets.add(socket);
    socket.once('close', () => sockets.delete(socket));
    socket.on('error', () => undefined);
    socket.setTimeout(23_000, () => socket.destroy());
    const send = (reply: string) => socket.write(reply + '\r\n');
    let authenticated = false;
    let addressed = false;
    let data: string[] | null = null;
    send('220 M7-T7 isolated sink');
    createInterface({ input: socket, crlfDelay: Infinity }).on('line', (line) => {
      if (data) {
        if (line !== '.') {
          data.push(line);
          if (data.length > 100 || line.length > 4096) socket.destroy();
          return;
        }
        const raw = data.join('\r\n');
        data = null;
        const id = /^Message-ID: <([^>]+)>$/im.exec(raw)?.[1] ?? '';
        const expectation = expected.get(id);
        if (!expectation || observed.has(id)) { send('554 unexpected test message'); return; }
        const text = raw.replace(/=\r\n/g, '').replace(/=3D/gi, '=');
        const { outcome, conversationId } = expectation;
        const protectedLink = text.includes(publicSite + '/admin/chat/' + encodeURIComponent(conversationId)) && /^Subject: New customer message$/im.test(raw);
        const privateData = [visitorEmail, visitorText].some((marker) => text.includes(marker));
        observed.set(id, { outcome, protectedLink, privateData });
        if (outcome === 'UNKNOWN') socket.destroy();
        else send(outcome === 'SENT' ? '250 accepted' : '554 message rejected');
        return;
      }
      if (/^EHLO /.test(line)) send('250-loopback\r\n250 AUTH PLAIN');
      else if (line === 'AUTH PLAIN ' + Buffer.from('\0' + smtpUser + '\0' + smtpPass).toString('base64')) {
        authenticated = true;
        send('235 authenticated');
      } else if (authenticated && /^MAIL FROM:</.test(line)) send('250 sender ok');
      else if (authenticated && line === 'RCPT TO:<' + recipient + '>') { addressed = true; send('250 recipient ok'); }
      else if (addressed && line === 'DATA') { data = []; send('354 end with dot'); }
      else if (line === 'QUIT') socket.end('221 bye\r\n');
      else send('550 rejected by isolated sink');
    });
  });
  server.listen(465, '127.0.0.1');
  await once(server, 'listening');
  return {
    cert, expected, observed,
    close: () => {
      for (const socket of sockets) socket.destroy();
      return new Promise<void>((done, fail) => server.close((error) => error ? fail(error) : done()));
    },
  };
}

test('M7-T7 E-64/E-94: real minute cron consumes three persisted SMTP outcomes after restart', {
  skip: !enabled, timeout: 210_000,
}, async (t) => {
  assert.equal(process.platform, 'linux');
  const database = new URL(process.env.DATABASE_URL ?? '');
  assert.ok(['127.0.0.1', 'localhost'].includes(database.hostname) && /^\/m7t7_[a-z0-9_]+$/.test(database.pathname),
    'Use a new, local M7-T7 database');
  const host = process.env.M7T7_SMTP_HOST ?? '';
  assert.match(host, /^[a-z0-9.-]+\.test$/);
  const addresses = await lookup(host, { all: true });
  assert.ok(addresses.length > 0 && addresses.every(({ address }) => address === '127.0.0.1'));
  const workingDirectory = process.env.M7T7_RUNTIME_DIR;
  assert.ok(workingDirectory && resolve(workingDirectory) === workingDirectory, 'Set an absolute private runtime directory');
  const directory = await mkdtemp(join(workingDirectory, 'restart-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const db = new PrismaClient();
  t.after(() => db.$disconnect());
  assert.equal(await db.chatConversation.count(), 0, 'Use a fresh schema');
  assert.equal(await db.jobState.count(), 0, 'Use a fresh schema');
  const sink = await startSink(directory, host);
  t.after(sink.close);

  const cronSecret = process.env.CRON_SECRET;
  assert.ok(cronSecret && cronSecret.length >= 32);
  const env = {
    ...process.env, APP_ENV: 'test', HOSTNAME: '127.0.0.1', PORT: '3000', AUTH_URL: base, APP_ORIGIN: base,
    NEXT_PUBLIC_SITE_URL: publicSite, NEXT_PUBLIC_ADMIN_MAIL: 'off',
    EDGE_AUTH_SECRET: E2E_EDGE_AUTH_SECRET, SMTP_HOST: host, SMTP_PORT: '465',
    SMTP_USER: smtpUser, SMTP_PASS: smtpPass, MAIL_FROM: 'm7t7-sender@example.test', CHAT_NOTIFICATION_TO: recipient,
    NODE_EXTRA_CA_CERTS: sink.cert, NODE_TLS_REJECT_UNAUTHORIZED: undefined, REPLY_DOMAIN: undefined,
    CHAT_NOTIFICATION_TEST_PAUSE_AFTER_ACCEPT: undefined, CHAT_NOTIFICATION_TEST_BACKOFF_SCALE: undefined,
  };
  let app: ChildProcess | undefined;
  t.after(async () => { if (app) await stop(app); });
  async function startApp() {
    const child = spawn(process.execPath, ['.next/standalone/server.js'], { env, stdio: 'ignore' });
    app = child;
    await until(async () => {
      assert.equal(child.exitCode, null, 'Standalone app exited during startup');
      try {
        const response = await fetch(base + '/en', { signal: AbortSignal.timeout(1_000) });
        await response.body?.cancel();
        if (response.ok) return true;
      } catch { /* Readiness probe while Node opens the socket. */ }
    }, 30_000, 'Standalone app did not become ready');
    return child;
  }

  const initialApp = await startApp();
  const cleanupAuth = await initializeRunAuth(base, request);
  t.after(cleanupAuth);
  const editor = await request.newContext({ baseURL: base, storageState: await loadRunAuth('editor', base, request) });
  const admin = await request.newContext({ baseURL: base, storageState: await loadRunAuth('shell-main', base, request) });
  const visitor = await request.newContext({ baseURL: base, extraHTTPHeaders: {
    origin: base, 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.18.10.77',
  } });
  t.after(() => Promise.all([admin.dispose(), editor.dispose(), visitor.dispose()]));
  const rows = [];
  for (const outcome of ['SENT', 'FAILED', 'UNKNOWN'] as const) {
    assert.equal((await visitor.post('/api/chat/session', { data: { locale: 'en' } })).status(), 200);
    const input = { clientConversationId: randomUUID(), clientMessageId: randomUUID(), locale: 'en',
      email: visitorEmail, bodyText: visitorText };
    const response = await visitor.post('/api/chat/conversations', { data: input });
    assert.equal(response.status(), 200);
    const received = ConversationReceivedDTOSchema.parse(await response.json());
    assert.equal(received.duplicate, false);
    const row = await db.chatNotification.findUniqueOrThrow({ where: { messageId: received.message.id } });
    assert.equal(row.status, 'QUEUED');
    assert.equal(row.attempts, 0);
    assert.equal(row.requestStartedAt, null);
    sink.expected.set(row.stableMessageId, { outcome, conversationId: received.conversationId });
    rows.push({ outcome, received, row, input });
  }
  const chatPath = '/api/admin/chat/conversations/' + rows[0].received.conversationId;
  for (const [actor, status] of [[visitor, 401], [editor, 403]] as const) {
    const headers = { origin: base };
    assert.equal((await actor.get(chatPath)).status(), status);
    assert.equal((await actor.post(chatPath + '/messages', {
      headers, data: { clientMessageId: randomUUID(), bodyText: 'unauthorized reply' },
    })).status(), status);
    assert.equal((await actor.post(cronPath, { headers, data: { jobKey: key } })).status(), 401);
  }
  assert.equal((await admin.post(cronPath, { data: { jobKey: key } })).status(), 401);
  assert.equal((await admin.post(cronPath, { headers: { authorization: 'Bearer wrong' }, data: { jobKey: key } })).status(), 401);
  assert.equal((await admin.get(mailPath)).status(), 404);
  assert.equal((await admin.get('/admin/mail/unassigned', { maxRedirects: 0 })).status(), 404);
  const authorized = await admin.get(chatPath);
  assert.equal(authorized.status(), 200);
  assert.equal(AdminChatSyncDTOSchema.parse(await authorized.json()).notifications[0]?.status, 'QUEUED');
  assert.equal(await db.jobState.count(), 0);
  assert.equal(sink.observed.size, 0);
  assert.equal(await db.chatMessage.count(), rows.length);
  const queuedResponse = await admin.get('/api/admin/stats?sources=chat_notifications');
  assert.equal(queuedResponse.status(), 200);
  const queuedStats = StatsDTOSchema.parse(await queuedResponse.json());
  assert.equal(queuedStats.sources[0]?.state, 'no_data');
  assert.equal(queuedStats.sources[0]?.value, null);


  await stop(initialApp);
  for (const { row } of rows) {
    assert.equal((await db.chatNotification.findUniqueOrThrow({ where: { id: row.id } })).status, 'QUEUED');
  }
  const restarted = await startApp();
  assert.notEqual(restarted.pid, initialApp.pid);
  const cronRows = (await readFile('deploy/cron.nbshiyan', 'utf8')).split(/\r?\n/)
    .filter((line) => !line.startsWith('#') && line.includes("jobKey:'chat-notifications'"));
  assert.equal(cronRows.length, 1);
  const deployment = /^(\* \* \* \* \*) root docker exec nbshiyan-app-1 (node -e ".*") >> @DATA_DIR@\/cron-chat-notifications\.log 2>&1$/.exec(cronRows[0]);
  assert.ok(deployment && deployment[2].includes(cronPath), 'The deployment must register the fixed job every minute');
  const cronFile = join(directory, userInfo().username);
  await writeFile(cronFile, deployment[1] + ' ' + deployment[2] + '\n', { mode: 0o600 });
  // crond runs the deployment expression with the app's environment. The isolated app replaces docker exec.
  const armedAt = Date.now();
  const cron = spawn(process.env.M7T7_BUSYBOX ?? 'busybox', ['crond', '-f', '-l', '8', '-c', directory],
    { env: { ...env, CRON_SECRET: cronSecret }, stdio: ['ignore', 'pipe', 'ignore'] });
  let output = '';
  cron.stdout.on('data', (part: Buffer) => { output = (output + part.toString()).slice(-4096); });
  t.after(() => stop(cron));

  const job = await until(async () => {
    assert.equal(cron.exitCode, null, 'Isolated crond exited');
    const state = await db.jobState.findUnique({ where: { key } });
    if (state?.lastFinishedAt && state.lastStatus !== 'RUNNING') return state;
  }, 75_000, 'No scheduled notification run completed');
  assert.equal(job.generation, 1);
  assert.equal(job.lastStatus, 'SUCCEEDED');
  assert.ok(job.lastStartedAt && job.lastFinishedAt && job.lastSucceededAt);
  const startedAt = job.lastStartedAt.getTime();
  const offset = startedAt % 60_000;
  assert.ok(startedAt >= armedAt && startedAt - armedAt <= 65_000 && offset <= 5_000);
  await until(async () => /chat-notifications 200/.test(output) ? true : undefined, 5_000, 'Missing cron HTTP 200');

  await stop(cron);

  for (const { received, outcome, row, input } of rows) {
    const result = await db.chatNotification.findUniqueOrThrow({ where: { id: row.id } });
    assert.equal(result.status, outcome);
    assert.equal(result.attempts, 1);
    assert.ok(result.requestStartedAt && result.requestStartedAt.getTime() >= startedAt);
    assert.equal(Boolean(result.sentAt), outcome === 'SENT');
    assert.deepEqual(sink.observed.get(row.stableMessageId), { outcome, protectedLink: true, privateData: false });
    const stored = await db.chatMessage.findUniqueOrThrow({ where: { id: received.message.id } });
    assert.equal(stored.bodyText, visitorText);
    assert.equal(stored.createdAt.toISOString(), received.receivedAt);
    assert.equal(await db.chatNotification.count({ where: { messageId: stored.id } }), 1);
    const replay = await visitor.post('/api/chat/conversations', { data: input });
    assert.equal(replay.status(), 200);
    const duplicate = ConversationReceivedDTOSchema.parse(await replay.json());
    assert.equal(duplicate.duplicate, true);
    assert.equal(duplicate.receivedAt, received.receivedAt);
    assert.equal(duplicate.message.id, received.message.id);
    const sync = await admin.get('/api/admin/chat/conversations/' + received.conversationId);
    assert.equal(sync.status(), 200);
    assert.deepEqual(AdminChatSyncDTOSchema.parse(await sync.json()).notifications, [{ messageId: stored.id, status: outcome }]);
  }
  const settingsResponse = await admin.get('/api/admin/settings/analytics');
  assert.equal(settingsResponse.status(), 200);
  const { timezone, timezoneRevision } = AnalyticsSettingsDTOSchema.parse(await settingsResponse.json());
  const scope = new URLSearchParams({
    from: siteLocalDate(job.lastStartedAt, timezone), to: siteLocalDate(job.lastFinishedAt, timezone),
    timezoneRevision: String(timezoneRevision), sources: 'chat_notifications,mail',
  });
  const statsResponse = await admin.get('/api/admin/stats?' + scope.toString());
  assert.equal(statsResponse.status(), 200);
  const rawStats = await statsResponse.text();
  const stats = StatsDTOSchema.parse(JSON.parse(rawStats));
  const chat = stats.sources.find((source) => source.source === 'chat_notifications');
  assert.equal(chat?.value, 1);
  assert.equal(chat?.lastSucceededAt, job.lastSucceededAt.toISOString());
  assert.deepEqual(stats.notificationCounts?.chat_notifications, { queued: 0, sending: 0, sent: 1, failed: 1, unknown: 1 });
  assert.equal(stats.sources.find((source) => source.source === 'mail')?.state, 'not_connected');
  for (const marker of [visitorText, visitorEmail, ...rows.map(({ row }) => row.stableMessageId)]) {
    assert.ok(!rawStats.includes(marker));
  }
  t.diagnostic(JSON.stringify({
    startedAt: job.lastStartedAt, finishedAt: job.lastFinishedAt, restarted: true, cronStatus: 200,
    generation: job.generation, smtpAttempts: sink.observed.size,
    breakdown: stats.notificationCounts?.chat_notifications, mail: 'not_connected', protectedRoles: [401, 403],
  }));
});
