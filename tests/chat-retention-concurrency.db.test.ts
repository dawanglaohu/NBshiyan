import { after, before, beforeEach, describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { randomBytes, randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import { setTimeout as delay } from 'node:timers/promises';
import { PrismaClient, type Prisma } from '@prisma/client';
import { CHAT_RETENTION_MS } from '../src/lib/chat/rules';
import { JobResultDTOSchema } from '../src/lib/contracts/ops';
import { CHAT_RETENTION_POLICY } from '../src/lib/server/config';
import { createChatServices, createJobServices } from '../src/lib/server/composition';
import { createMessageService } from '../src/lib/server/chat/message-service';
import { createOperatorWriteService } from '../src/lib/server/chat/operator-write';
import { createVisitorSessionRepo } from '../src/lib/server/chat/visitor-session-repo';
import { createVisitorSessionService, hashChatToken } from '../src/lib/server/chat/visitor-session';
import { createOperationsHandler } from '../src/lib/server/jobs/registry';

const dedicatedUrl = process.env.M4T13_TEST_DATABASE_URL;
const baseUrl = dedicatedUrl ? new URL(dedicatedUrl) : null;
if ((baseUrl && (!['postgres:', 'postgresql:'].includes(baseUrl.protocol)
    || !['127.0.0.1', 'localhost', '[::1]'].includes(baseUrl.hostname)))
    || (!baseUrl && process.env.M4T13_REQUIRE_DATABASE === 'true')) {
  throw new Error('M4T13_TEST_DATABASE_URL must point to a dedicated loopback PostgreSQL database');
}

const now = new Date('2026-06-15T05:17:00.000Z');
const writeTime = new Date(now.getTime() - 1);
const activity = new Date(now.getTime() - CHAT_RETENTION_MS);
const day = 24 * 60 * 60 * 1000;
const enabledPolicy = Object.freeze({ ...CHAT_RETENTION_POLICY, cleanupEnabled: true });
const secret = 'm4t13-isolated-operations-test-secret';

describe('M4-T13 isolated PostgreSQL chat retention', { skip: !baseUrl && 'no dedicated M4T13_TEST_DATABASE_URL' }, () => {
  const schema = 'm4t13_' + randomBytes(8).toString('hex');
  let owner: PrismaClient;
  let db: PrismaClient;
  let owned = false;

  before(async () => {
    assert.ok(baseUrl);
    const url = new URL(baseUrl);
    url.searchParams.delete('schema');
    owner = new PrismaClient({ datasourceUrl: url.href });
    const [version] = await owner.$queryRaw<{ server_version_num: string }[]>`SHOW server_version_num`;
    assert.match(version.server_version_num, /^17\d{4}$/);
    await owner.$executeRawUnsafe('CREATE SCHEMA "' + schema + '"');
    owned = true;
    url.searchParams.set('schema', schema);
    url.searchParams.set('connection_limit', '5');
    execFileSync(process.execPath, [createRequire(import.meta.url).resolve('prisma/build/index.js'), 'db', 'push', '--skip-generate'], {
      env: { ...process.env, DATABASE_URL: url.href },
      stdio: 'pipe',
    });
    db = new PrismaClient({ datasourceUrl: url.href });
  });

  beforeEach(async () => {
    await db.$executeRaw`TRUNCATE "ChatConversation", "ChatVisitorSession", "JobState", "User" CASCADE`;
  });

  after(async () => {
    await db?.$disconnect();
    try {
      if (owned) await owner.$executeRawUnsafe('DROP SCHEMA "' + schema + '" CASCADE');
    } finally {
      await owner?.$disconnect();
    }
  });

  async function session(expiresAt = new Date(now.getTime() + day)) {
    const token = randomBytes(32).toString('base64url');
    const row = await db.chatVisitorSession.create({ data: {
      id: randomUUID(), tokenHash: hashChatToken(token), createdAt: new Date(now.getTime() - day),
      lastActivityAt: writeTime, absoluteExpiresAt: expiresAt,
    } });
    return { row, token };
  }

  async function consultation(visitorSessionId: string, retainUntil = now) {
    const row = await db.chatConversation.create({ data: {
      id: randomUUID(), visitorSessionId, clientConversationId: randomUUID(), createPayloadHash: 'sensitive creation digest',
      locale: 'en', productSlug: 'private-product', sourcePath: '/en/private-source',
      email: 'retention-fixture@example.test', createdAt: activity, updatedAt: activity,
      lastActivityAt: new Date(retainUntil.getTime() - CHAT_RETENTION_MS), retainUntil, lastSeq: 1,
      messages: { create: {
        id: randomUUID(), seq: 1, sender: 'VISITOR', clientMessageId: randomUUID(),
        payloadHash: 'sensitive message digest', bodyText: 'Confidential test message', createdAt: activity,
      } },
    }, include: { messages: true } });
    return row;
  }

  function readConsultation(id: string) {
    return db.chatConversation.findUniqueOrThrow({ where: { id }, include: { messages: { orderBy: { seq: 'asc' } } } });
  }

  async function operator() {
    const user = await db.user.create({ data: {
      totpEnabled: true, name: 'Retention fixture', email: randomUUID() + '@example.test', passwordHash: 'unused', role: 'SALES',
    } });
    const device = await db.adminDeviceSession.create({ data: {
      id: randomUUID(), userId: user.id, sessionVersion: user.sessionVersion, remembered: true,
      createdAt: writeTime, lastActivityAt: writeTime,
      absoluteExpiresAt: new Date(now.getTime() + day),
    } });
    return { user, device };
  }

  function submit(readPolicy: (() => typeof enabledPolicy) | undefined, dryRun?: boolean) {
    const chat = readPolicy ? { isolatedRetentionAuthorization: {
      policyVersion: enabledPolicy.policyVersion,
      readPolicy,
    } } : undefined;
    const services = createJobServices({ db, chat, clock: () => now });
    const handle = createOperationsHandler({ services: services.jobs, secret, clock: () => now });
    return handle(new Request('http://127.0.0.1/api/admin/cron/operations', {
      method: 'POST',
      headers: { authorization: 'Bearer ' + secret, 'content-type': 'application/json' },
      body: JSON.stringify({ jobKey: 'chat-retention', dryRun }),
    }));
  }

  async function post(readPolicy: (() => typeof enabledPolicy) | undefined, dryRun?: boolean) {
    const response = await submit(readPolicy, dryRun);
    const body: unknown = await response.json();
    assert.equal(response.status, 200, JSON.stringify(body));
    return JobResultDTOSchema.parse(body);
  }

  function payload(bodyText = 'New committed chat message') {
    return { clientMessageId: randomUUID(), bodyText };
  }

  test('E-87/E-89 explicit write redacts existing rows and reclaims only unreferenced expired sessions', async () => {
    const active = await session();
    const expired = await session(now);
    const empty = await session(now);
    const liveEmpty = await session();
    const due = await consultation(active.row.id);
    const dueReferenced = await consultation(expired.row.id);
    const future = await consultation(expired.row.id, new Date(now.getTime() + 1));

    const contact = await db.contact.create({ data: { region: 'US', name: 'Fixture', email: 'contact@example.test' } });
    const inquiry = await db.inquiry.create({ data: {
      ref: randomUUID(), replyToken: randomUUID(), contactId: contact.id, locale: 'en', source: 'FORM',
      message: 'Retained inquiry', retainUntil: now,
    } });
    const event = await db.analyticsEvent.create({ data: {
      eventId: randomUUID(), semanticKey: randomUUID(), payloadHash: 'fixture', browserHash: 'fixture',
      kind: 'page_view', occurredAt: activity, receivedAt: activity, locale: 'en',
    } });
    const admin = await operator();
    const recovery = await db.adminRecoverySession.create({ data: {
      id: randomUUID(), tokenHash: randomUUID(), userId: admin.user.id, sessionVersion: admin.user.sessionVersion,
      source: 'RECOVERY_CODE', createdAt: activity, expiresAt: now,
    } });
    const backup = await db.opsSourceSnapshot.create({ data: {
      source: 'BACKUP', status: 'OK', measuredAt: activity, lastSucceededAt: activity, payloadHash: 'fixture',
    } });

    const dry = await post(() => enabledPolicy);
    assert.equal(dry.status, 'SUCCEEDED');
    assert.deepEqual(dry.counts, { candidateCount: 2, deletedCount: 0 });
    const denied = await post(undefined, false);
    assert.equal(denied.status, 'FAILED');
    assert.equal(denied.counts.deletedCount, 0);
    assert.deepEqual(await readConsultation(due.id), due);
    assert.ok(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }));

    const applied = await post(() => enabledPolicy, false);
    assert.equal(applied.status, 'SUCCEEDED');
    assert.equal(applied.counts.candidateCount, 2);
    assert.equal(applied.counts.deletedCount, 1);
    for (const candidate of [due, dueReferenced]) {
      const after = await readConsultation(candidate.id);
      assert.equal(after.status, 'CLOSED');
      assert.equal(after.version, candidate.version + 1);
      assert.equal(after.anonymizedAt?.toISOString(), now.toISOString());
      assert.equal(after.lastActivityAt.toISOString(), candidate.lastActivityAt.toISOString());
      assert.equal(after.retainUntil.toISOString(), candidate.retainUntil.toISOString());
      assert.deepEqual([after.email, after.sourcePath, after.productSlug], [null, null, null]);
      assert.equal(after.createPayloadHash, '');
      assert.equal(after.messages.length, 1);
      assert.equal(after.messages[0].id, candidate.messages[0].id);
      assert.equal(after.messages[0].bodyText, '[redacted]');
      assert.equal(after.messages[0].payloadHash, '');
      assert.equal(after.messages[0].redactedAt?.toISOString(), now.toISOString());
    }
    assert.deepEqual(await readConsultation(future.id), future);
    assert.equal(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }), null);
    assert.ok(await db.chatVisitorSession.findUnique({ where: { id: liveEmpty.row.id } }));
    assert.ok(await db.chatVisitorSession.findUnique({ where: { id: expired.row.id } }));
    await assert.rejects(db.chatVisitorSession.delete({ where: { id: expired.row.id } }), { code: 'P2003' });

    assert.deepEqual(await db.contact.findUnique({ where: { id: contact.id } }), contact);
    assert.deepEqual(await db.inquiry.findUnique({ where: { id: inquiry.id } }), inquiry);
    assert.deepEqual(await db.analyticsEvent.findUnique({ where: { eventId: event.eventId } }), event);
    assert.deepEqual(await db.adminRecoverySession.findUnique({ where: { id: recovery.id } }), recovery);
    assert.deepEqual(await db.opsSourceSnapshot.findUnique({ where: { source: backup.source } }), backup);
    const expiredCheck = await createVisitorSessionService({
      repo: createVisitorSessionRepo(db), clock: () => now,
    }).resolve(expired.token);
    assert.equal(expiredCheck.kind, 'rejected');

    const replies = createOperatorWriteService({ db, clock: () => now, replyHashSecret: Buffer.alloc(32, 13) });
    await assert.rejects(replies.reply(admin, due.id, payload()), { code: 'conversation_anonymized' });
    assert.equal((await replies.reply(admin, future.id, payload())).message.seq, 2);
    const check = await createVisitorSessionService({
      repo: createVisitorSessionRepo(db), clock: () => now,
    }).resolve(active.token);
    assert.equal(check.kind, 'valid');
    await assert.rejects(createMessageService({ db, clock: () => now }).appendVisitorMessage({
      session: check.session, conversationId: due.id, payload: payload(),
    }), { code: 'conversation_anonymized' });
    assert.equal((await post(() => enabledPolicy, false)).counts.candidateCount, 0);
  });

  async function holdLock(acquire: (tx: Prisma.TransactionClient) => Promise<unknown>) {
    let unlock!: () => void;
    const released = new Promise<void>((resolve) => { unlock = resolve; });
    let announce!: (pid: number) => void;
    const ready = new Promise<number>((resolve) => { announce = resolve; });
    const ended = db.$transaction(async (tx) => {
      await acquire(tx);
      const [{ pid }] = await tx.$queryRaw<{ pid: number }[]>`SELECT pg_backend_pid() AS pid`;
      announce(pid);
      await released;
    }, { timeout: 10_000 });
    const pid = await Promise.race([ready, ended.then(() => { throw new Error('lock transaction ended before acquiring lock'); })]);
    return { pid, async release() { unlock(); await ended; } };
  }

  async function waitForBlockedQuery(blocker: number, text: string) {
    const deadline = performance.now() + 3_000;
    while (performance.now() < deadline) {
      const [row] = await db.$queryRaw<{ pid: number }[]>`
        SELECT pid FROM pg_stat_activity
        WHERE datname = current_database()
          AND ${blocker} = ANY(pg_blocking_pids(pid)) AND query LIKE ${'%' + text + '%'}
      `;
      if (row) return row.pid;
      await delay(15);
    }
    throw new Error('Expected a waiting PostgreSQL query on ' + text);
  }

  for (const sender of ['visitor', 'operator'] as const) {
    test('E-87 candidate scanned while a real ' + sender + ' write holds the consultation lock', async () => {
      const active = await session();
      const fresh = await consultation(active.row.id);
      const idle = await consultation(active.row.id);
      const admin = await operator();
      const check = await createVisitorSessionService({ repo: createVisitorSessionRepo(db), clock: () => writeTime }).resolve(active.token);
      assert.equal(check.kind, 'valid');

      await db.$executeRaw`
        CREATE FUNCTION pause_chat_activity() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN PERFORM pg_advisory_xact_lock(41300); RETURN NEW; END
        $$
      `;
      await db.$executeRaw`
        CREATE TRIGGER pause_chat_activity BEFORE UPDATE OF "lastActivityAt" ON "ChatConversation"
        FOR EACH ROW EXECUTE FUNCTION pause_chat_activity()
      `;
      const blocker = await holdLock((tx) => tx.$executeRaw`SELECT pg_advisory_xact_lock(41300)`);
      try {
        const message = payload();
        const sent = sender === 'visitor'
          ? createMessageService({ db, clock: () => writeTime }).appendVisitorMessage({
            session: check.session, conversationId: fresh.id, payload: message,
          })
          : createOperatorWriteService({ db, clock: () => writeTime, replyHashSecret: Buffer.alloc(32, 13) })
            .reply(admin, fresh.id, message);
        const outcome = await (async () => {
          const writerPid = await waitForBlockedQuery(blocker.pid, 'UPDATE "ChatConversation"');
          const cleanup = post(() => enabledPolicy, false);
          try {
            await waitForBlockedQuery(writerPid, 'FOR UPDATE');
          } finally {
            await blocker.release();
          }
          return cleanup;
        })().catch(async (error: unknown) => {
          await Promise.allSettled([blocker.release(), sent]);
          throw error;
        });
        const receipt = await sent;
        assert.equal(receipt.message.seq, 2);
        assert.equal(outcome.status, 'SUCCEEDED');
        assert.deepEqual(outcome.counts, { candidateCount: 2, deletedCount: 0, stale: 1 });
        const saved = await readConsultation(fresh.id);
        assert.equal(saved.anonymizedAt, null);
        assert.equal(saved.email, fresh.email);
        assert.equal(saved.lastActivityAt.toISOString(), writeTime.toISOString());
        assert.equal(saved.retainUntil.getTime(), writeTime.getTime() + CHAT_RETENTION_MS);
        assert.deepEqual(saved.messages.map(({ bodyText }) => bodyText), [fresh.messages[0].bodyText, message.bodyText]);
        assert.equal((await readConsultation(idle.id)).status, 'CLOSED');
      } finally {
        await blocker.release();
        await db.$executeRaw`DROP TRIGGER pause_chat_activity ON "ChatConversation"`;
        await db.$executeRaw`DROP FUNCTION pause_chat_activity()`;
      }
    });
  }

  test('E-87/E-88 policy version changes after scan and before the lock recheck', async () => {
    const active = await session();
    const due = await consultation(active.row.id);
    const empty = await session(now);
    let current = enabledPolicy;
    const blocker = await holdLock((tx) => tx.$queryRaw`SELECT id FROM "ChatConversation" WHERE id = ${due.id} FOR UPDATE`);
    const cleanup = post(() => current, false);
    try {
      await waitForBlockedQuery(blocker.pid, 'FOR UPDATE');
      current = { ...enabledPolicy, policyVersion: enabledPolicy.policyVersion + 1 };
    } finally {
      await blocker.release();
    }
    assert.equal((await cleanup).status, 'FAILED');
    const lease = await db.jobState.findUniqueOrThrow({ where: { key: 'chat-retention' } });
    assert.equal(lease.lastErrorCode, 'forbidden');
    assert.equal(lease.lastSucceededAt, null);
    assert.deepEqual(await readConsultation(due.id), due);
    assert.ok(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }));
  });

  test('E-87 a stale job generation rolls back chat writes and preserves the replacement lease', async () => {
    const active = await session();
    const due = await consultation(active.row.id);
    const empty = await session(now);
    const blocker = await holdLock((tx) => tx.$queryRaw`SELECT id FROM "ChatConversation" WHERE id = ${due.id} FOR UPDATE`);
    const cleanup = submit(() => enabledPolicy, false);
    let replacement;
    try {
      const job = await waitForBlockedQuery(blocker.pid, 'FOR UPDATE');
      assert.ok(job > 0);
      replacement = await db.jobState.update({
        where: { key: 'chat-retention' }, data: { generation: { increment: 1 } },
      });
    } finally {
      await blocker.release();
    }
    const response = await cleanup;
    assert.equal(response.status, 500);
    assert.deepEqual(await response.json(), { error: 'job_failed' });
    assert.deepEqual(await db.jobState.findUnique({ where: { key: 'chat-retention' } }), replacement);
    assert.deepEqual(await readConsultation(due.id), due);
    assert.ok(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }));
  });

  test('E-87 transaction failure rolls back message redaction, conversation closure and session deletion', async () => {
    const active = await session();
    const due = await consultation(active.row.id);
    const empty = await session(now);
    await db.$executeRaw`
      ALTER TABLE "ChatConversation" ADD CONSTRAINT reject_test_anonymization CHECK ("anonymizedAt" IS NULL)
    `;
    try {
      const result = await post(() => enabledPolicy, false);
      assert.equal(result.status, 'FAILED');
      assert.deepEqual(result.counts, { candidateCount: 1, deletedCount: 0 });
      assert.deepEqual(await readConsultation(due.id), due);
      assert.ok(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }));
    } finally {
      await db.$executeRaw`ALTER TABLE "ChatConversation" DROP CONSTRAINT reject_test_anonymization`;
    }
    assert.equal((await post(() => enabledPolicy, false)).status, 'SUCCEEDED');
    assert.equal((await readConsultation(due.id)).status, 'CLOSED');
    assert.equal(await db.chatVisitorSession.findUnique({ where: { id: empty.row.id } }), null);
  });

  test('E-86 repeated sync, read, notification retry and receipt preserve the saved deadline', async () => {
    const active = await session();
    const due = await consultation(active.row.id);
    let clock = writeTime;
    const chat = createChatServices({ db, clock: () => clock });
    const check = await chat.visitorSessions.resolve(active.token);
    assert.equal(check.kind, 'valid');
    const target = { session: check.session, conversationId: due.id };
    const { message } = await chat.messages.appendVisitorMessage({ ...target, payload: payload() });
    const deadline = (await readConsultation(due.id)).retainUntil.toISOString();
    assert.equal(deadline, new Date(writeTime.getTime() + CHAT_RETENTION_MS).toISOString());

    clock = new Date(now.getTime() + 3_000);
    for (const afterSeq of [0, 0, message.seq]) {
      const sync = await chat.visitorRead.getSync({ ...target, afterSeq, limit: 10 });
      assert.equal(sync.kind, 'ok');
      assert.equal(sync.value.conversation.retainUntil, deadline);
    }
    const read = await chat.visitorRead.markRead({ ...target, lastReadSeq: message.seq });
    assert.deepEqual(read, { kind: 'ok', value: { lastReadSeq: message.seq } });
    assert.equal((await readConsultation(due.id)).retainUntil.toISOString(), deadline);

    let sends = 0;
    const notification = createJobServices({
      db, clock: () => clock,
      chat: { getMailer: async () => ({ send: async () => {
        sends += 1;
        return sends === 1 ? { kind: 'retry', code: 'CHAT_SMTP_TEMPORARY' } : { kind: 'sent' };
      } }) },
    }).jobs;
    const deliver = () => notification.run('chat-notifications', {
      now: clock, deadlineAt: new Date(Date.now() + 55_000), signal: new AbortController().signal,
    });
    assert.equal((await deliver()).kind, 'ran');
    const queued = await db.chatNotification.findUniqueOrThrow({ where: { messageId: message.id } });
    assert.equal(queued.status, 'QUEUED');
    assert.equal(queued.attempts, 1);
    assert.equal((await readConsultation(due.id)).retainUntil.toISOString(), deadline);

    clock = queued.availableAt;
    assert.equal((await deliver()).kind, 'ran');
    const sent = await db.chatNotification.findUniqueOrThrow({ where: { messageId: message.id } });
    assert.equal(sent.status, 'SENT');
    assert.equal(sent.attempts, 2);
    assert.equal((await readConsultation(due.id)).retainUntil.toISOString(), deadline);
  });
});
