import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { after, before, describe, test } from 'node:test';
import type { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import type { ActionPurpose } from '../src/lib/contracts/account';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';
import { AppError } from '../src/lib/server/http/errors';

const databaseUrl = process.env.M7T6_TEST_DATABASE_URL;
if (!databaseUrl && process.env.M7T6_REQUIRE_DATABASE === 'true') {
  throw new Error('M7T6_TEST_DATABASE_URL is required');
}
if (databaseUrl) {
  const parsed = new URL(databaseUrl);
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(parsed.hostname);
  const dedicated = parsed.pathname === '/m7t6_test'
    || (process.env.CI === 'true' && parsed.pathname === '/e2e');
  if (!local || !dedicated || !['postgres:', 'postgresql:'].includes(parsed.protocol)) {
    throw new Error('M7T6 requires a dedicated loopback PostgreSQL test database');
  }
  process.env.DATABASE_URL = databaseUrl;
  process.env.APP_ENV = 'test';
  process.env.AUTH_SECRET ??= 'm7t6-db-test-only-auth-key-00000000';
  process.env.ADMIN_TOTP_KEY ??= Buffer.alloc(32, 16).toString('base64');
}

const PASSWORD = 'm7t6-test-current-password!';
const ids: string[] = [];
let db: PrismaClient;
let grants: import('../src/lib/server/admin/action-grant').ActionGrantService;
let security: import('../src/lib/server/admin/account-security').AccountSecurityService;
let permits: import('../src/lib/server/admin/recovery-authorizations').RecoveryAuthorizationService;
let now: Date;

before(async () => {
  if (!databaseUrl) return;
  ({ prisma: db } = await import('../src/lib/server/db'));
  const { createActionGrantService } = await import('../src/lib/server/admin/action-grant');
  const { createAccountSecurityService } = await import('../src/lib/server/admin/account-security');
  const { createRecoveryAuthorizationService } = await import('../src/lib/server/admin/recovery-authorizations');
  const clock = () => now;
  grants = createActionGrantService({ db, clock });
  security = createAccountSecurityService({ db, clock, actionGrants: grants });
  permits = createRecoveryAuthorizationService({ db, clock, actionGrants: grants });
});

after(async () => {
  if (!db) return;
  try {
    const users = { in: ids };
    await db.$transaction([
      db.auditLog.deleteMany({ where: { actorId: users } }),
      db.adminActionGrant.deleteMany({ where: { userId: users } }),
      db.user.deleteMany({ where: { id: users } }),
    ]);
  } finally {
    await db.$disconnect();
  }
});

async function account() {
  const secret = authenticator.generateSecret();
  const user = await db.user.create({ data: {
    email: `m7t6-${randomUUID()}@example.test`,
    name: 'Concurrency acceptance account',
    role: 'ADMIN',
    passwordHash: await hashSecret(PASSWORD),
    totpEnabled: true,
    totpSecret: encrypt(secret),
  } });
  ids.push(user.id);
  const device = await addDevice(user);
  return { user, device, secret };
}

function addDevice(user: { id: string; sessionVersion: number }) {
  return db.adminDeviceSession.create({ data: {
    id: randomUUID(), userId: user.id, sessionVersion: user.sessionVersion,
    remembered: false, createdAt: now, lastActivityAt: now,
    hardExpiresAt: new Date(now.getTime() + 60 * 60_000),
  } });
}

type Actor = Awaited<ReturnType<typeof account>>;

function issue(actor: Actor, purpose: ActionPurpose, totp = authenticator.generate(actor.secret), targetId?: string) {
  return grants.issue({ userId: actor.user.id, sid: actor.device.id, password: PASSWORD, purpose, totp, targetId });
}

async function securityState(actor: Actor) {
  const userId = actor.user.id;
  const [user, devices, rows, auditCount] = await Promise.all([
    db.user.findUniqueOrThrow({ where: { id: userId } }),
    db.adminDeviceSession.findMany({ where: { userId }, orderBy: { id: 'asc' } }),
    db.adminActionGrant.findMany({ where: { userId }, orderBy: { id: 'asc' } }),
    db.auditLog.count({ where: { actorId: userId } }),
  ]);
  return { user, devices, rows, auditCount };
}

function assertCode(error: unknown, code: AppError['code']) {
  assert.ok(error instanceof AppError);
  assert.equal(error.code, code);
  return true;
}

function oneSuccess<T>(results: PromiseSettledResult<T>[], errorCode: AppError['code']) {
  const successes = results.filter((result) => result.status === 'fulfilled');
  const failures = results.filter((result) => result.status === 'rejected');
  assert.equal(successes.length, 1);
  assert.equal(failures.length, 1);
  assertCode(failures[0].reason, errorCode);
  return successes[0].value;
}

describe('M7-T6 PostgreSQL action transactions', { skip: !databaseUrl && 'no dedicated M7T6_TEST_DATABASE_URL' }, () => {
  test('E-72 two purposes compete for one step and issue one grant without renewing the device', async () => {
    now = new Date();
    const actor = await account();
    const totp = authenticator.generate(actor.secret);
    const winner = oneSuccess(await Promise.allSettled([
      issue(actor, 'PASSWORD', totp), issue(actor, 'LOGIN_MODE', totp),
    ]), 'bad_credentials');
    const state = await securityState(actor);
    assert.equal(state.rows.length, 1);
    assert.equal(state.rows[0].purpose, winner.purpose);
    assert.equal(+state.rows[0].expiresAt - +state.rows[0].createdAt, 5 * 60_000);
    assert.equal(state.rows[0].usedAt, null);
    assert.notEqual(state.user.totpLastStep, null);
    assert.equal(state.auditCount, 1);
    assert.deepEqual(state.devices, [actor.device]);
  });

  test('E-08 E-73 one grant commits at most one concurrent mode change and audit', async () => {
    now = new Date();
    const actor = await account();
    const grant = await issue(actor, 'LOGIN_MODE');
    const input = { userId: actor.user.id, sid: actor.device.id, grantToken: grant.token, passwordlessEnabled: true };
    oneSuccess(await Promise.allSettled([security.changeLoginMode(input), security.changeLoginMode(input)]), 'action_grant_invalid');
    const state = await securityState(actor);
    assert.equal(state.user.sessionVersion, actor.user.sessionVersion + 1);
    assert.equal(state.user.passwordlessEnabled, true);
    assert.equal(state.user.totpEnabled, true);
    assert.equal(state.user.totpSecret === actor.user.totpSecret, true);
    assert.equal(state.user.passwordHash === actor.user.passwordHash, true);
    assert.equal(state.devices[0].revokedReason, 'login_mode_change');
    assert.ok(state.rows[0].usedAt);
    assert.equal(await db.auditLog.count({ where: { actorId: actor.user.id, action: 'account.mode_change' } }), 1);
  });

  const invalidations = ['purpose', 'device', 'expired', 'revoked', 'credential version', 'disabled'] as const;
  for (const invalidation of invalidations) {
    test(`E-73 E-74 ${invalidation} leaves the mode, grant and audit unchanged`, async () => {
      now = new Date();
      const actor = await account();
      const grant = await issue(actor, invalidation === 'purpose' ? 'PASSWORD' : 'LOGIN_MODE');
      const device = invalidation === 'device' ? await addDevice(actor.user) : actor.device;
      if (invalidation === 'expired') now = grant.expiresAt;
      if (invalidation === 'revoked') {
        await db.adminDeviceSession.update({ where: { id: device.id }, data: { revokedAt: now } });
      }
      if (invalidation === 'credential version' || invalidation === 'disabled') {
        const data = invalidation === 'disabled' ? { disabled: true } : { sessionVersion: { increment: 1 } };
        await db.user.update({ where: { id: actor.user.id }, data });
      }
      const before = await securityState(actor);
      await assert.rejects(security.changeLoginMode({
        userId: actor.user.id, sid: device.id, grantToken: grant.token, passwordlessEnabled: true,
      }), (error) => assertCode(error, 'action_grant_invalid'));
      assert.deepEqual(await securityState(actor), before);
    });
  }

  test('E-73 E-74 target mismatch and loss of administrator role leave permit and grant unchanged', async () => {
    now = new Date();
    const actor = await account();
    const target = await account();
    const other = await account();
    const grant = await issue(actor, 'RECOVERY_AUTHORIZE', undefined, target.user.id);
    const input = { actorId: actor.user.id, sid: actor.device.id, reason: 'Acceptance fixture', grantToken: grant.token };
    const original = await securityState(actor);
    const originalTargets = await Promise.all([securityState(target), securityState(other)]);
    await assert.rejects(permits.issue({ ...input, targetId: other.user.id }), (error) => assertCode(error, 'action_grant_invalid'));
    assert.deepEqual(await securityState(actor), original);

    await db.user.update({ where: { id: actor.user.id }, data: { role: 'SALES' } });
    const demoted = await securityState(actor);
    await assert.rejects(permits.issue({ ...input, targetId: target.user.id }), (error) => assertCode(error, 'forbidden'));
    assert.deepEqual(await securityState(actor), demoted);
    assert.deepEqual(await Promise.all([securityState(target), securityState(other)]), originalTargets);
    assert.equal(await db.adminRecoveryPermit.count({ where: { issuedById: actor.user.id } }), 0);
  });
});
