import assert from 'node:assert/strict';
import { fork, type ChildProcess } from 'node:child_process';
import { randomBytes, randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { readFileSync } from 'node:fs';
import { createConnection, createServer, type Server, type Socket } from 'node:net';
import path from 'node:path';
import { after, before, describe, test } from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { PrismaClient, type AdminDeviceSession, type Role } from '@prisma/client';
import { decode } from 'next-auth/jwt';
import { authenticator } from 'otplib';
import {
  AccountDTOSchema, ActionGrantDTOSchema, SessionActivityDTOSchema, type ActionPurpose,
} from '../src/lib/contracts/account';
import { RecoveryEnrollDTOSchema } from '../src/lib/contracts/recovery';
import { encrypt, hashSecret, verifySecret } from '../src/lib/server/admin/crypto';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const STEP = 30_000;
const START = Math.floor(Date.now() / STEP) * STEP + 1_000;
const ACCOUNT = '/api/admin/account';
const ACTIVITY = ACCOUNT + '/session/activity';
const SESSION = '/api/auth/session';
const COOKIE = '__Secure-authjs.session-token';
const PASSWORD = 'm7t2-synthetic-password-47!';
const RECOVERY = 'a12b34c56d';
const secret = randomBytes(32).toString('base64url');
const totpKey = randomBytes(32).toString('base64');
let db: PrismaClient;
let server: ChildProcess | undefined;
let wire: ReturnType<typeof databaseWire> | undefined;
let origin: string;
let now: number;
const users: string[] = [];

async function listen(listener: Server) {
  listener.listen(0, '127.0.0.1');
  await once(listener, 'listening');
  const address = listener.address();
  assert.ok(address && typeof address !== 'string');
  return address.port;
}

// Disconnect only the standalone process from PostgreSQL. The assertions retain a
// separate connection so a failed HTTP request cannot be mistaken for a failed check.
function databaseWire(target: URL) {
  let available = true;
  const sockets = new Set<Socket>();
  const listener = createServer((client) => {
    if (!available) {
      client.destroy();
      return;
    }
    const upstream = createConnection(Number(target.port || 5432), target.hostname);
    sockets.add(client);
    sockets.add(upstream);
    client.on('error', () => upstream.destroy());
    upstream.on('error', () => client.destroy());
    client.once('close', () => { sockets.delete(client); upstream.destroy(); });
    upstream.once('close', () => { sockets.delete(upstream); client.destroy(); });
    client.pipe(upstream).pipe(client);
  });
  return {
    listener,
    disconnect() {
      available = false;
      for (const socket of sockets) socket.destroy();
    },
  };
}

function dedicatedUrl() {
  const raw = process.env.M7T2_TEST_DATABASE_URL;
  assert.ok(raw, 'Set M7T2_TEST_DATABASE_URL to a dedicated PostgreSQL 17 test database');
  const url = new URL(raw);
  assert.ok(['postgresql:', 'postgres:'].includes(url.protocol));
  assert.ok(['127.0.0.1', 'localhost'].includes(url.hostname));
  assert.match(url.pathname, /^\/m7t2_session_http(?:_[a-z0-9]+)?$/);
  assert.equal(url.search, '', 'Use the dedicated database without Prisma URL overrides');
  return url;
}

async function clock(epoch: number) {
  assert.ok(server?.connected, 'Standalone test server IPC disconnected');
  const signal = AbortSignal.timeout(10_000);
  const reply = once(server, 'message', { signal });
  server.send({ now: epoch });
  const [confirmed] = await reply;
  assert.deepEqual(confirmed, { now: epoch });
  now = epoch;
}

async function request(route: string, cookie?: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  if (cookie) headers.set('cookie', cookie);
  if (init.method === 'POST' || init.method === 'PATCH') headers.set('origin', origin);
  return fetch(origin + route, { redirect: 'manual', signal: AbortSignal.timeout(40_000), ...init, headers });
}

function json(route: string, cookie: string, body: unknown, method = 'POST') {
  return request(route, cookie, { method, body: JSON.stringify(body), headers: { 'content-type': 'application/json' } });
}

function pair(setCookie: string) {
  return setCookie.split(';', 1)[0];
}

function cookieHeaders(response: Response) {
  return response.headers.getSetCookie().filter((value) => value.startsWith(COOKIE + '='));
}

function expectCleared(response: Response) {
  const cookies = cookieHeaders(response);
  assert.ok(cookies.length > 0, 'Response omitted the session deletion cookie');
  for (const value of cookies) {
    const maxAge = /;\s*Max-Age=(-?\d+)/i.exec(value)?.[1];
    const expires = /;\s*Expires=([A-Za-z]{3}, [^;,]+)/i.exec(value)?.[1];
    const empty = pair(value) === COOKIE + '=';
    const expired = maxAge === undefined ? Date.parse(expires ?? '') <= now : Number(maxAge) <= 0;
    assert.ok(empty && expired, `Cookie deletion must be empty and expired (empty=${empty}, maxAge=${maxAge}, expires=${expires})`);
  }
}

async function form(route: string, fields: Record<string, string>, cookie?: string) {
  const csrf = await request('/api/auth/csrf', cookie);
  assert.equal(csrf.status, 200);
  const { csrfToken } = await csrf.json() as { csrfToken: string };
  const csrfCookie = csrf.headers.getSetCookie().find((value) => /^(?:__Host-)?authjs\.csrf-token=/.test(value));
  assert.ok(csrfCookie, 'Auth.js did not issue a CSRF cookie');
  return request(route, [cookie, pair(csrfCookie)].filter(Boolean).join('; '), {
    method: 'POST', body: new URLSearchParams({ csrfToken, callbackUrl: '/admin/stats', ...fields }),
  });
}

async function member(role: Role = 'ADMIN') {
  const seed = authenticator.generateSecret();
  const user = await db.user.create({
    data: {
      name: 'Session acceptance', email: `m7t2-${randomUUID()}@example.test`, role,
      passwordHash: await hashSecret(PASSWORD), recoveryCodes: [await hashSecret(RECOVERY)],
      totpEnabled: true, totpSecret: encrypt(seed),
    },
  });
  users.push(user.id);
  return { user, code: () => authenticator.clone({ epoch: now }).generate(seed) };
}

type Member = Awaited<ReturnType<typeof member>>;
function credentials(actor: Member, fields: Record<string, string> = {}) {
  return form('/api/auth/callback/credentials', {
    email: actor.user.email, mode: 'password', password: PASSWORD, totp: actor.code(),
    rememberDevice: 'false', ...fields,
  });
}

async function acceptCookie(response: Response, sid: string, deadline: number, absolute: number | null) {
  const cookies = cookieHeaders(response);
  assert.equal(cookies.length, 1);
  const value = cookies[0];
  const cookie = pair(value);
  const token = await decode({ token: cookie.slice(COOKIE.length + 1), secret, salt: COOKIE });
  assert.ok(token?.exp && token.sid === sid, 'JWT belongs to the actual device returned by the account API');
  assert.equal(token.effectiveExpiresAt, new Date(deadline).toISOString());
  assert.equal(token.absoluteExpiresAt, absolute === null ? null : new Date(absolute).toISOString());
  const expires = /;\s*Expires=([^;]+)/i.exec(value)?.[1];
  const maxAge = Number(/;\s*Max-Age=(\d+)/i.exec(value)?.[1]);
  const expiryMs = token.exp * 1_000;
  assert.equal(Date.parse(expires ?? ''), expiryMs);
  assert.equal(maxAge, token.exp - Math.floor(now / 1_000));
  assert.ok(deadline - expiryMs >= 0 && deadline - expiryMs < 2_000);
  for (const attribute of [/;\s*HttpOnly/i, /;\s*Secure/i, /;\s*SameSite=Lax/i]) {
    assert.ok(attribute.test(value), 'Expected security attributes on session cookie');
  }
  return { cookie, expiryMs };
}

async function device(id: string) {
  return db.adminDeviceSession.findUniqueOrThrow({ where: { id } });
}

async function account(cookie: string, actor: Member) {
  const response = await request(ACCOUNT, cookie);
  assert.equal(response.status, 200);
  const body = AccountDTOSchema.parse(await response.json());
  assert.equal(body.id, actor.user.id);
  return body.currentDevice;
}

async function signIn(actor: Member, remembered = false, fields: Record<string, string> = {}) {
  const response = await credentials(actor, { rememberDevice: String(remembered), ...fields });
  assert.equal(response.status, 302);
  assert.equal(new URL(response.headers.get('location') ?? '', origin).pathname, '/admin/stats');
  const session = cookieHeaders(response)[0];
  assert.ok(session, 'Credentials response omitted session cookie');
  const current = await account(pair(session), actor);
  const row = await device(current.id);
  const absolute = remembered ? now + 30 * DAY : null;
  const deadline = now + (remembered ? 7 * DAY : 2 * HOUR);
  assert.equal(row.remembered, remembered);
  assert.equal(row.createdAt.getTime(), now);
  assert.equal(row.lastActivityAt.getTime(), now);
  assert.equal(row.hardExpiresAt?.getTime(), now + (remembered ? 30 * DAY : 12 * HOUR));
  assert.equal(Date.parse(current.effectiveExpiresAt), deadline);
  return { row, ...(await acceptCookie(response, row.id, deadline, absolute)) };
}

async function renew(cookie: string, row: AdminDeviceSession) {
  const response = await json(ACTIVITY, cookie, {});
  assert.equal(response.status, 200);
  const body = SessionActivityDTOSchema.parse(await response.json());
  assert.ok(row.hardExpiresAt);
  const deadline = Math.min(now + (row.remembered ? 7 * DAY : 2 * HOUR), row.hardExpiresAt.getTime());
  const absolute = row.remembered ? row.hardExpiresAt.getTime() : null;
  assert.equal(Date.parse(body.effectiveExpiresAt), deadline);
  const updated = await device(row.id);
  assert.equal(updated.lastActivityAt.getTime(), now);
  assert.deepEqual(updated.hardExpiresAt, row.hardExpiresAt);
  assert.deepEqual(updated.absoluteExpiresAt, row.absoluteExpiresAt);
  return acceptCookie(response, row.id, deadline, absolute);
}

async function deny(cookie: string, expected = 401) {
  const reason = expected === 403 ? 'account_disabled' : 'unauthorized';
  const protectedRead = await request(ACCOUNT, cookie);
  assert.equal(protectedRead.status, expected);
  assert.equal((await protectedRead.json()).error, reason);
  expectCleared(protectedRead);
  const activity = await json(ACTIVITY, cookie, {});
  assert.equal(activity.status, expected);
  assert.equal((await activity.json()).error, reason);
  expectCleared(activity);
  // Each request gets the original credential, even after a preceding deletion response.
  const refreshed = await request(SESSION, cookie);
  assert.equal(refreshed.status, 200);
  assert.equal(await refreshed.json(), null);
  expectCleared(refreshed);
}

async function boundary(cookie: string, row: AdminDeviceSession, cutoff: number, activityAt: number) {
  await clock(cutoff - 1);
  assert.equal((await request(ACCOUNT, cookie)).status, 200);
  for (const at of [cutoff, cutoff + 1]) {
    await clock(at);
    await deny(cookie);
    assert.equal((await device(row.id)).lastActivityAt.getTime(), activityAt);
  }
}

async function grant(actor: Member, cookie: string, purpose: ActionPurpose, targetId?: string) {
  const response = await json(ACCOUNT + '/reauth', cookie,
    { purpose, targetId, password: PASSWORD, totp: actor.code() });
  assert.equal(response.status, 200);
  const body = ActionGrantDTOSchema.parse(await response.json());
  assert.equal(body.purpose, purpose);
  return body.token;
}

function failure(response: Response) {
  const url = new URL(response.headers.get('location') ?? '', origin);
  assert.equal(url.origin, origin);
  assert.equal(url.pathname, '/admin-login');
  assert.equal(cookieHeaders(response).length, 0);
  return { status: response.status, search: url.search };
}

async function signOutWhileDeviceLocked(session: Awaited<ReturnType<typeof signIn>>) {
  let pending: Promise<Response> | undefined;
  let settled = false;
  await db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT id FROM "AdminDeviceSession" WHERE id = ${session.row.id} FOR UPDATE`;
    pending = form('/api/auth/signout', { callbackUrl: '/admin-login' }, session.cookie).finally(() => {
      settled = true;
    });
    void pending.catch(() => {});
    // An acknowledgement emitted before the revoke commits would be observable
    // while PostgreSQL still blocks the revoke on this device row.
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const [lock] = await tx.$queryRaw<Array<{ waiting: boolean }>>`
        SELECT EXISTS (
          SELECT 1 FROM pg_stat_activity
          WHERE datname = current_database() AND pg_backend_pid() = ANY(pg_blocking_pids(pid))
        ) AS waiting
      `;
      assert.equal(settled, false, 'signOut responded before the device row lock was released');
      if (lock.waiting) return;
      await delay(50);
    }
    assert.fail('signOut did not reach its device revocation write');
  }, { timeout: 10_000 });
  assert.ok(pending);
  return pending;
}

describe('M7-T2 standalone session HTTP', {
  skip: process.env.M7T2_REQUIRE_HTTP !== '1' && !process.env.M7T2_TEST_DATABASE_URL
    ? 'Set M7T2_REQUIRE_HTTP=1 and M7T2_TEST_DATABASE_URL for standalone acceptance'
    : false,
  timeout: 180_000,
}, () => {
  before(async () => {
    const target = dedicatedUrl();
    db = new PrismaClient({ datasources: { db: { url: target.href } } });
    const [version] = await db.$queryRaw<Array<{ major: number }>>`
      SELECT (current_setting('server_version_num')::int / 10000) AS major
    `;
    assert.equal(version.major, 17);
    const pkg = JSON.parse(readFileSync('package.json', 'utf8'));
    const installed = JSON.parse(readFileSync('node_modules/next-auth/package.json', 'utf8'));
    assert.equal(pkg.dependencies['next-auth'], '5.0.0-beta.32');
    assert.equal(installed.version, pkg.dependencies['next-auth']);

    wire = databaseWire(target);
    const proxied = new URL(target);
    proxied.hostname = '127.0.0.1';
    proxied.port = String(await listen(wire.listener));
    const reservation = createServer();
    const port = await listen(reservation);
    await new Promise<void>((resolve) => reservation.close(() => resolve()));
    origin = `http://localhost:${port}`;
    process.env.ADMIN_TOTP_KEY = totpKey;
    server = fork(path.resolve('.next/standalone/server.js'), [], {
      execArgv: ['--import', path.resolve('docs/acceptance/admin-session/http-clock.mjs')],
      stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
      env: {
        ...process.env, NODE_ENV: 'production', HOSTNAME: '127.0.0.1', PORT: String(port),
        DATABASE_URL: proxied.href, AUTH_SECRET: secret, APP_ORIGIN: origin,
        AUTH_URL: origin, NEXT_PUBLIC_SITE_URL: origin, M7T2_HTTP_CLOCK: '1',
      },
    });
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (server.exitCode !== null || server.signalCode !== null) break;
      const ready = await request('/api/auth/csrf').catch(() => null);
      if (ready?.ok) {
        await ready.body?.cancel();
        await clock(START);
        return;
      }
      await ready?.body?.cancel();
      await delay(250);
    }
    assert.fail('Standalone did not start; run pnpm build and verify the isolated runtime configuration');
  });

  after(async () => {
    if (server?.exitCode === null && server.signalCode === null) {
      const stopped = once(server, 'exit', { signal: AbortSignal.timeout(10_000) });
      server.kill();
      await stopped;
    }
    wire?.disconnect();
    if (wire?.listener.listening) await new Promise<void>((resolve) => wire?.listener.close(() => resolve()));
    if (db) {
      try {
        if (users.length) await db.user.deleteMany({ where: { id: { in: users } } });
      } finally {
        await db.$disconnect();
      }
    }
  });

  test('E-01/E-69/E-71: ordinary login, read-only SSR, HTTP activity and the 12h cap', async () => {
    const actor = await member();
    const initial = await signIn(actor);
    const issued = now;
    await clock(issued + HOUR);
    const ssr = await request('/admin/account', initial.cookie);
    assert.equal(ssr.status, 200);
    assert.match(await ssr.text(), /Personal information/);
    assert.equal(cookieHeaders(ssr).length, 0);
    const read = await request(SESSION, initial.cookie);
    assert.equal((await read.json()).user.id, actor.user.id);
    const refreshed = await acceptCookie(read, initial.row.id, issued + 2 * HOUR, null);
    assert.equal(refreshed.expiryMs, initial.expiryMs);
    assert.equal((await device(initial.row.id)).lastActivityAt.getTime(), issued);

    let renewed = await renew(initial.cookie, initial.row);
    assert.ok(renewed.expiryMs > initial.expiryMs, 'Activity advances the actual JWT and Set-Cookie');
    for (let hour = 2; hour <= 11; hour += 1) {
      await clock(issued + hour * HOUR);
      renewed = await renew(renewed.cookie, initial.row);
    }
    await boundary(renewed.cookie, initial.row, issued + 12 * HOUR, issued + 11 * HOUR);
  });

  test('E-01/E-02/E-69: ordinary 2h and remembered 7d idle cutoffs reject equality and later', async () => {
    for (const [remembered, idle] of [[false, 2 * HOUR], [true, 7 * DAY]] as const) {
      const actor = await member();
      const issued = now;
      const session = await signIn(actor, remembered);
      await boundary(session.cookie, session.row, issued + idle, issued);
    }
  });

  test('E-01/E-69: remembered activity repeatedly renews and stays within 30 days', async () => {
    const actor = await member();
    const issued = now;
    const initial = await signIn(actor, true);
    let session = initial;
    for (const day of [6, 12, 18, 24, 29]) {
      await clock(issued + day * DAY);
      session = { row: initial.row, ...await renew(session.cookie, initial.row) };
    }
    await boundary(session.cookie, initial.row, issued + 30 * DAY, issued + 29 * DAY);
  });

  for (const action of ['password', '2fa/reset', 'logout-all', 'device-revoke', 'signout', 'disabled', 'version'] as const) {
    test(`E-03/E-70/E-71: ${action} changes the next protected request for the original cookie`, async () => {
      const actor = await member(action === 'disabled' || action === 'version' ? 'SALES' : 'ADMIN');
      const first = await signIn(actor, true);
      await clock(now + STEP);
      const second = await signIn(actor, true);
      await clock(now + STEP);
      let rejects = [first, second];
      let survives: typeof first | undefined;
      let restrictedCookie: string | undefined;

      if (action === 'disabled' || action === 'version') {
        const admin = await member();
        const operator = await signIn(admin);
        const result = await json(`/api/admin/users/${actor.user.id}`, operator.cookie,
          action === 'disabled' ? { disabled: true } : { role: 'EDITOR' }, 'PATCH');
        assert.equal(result.status, 200);
        const updated = await db.user.findUniqueOrThrow({ where: { id: actor.user.id } });
        assert.equal(updated.disabled, action === 'disabled');
        assert.equal(updated.sessionVersion, actor.user.sessionVersion + 1);
      } else if (action === 'signout') {
        const response = await signOutWhileDeviceLocked(first);
        assert.equal(response.status, 302);
        expectCleared(response);
        assert.equal((await device(first.row.id)).revokedReason, 'sign_out');
        rejects = [first];
        survives = second;
      } else {
        const changes = {
          password: { route: '/password', purpose: 'PASSWORD' },
          '2fa/reset': { route: '/2fa/reset', purpose: 'TOTP_RESET' },
          'logout-all': { route: '/logout-all', purpose: 'LOGOUT_ALL' },
          'device-revoke': { route: `/devices/${second.row.id}/revoke`, purpose: 'DEVICE_REVOKE' },
        } as const;
        const change = changes[action];
        const actionGrant = await grant(actor, first.cookie, change.purpose,
          action === 'device-revoke' ? second.row.id : undefined);
        const newPassword = 'm7t2-synthetic-new-password-90!';
        const response = await json(ACCOUNT + change.route, first.cookie,
          action === 'password' ? { actionGrant, newPassword } : { actionGrant });
        assert.equal(response.status, 200);
        if (action === 'logout-all') expectCleared(response);
        if (action === '2fa/reset') {
          const body = await response.json();
          assert.equal(body.reenrollRequired, true);
          assert.equal(new URL(body.enrollLink).pathname, '/admin-recovery');
          const restricted = response.headers.getSetCookie().find((value) => value.startsWith('pj_recovery='));
          assert.ok(restricted, 'Reset must issue the restricted rebind cookie');
          restrictedCookie = pair(restricted);
        }
        if (action === 'password') {
          const updated = await db.user.findUniqueOrThrow({ where: { id: actor.user.id } });
          assert.ok(await verifySecret(updated.passwordHash, newPassword));
        }
        if (action === 'device-revoke') {
          rejects = [second];
          survives = first;
        }
      }
      for (const session of rejects) {
        assert.ok(session.expiryMs > now, 'Original JWT is still within its signed lifetime');
        assert.ok((await device(session.row.id)).revokedAt, 'Revocation committed before the HTTP response');
        await deny(session.cookie, action === 'disabled' ? 403 : 401);
      }
      if (survives) {
        assert.equal((await device(survives.row.id)).revokedAt, null);
        await account(survives.cookie, actor);
      }
      if (restrictedCookie) {
        assert.equal((await request(ACCOUNT, restrictedCookie)).status, 401);
        const enroll = await json('/api/auth-admin/recovery/enroll', restrictedCookie, {});
        assert.equal(enroll.status, 200);
        const { otpauthUri } = RecoveryEnrollDTOSchema.parse(await enroll.json());
        const seed = new URL(otpauthUri).searchParams.get('secret');
        assert.ok(seed, 'Expected a new authenticator seed');
        const code = () => authenticator.clone({ epoch: now }).generate(seed);
        const confirm = await json('/api/auth-admin/recovery/confirm', restrictedCookie, { totp: code() });
        assert.equal(confirm.status, 200);
        const updated = await db.user.findUniqueOrThrow({ where: { id: actor.user.id } });
        assert.ok(updated.totpEnabled && updated.totpSecret !== actor.user.totpSecret);
        await clock(now + STEP);
        await signIn(actor, false, { totp: code() });
        await deny(first.cookie);
      }
    });
  }

  test('E-96: invalid mode, unenabled TOTP and recovery code share the same generic Credentials response', async () => {
    const actor = await member();
    const unknown = `missing-${randomUUID()}@example.test`;
    const generic = { status: 302, search: '?error=CredentialsSignin&code=credentials' };
    const rejected: Record<string, string>[] = [
      ...['recovery', 'PASSWORD', ' true ', 'totp ', '0'].map((mode) => ({ mode })),
      { mode: 'totp' },
      { recoveryCode: RECOVERY },
      { mode: 'totp', recoveryCode: RECOVERY },
      { recoveryCode: 'invalid-recovery-code' },
    ];
    for (const fields of rejected) {
      assert.deepEqual(failure(await credentials(actor, fields)), generic);
      assert.deepEqual(failure(await credentials(actor, { ...fields, email: unknown })), generic);
    }
    assert.equal(await db.adminDeviceSession.count({ where: { userId: actor.user.id } }), 0);
    const untouched = await db.user.findUniqueOrThrow({ where: { id: actor.user.id } });
    assert.equal(untouched.totpLastStep, null);
    assert.ok(untouched.recoveryCodes.join() === actor.user.recoveryCodes.join());
    assert.deepEqual(failure(await credentials(actor, { password: 'incorrect-password' })), generic);
    const first = await signIn(actor);
    await clock(now + STEP);
    const actionGrant = await grant(actor, first.cookie, 'LOGIN_MODE');
    assert.equal((await json(ACCOUNT + '/login-mode', first.cookie, { actionGrant, passwordlessEnabled: true }, 'PATCH')).status, 200);
    await clock(now + 10 * 60_000 + STEP);
    await signIn(actor, false, { mode: 'totp', password: 'ignored-in-totp-mode' });
  });

  test('E-96: configured Credentials rate limit rejects a correct code without consuming it', async () => {
    const actor = await member();
    for (let attempt = 0; attempt < 5; attempt += 1) {
      assert.equal(failure(await credentials(actor, { mode: 'totp' })).search, '?error=CredentialsSignin&code=credentials');
    }
    const limited = failure(await credentials(actor));
    assert.deepEqual(limited, { status: 302, search: '?error=CredentialsSignin&code=rate_limited' });
    assert.equal(await db.adminDeviceSession.count({ where: { userId: actor.user.id } }), 0);
    assert.equal((await db.user.findUniqueOrThrow({ where: { id: actor.user.id } })).totpLastStep, null);
    await clock(now + 10 * 60_000 + STEP);
    await signIn(actor);
  });

  test('E-70: a real database disconnect fails closed with a still-valid JWT', async () => {
    const actor = await member();
    const session = await signIn(actor, true);
    wire?.disconnect();
    for (const response of [await request(ACCOUNT, session.cookie), await json(ACTIVITY, session.cookie, {})]) {
      assert.equal(response.status, 503);
      assert.equal((await response.json()).error, 'service_unavailable');
      assert.equal(cookieHeaders(response).length, 0);
    }
    const ssr = await request('/admin/account', session.cookie);
    const markup = await ssr.text();
    assert.doesNotMatch(markup, /Personal information/);
    assert.equal(cookieHeaders(ssr).length, 0);
    const signout = await form('/api/auth/signout', { callbackUrl: '/admin-login' }, session.cookie);
    assert.equal(signout.status, 503);
    assert.equal(cookieHeaders(signout).length, 0);
    const current = await device(session.row.id);
    assert.deepEqual(current.lastActivityAt, session.row.lastActivityAt);
    assert.equal(current.revokedAt, null);
  });
});
