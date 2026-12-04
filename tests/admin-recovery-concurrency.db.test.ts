import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { randomBytes, randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { after, before, describe, test } from 'node:test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import {
  RecoveryCompleteDTOSchema, RecoveryEnrollDTOSchema, RecoveryStateDTOSchema,
} from '../src/lib/contracts/recovery';
import { decrypt, encrypt, hashSecret, verifySecret } from '../src/lib/server/admin/crypto';
import { hashRecoveryPermitToken, hashRecoverySessionToken } from '../src/lib/server/admin/recovery-repo';
import { BASE } from '../scripts/base-url';

const API = '/api/auth-admin/recovery';
const ACCOUNT = '/api/admin/account';
const PASSWORD = 'm7t5-fixture-old-password!';
const DB_NAME = 'm7t5_recovery_http';
const DRIVER = 'docs/acceptance/admin-recovery/owner-tty.py';
const enabled = process.env.M7T5_REQUIRE_HTTP === '1';
const databaseUrl = process.env.M7T5_TEST_DATABASE_URL;
const cli = 'scripts/admin-authorize-recovery.mjs';
let db: PrismaClient;

function failIfUnsafeDatabase(raw: string | undefined): string {
  let url: URL;
  try { url = new URL(raw ?? ''); } catch { throw new Error('M7T5 dedicated database URL required'); }
  assert.ok(['postgresql:', 'postgres:'].includes(url.protocol));
  assert.ok(['localhost', '127.0.0.1', '[::1]'].includes(url.hostname));
  assert.equal(url.pathname, `/${DB_NAME}`);
  assert.equal(url.search, '');
  return url.href;
}

async function fixture(codeCount: number) {
  const secret = authenticator.generateSecret();
  const codes = Array.from({ length: codeCount }, () => randomBytes(5).toString('hex'));
  const passwordHash = await hashSecret(PASSWORD);
  const user = await db.user.create({
    data: {
      email: `m7t5-${randomUUID()}@example.test`, name: 'Recovery acceptance', role: 'ADMIN',
      passwordHash, totpEnabled: true, totpSecret: encrypt(secret),
      recoveryCodes: await Promise.all(codes.map(hashSecret)),
    },
  });
  return { user, secret, codes };
}

function http(path: string, init: RequestInit = {}, cookie?: string) {
  const headers = new Headers(init.headers);
  headers.set('origin', BASE);
  if (cookie) headers.set('cookie', cookie);
  return fetch(`${BASE}${path}`, { ...init, headers, redirect: 'manual', signal: AbortSignal.timeout(15_000) });
}

function write(path: string, body: object, cookie?: string) {
  return http(path, { method: 'POST', body: JSON.stringify(body), headers: { 'content-type': 'application/json' } }, cookie);
}

function start(email: string, credential: string, credentialKind = 'RECOVERY_CODE') {
  return write(`${API}/start`, { email, credential, credentialKind });
}

function cookiePairs(response: Response) {
  return response.headers.getSetCookie().map((entry) => entry.split(';', 1)[0]);
}

function assertNoSession(response: Response) {
  assert.ok(cookiePairs(response).every((pair) => !/authjs\.session-token(?:\.\d+)?=.+/.test(pair)));
}

async function restricted(response: Response) {
  assert.equal(response.status, 200);
  const state = RecoveryStateDTOSchema.parse(await response.json());
  assertNoSession(response);
  const headers = response.headers.getSetCookie();
  assert.equal(headers.length, 1);
  const [value] = cookiePairs(response);
  assert.ok(/^pj_recovery=[A-Za-z0-9_-]{43}$/.test(value));
  const attrs = headers[0].split('; ').slice(1);
  for (const attr of [`Path=${API}`, 'Secure', 'HttpOnly', 'SameSite=Strict']) assert.ok(attrs.includes(attr));
  assert.ok(attrs.some((attr) => /^Max-Age=\d+$/.test(attr) && Number(attr.slice(8)) > 0));
  assert.ok(attrs.every((attr) => !attr.startsWith('Domain=')));
  return { cookie: value, expiresAt: state.expiresAt };
}

function tokenHash(cookie: string) {
  return hashRecoverySessionToken(cookie.slice('pj_recovery='.length));
}

async function denial(response: Response, status: number, code?: string) {
  assert.equal(response.status, status);
  assertNoSession(response);
  assert.ok(cookiePairs(response).every((pair) => !/^pj_recovery=.+/.test(pair)));
  if (code || status === 401) {
    const payload = await response.json() as Record<string, unknown>;
    if (code) assert.equal(payload.error, code);
    assert.ok(Object.keys(payload).every((key) => ['error', 'requestId', 'fieldErrors'].includes(key)));
  }
}

async function accountDenied(cookie?: string) {
  await denial(await http(ACCOUNT, {}, cookie), 401);
  const page = await http('/admin/stats', {}, cookie);
  assert.ok([302, 303, 307, 308].includes(page.status));
  assert.ok(page.headers.get('location')?.includes('/admin-login'));
}

async function enroll(cookie: string) {
  const response = await write(`${API}/enroll`, {}, cookie);
  assert.equal(response.status, 200);
  assertNoSession(response);
  return RecoveryEnrollDTOSchema.parse(await response.json());
}

function enrollmentSecret(uri: string) {
  const secret = new URL(uri).searchParams.get('secret');
  if (!secret) throw new Error('Missing enrollment secret');
  return secret;
}

function confirm(totp: string, cookie: string) {
  return write(`${API}/confirm`, { totp }, cookie);
}

async function login(email: string, password: string, totp: string) {
  const csrf = await http('/api/auth/csrf');
  assert.equal(csrf.status, 200);
  const { csrfToken } = await csrf.json() as { csrfToken: string };
  const response = await http('/api/auth/callback/credentials', {
    method: 'POST',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ email, password, totp, csrfToken, mode: 'password', rememberDevice: 'false' }),
  }, cookiePairs(csrf).join('; '));
  assert.equal(response.status, 302);
  return cookiePairs(response).filter((pair) => /authjs\.session-token(?:\.\d+)?=.+/.test(pair)).join('; ');
}

async function userRow(id: string) {
  return db.user.findUniqueOrThrow({ where: { id } });
}

function assertOldFactors(actual: Awaited<ReturnType<typeof userRow>>, before: typeof actual) {
  assert.ok(actual.passwordHash === before.passwordHash && actual.totpSecret === before.totpSecret);
  assert.equal(actual.totpEnabled, before.totpEnabled);
  assert.equal(actual.passwordlessEnabled, before.passwordlessEnabled);
}

async function twoOverlappingStarts(id: string, requests: [() => Promise<Response>, () => Promise<Response>]) {
  let pending: Promise<PromiseSettledResult<Response>[]> | undefined;
  try {
    await db.$transaction(async (tx) => {
      await tx.$queryRaw`SELECT id FROM "User" WHERE id = ${id} FOR UPDATE`;
      pending = Promise.allSettled(requests.map((request) => request()));
      const deadline = Date.now() + 3_000;
      while (Date.now() < deadline) {
        const [row] = await db.$queryRaw<{ waiting: number }[]>`
          SELECT count(*)::int AS waiting FROM pg_stat_activity
          WHERE datname = current_database() AND wait_event_type = 'Lock'
            AND query LIKE '%FROM "User"%' AND query LIKE '%FOR UPDATE%'
        `;
        if (row.waiting === 2) return;
        await delay(25);
      }
      assert.fail('Both real requests must overlap at the PostgreSQL user lock');
    }, { timeout: 5_000 });
  } finally {
    await pending;
  }
  assert.ok(pending);
  return (await pending).map((result) => {
    if (result.status !== 'fulfilled') throw new Error('Concurrent recovery HTTP request failed');
    return result.value;
  });
}

function terminal(mode: 'owner' | 'legacy', id: string, reason: string, password = '') {
  try {
    const receipt = execFileSync('python3', [DRIVER, mode, id, reason], {
      input: password + '\n', encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'], timeout: 25_000,
      env: { ...process.env, DATABASE_URL: databaseUrl },
    });
    return JSON.parse(receipt) as { permit?: string; hiddenPrompts?: number; guardExit?: number };
  } catch {
    throw new Error(`M7-T5 ${mode} CLI terminal check failed`);
  }
}

describe('M7-T5 real standalone and PostgreSQL 17 recovery', {
  skip: !enabled && 'set M7T5_REQUIRE_HTTP=1 for the dedicated standalone acceptance',
}, () => {
  before(async () => {
    assert.ok(process.platform === 'linux' && process.geteuid?.() === 0, 'Linux OS-owner required for the real TTY');
    db = new PrismaClient({ datasourceUrl: failIfUnsafeDatabase(databaseUrl) });
    const [identity] = await db.$queryRaw<{ db: string; major: number }[]>`
      SELECT current_database() AS db, current_setting('server_version_num')::int / 10000 AS major
    `;
    assert.deepEqual(identity, { db: DB_NAME, major: 17 });
    assert.equal(await db.user.count(), 0, 'Use a fresh acceptance database');
    assert.equal((await http('/admin-recovery')).status, 200);
  });
  after(() => db?.$disconnect());

  test('E-10/E-15 lone administrator uses a real OS-owner TTY, pending password and fresh login', { timeout: 100_000 }, async () => {
    const { user, secret } = await fixture(0);
    assert.equal(await db.user.count({ where: { role: 'ADMIN', disabled: false } }), 1);
    assert.equal(user.recoveryCodes.length, 0);
    const oldDevice = await login(user.email, PASSWORD, authenticator.generate(secret));
    assert.ok(oldDevice);
    assert.equal((await http(ACCOUNT, {}, oldDevice)).status, 200);
    const live = await userRow(user.id);
    const reason = 'M7-T5 local owner acceptance';
    const password = `M7-T5!${randomBytes(12).toString('hex')}`;

    await denial(await write(`${API}/start`, { email: user.email }), 400, 'invalid');
    await denial(await write(`${ACCOUNT}/recovery-authorizations`, { targetUserId: user.id, reason }), 401);
    await denial(await write(`${ACCOUNT}/password`, { newPassword: password }), 401);
    const nonTty = spawnSync(process.execPath, [cli, '--id', user.id, '--reason', reason], {
      encoding: 'utf8', env: { ...process.env, DATABASE_URL: databaseUrl }, timeout: 10_000,
    });
    assert.equal(nonTty.status, 2);
    assert.equal(await db.adminRecoveryPermit.count(), 0);
    assert.equal(await db.adminRecoverySession.count(), 0);
    assert.equal(terminal('legacy', user.id, reason).guardExit, 3);
    assertOldFactors(await userRow(user.id), live);

    const receipt = terminal('owner', user.id, reason, password);
    assert.equal(receipt.hiddenPrompts, 2);
    assert.ok(receipt.permit && /^[A-Za-z0-9_-]{43}$/.test(receipt.permit));
    const permit = await db.adminRecoveryPermit.findUniqueOrThrow({ where: { tokenHash: hashRecoveryPermitToken(receipt.permit) } });
    assert.equal(await db.adminRecoveryPermit.count(), 1);
    assert.equal(permit.targetUserId, user.id);
    assert.equal(permit.reason, reason);
    assert.equal(permit.sessionVersion, live.sessionVersion);
    assert.equal(permit.source, 'SERVER_OWNER');
    assert.equal(permit.issuedById, null);
    assert.equal(permit.consumedAt, null);
    assert.equal(permit.expiresAt.getTime() - permit.createdAt.getTime(), 900_000);
    assert.ok(permit.pendingPasswordHash && await verifySecret(permit.pendingPasswordHash, password));
    assertOldFactors(await userRow(user.id), live);
    assert.equal((await http(ACCOUNT, {}, oldDevice)).status, 200);

    const { cookie } = await restricted(await start(user.email, receipt.permit, 'PERMIT'));
    assert.ok((await db.adminRecoveryPermit.findUniqueOrThrow({ where: { id: permit.id } })).consumedAt);
    await accountDenied(cookie);
    await accountDenied(oldDevice);
    const { otpauthUri } = await enroll(cookie);
    const nextSecret = enrollmentSecret(otpauthUri);
    const codesInWindow = new Set([-1, 0, 1].map((offset) =>
      authenticator.clone({ epoch: Date.now() + offset * 30_000 }).generate(nextSecret)));
    const invalid = ['000000', '111111', '222222', '333333'].find((candidate) => !codesInWindow.has(candidate));
    assert.ok(invalid);
    await denial(await write(`${API}/confirm`, { totp: invalid, newPassword: password }, cookie), 400, 'invalid');
    await denial(await confirm(invalid, cookie), 401, 'bad_credentials');
    assertOldFactors(await userRow(user.id), live);
    assert.equal(await db.auditLog.count({ where: { target: user.id, action: 'recovery.completed' } }), 0);
    const pending = await db.adminRecoverySession.findUniqueOrThrow({ where: { tokenHash: tokenHash(cookie) } });
    assert.ok(pending.pendingPasswordHash === permit.pendingPasswordHash);
    assert.equal(pending.failedAttempts, 1);
    assert.equal(pending.completedAt, null);

    const response = await confirm(authenticator.generate(nextSecret), cookie);
    assert.equal(response.status, 200);
    assertNoSession(response);
    assert.ok(response.headers.getSetCookie().some((entry) => entry.startsWith('pj_recovery=;') && entry.includes('Max-Age=0')));
    const result = RecoveryCompleteDTOSchema.parse(await response.json());
    assert.equal(new Set(result.recoveryCodes).size, 10);
    const recovered = await userRow(user.id);
    assert.ok(recovered.totpSecret && decrypt(recovered.totpSecret) === nextSecret);
    assert.ok(recovered.passwordHash === permit.pendingPasswordHash && await verifySecret(recovered.passwordHash, password));
    assert.equal(await verifySecret(recovered.passwordHash, PASSWORD), false);
    assert.equal(recovered.sessionVersion, live.sessionVersion + 2);
    for (const [index, code] of result.recoveryCodes.entries()) {
      assert.ok(await verifySecret(recovered.recoveryCodes[index], code));
    }
    const completed = await db.adminRecoverySession.findUniqueOrThrow({ where: { id: pending.id } });
    assert.ok(completed.completedAt);
    assert.equal(completed.pendingSecretEncrypted, null);
    assert.equal(await db.adminDeviceSession.count({ where: { userId: user.id, revokedAt: { not: null } } }), 1);
    await denial(await confirm(authenticator.generate(nextSecret), cookie), 401);
    await denial(await start(user.email, receipt.permit, 'PERMIT'), 401);
    await accountDenied(oldDevice);
    await accountDenied();

    const audit = await db.auditLog.findMany({ where: { target: user.id, action: { startsWith: 'recovery.' } } });
    assert.deepEqual(audit.map(({ action }) => action).sort(), ['recovery.completed', 'recovery.issued', 'recovery.started']);
    const issued = audit.find(({ action }) => action === 'recovery.issued');
    const done = audit.find(({ action }) => action === 'recovery.completed');
    assert.ok(issued && done);
    assert.equal(issued.ip, 'local-cli');
    assert.equal(issued.actorId, null);
    assert.equal(done.actorId, user.id);
    for (const row of [issued, done]) {
      const meta = row.meta as Record<string, unknown>;
      assert.equal(meta.source, 'SERVER_OWNER');
      assert.equal(meta.passwordReset, true);
    }
    assert.equal((issued.meta as Record<string, unknown>).reason, reason);
    const auditText = JSON.stringify(audit);
    for (const value of [password, receipt.permit, cookie.split('=')[1], nextSecret, recovered.passwordHash, ...result.recoveryCodes]) {
      assert.equal(auditText.includes(value), false, 'audit must exclude recovery secrets');
    }

    await delay(30_000 - Date.now() % 30_000 + 100);
    assert.equal(Boolean(await login(user.email, PASSWORD, authenticator.generate(nextSecret))), false);
    assert.equal(Boolean(await login(user.email, password, authenticator.generate(secret))), false);
    const fresh = await login(user.email, password, authenticator.generate(nextSecret));
    assert.ok(fresh);
    assert.equal((await http(ACCOUNT, {}, fresh)).status, 200);
  });

  test('E-11 concurrent same code has one winner and one durable consumption', async () => {
    const { user, codes } = await fixture(2);
    const attempt = () => start(user.email, codes[0]);
    const responses = await twoOverlappingStarts(user.id, [attempt, attempt]);
    assert.deepEqual(responses.map(({ status }) => status).sort(), [200, 401]);
    const winner = await restricted(responses.find(({ status }) => status === 200)!);
    await denial(responses.find(({ status }) => status === 401)!, 401, 'bad_credentials');
    await denial(await attempt(), 401, 'bad_credentials');
    await accountDenied(winner.cookie);
    const kept = await userRow(user.id);
    assertOldFactors(kept, user);
    assert.equal(kept.sessionVersion, user.sessionVersion + 1);
    assert.ok(kept.recoveryCodes.length === 1 && kept.recoveryCodes[0] === user.recoveryCodes[1]);
    assert.equal(await db.adminRecoverySession.count({ where: { userId: user.id, revokedAt: null } }), 1);
    assert.equal(await db.auditLog.count({ where: { target: user.id, action: 'recovery.started' } }), 1);
  });

  test('E-11 different concurrent codes both stay spent and only the latest restricted session survives', async () => {
    const { user, codes } = await fixture(3);
    const responses = await twoOverlappingStarts(user.id, [
      () => start(user.email, codes[0]), () => start(user.email, codes[1]),
    ]);
    const results = await Promise.all(responses.map(restricted));
    for (const code of codes.slice(0, 2)) await denial(await start(user.email, code), 401, 'bad_credentials');
    const state = await userRow(user.id);
    assertOldFactors(state, user);
    assert.equal(state.sessionVersion, user.sessionVersion + 2);
    assert.ok(state.recoveryCodes.length === 1 && state.recoveryCodes[0] === user.recoveryCodes[2]);
    const sessions = await db.adminRecoverySession.findMany({ where: { userId: user.id } });
    assert.equal(sessions.length, 2);
    assert.equal(await db.auditLog.count({ where: { target: user.id, action: 'recovery.started' } }), 2);
    for (const { cookie } of results) {
      const row = sessions.find((session) => session.tokenHash === tokenHash(cookie));
      assert.ok(row);
      const latest = row.sessionVersion === state.sessionVersion;
      assert.equal(row.revokedAt === null, latest);
      if (latest) await enroll(cookie);
      else await denial(await write(`${API}/enroll`, {}, cookie), 401, 'bad_credentials');
      await accountDenied(cookie);
    }
  });

  test('E-14 interrupted re-entry preserves URI and deadline; expired confirmation cannot replace old factors', async () => {
    const { user, codes } = await fixture(2);
    const { cookie, expiresAt } = await restricted(await start(user.email, codes[0]));
    const first = await enroll(cookie);
    const again = await enroll(cookie);
    assert.ok(first.otpauthUri === again.otpauthUri);
    assert.equal(first.expiresAt, again.expiresAt);
    assert.equal(first.expiresAt, expiresAt);
    assertOldFactors(await userRow(user.id), user);
    await accountDenied(cookie);

    const hash = tokenHash(cookie);
    const elapsed = new Date(Date.now() - 1_000);
    await db.adminRecoverySession.update({ where: { tokenHash: hash }, data: { expiresAt: elapsed, pendingUntil: elapsed } });
    await denial(await confirm(authenticator.generate(enrollmentSecret(first.otpauthUri)), cookie), 401, 'recovery_expired');
    assertOldFactors(await userRow(user.id), user);
    const expired = await db.adminRecoverySession.findUniqueOrThrow({ where: { tokenHash: hash } });
    assert.ok(expired.revokedAt);
    assert.equal(expired.completedAt, null);
    await denial(await write(`${API}/enroll`, {}, cookie), 401, 'bad_credentials');
    await denial(await start(user.email, codes[0]), 401, 'bad_credentials');
    const restarted = await restricted(await start(user.email, codes[1]));
    assert.ok(restarted.cookie !== cookie);
    const newEnroll = await enroll(restarted.cookie);
    assert.ok(newEnroll.otpauthUri !== first.otpauthUri);
    assertOldFactors(await userRow(user.id), user);
    assert.equal(await db.auditLog.count({ where: { target: user.id, action: 'recovery.completed' } }), 0);
  });
});
