import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Locator, type Page, type Response } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import type { AccountRole } from '../src/lib/contracts/account';
import { RecoveryPermitDTOSchema } from '../src/lib/contracts/recovery';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';

const REAUTH = '/api/admin/account/reauth';
const ISSUE = '/api/admin/account/recovery-authorizations';
const PASSWORD = 'e2e-target-recovery-only-926!';
const REASON = 'Account holder reported a lost authenticator';
const STEP_MS = 30_000;
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function account(label: string, role: AccountRole) {
  const secret = authenticator.generateSecret();
  const user = await db.user.create({ data: {
    email: `${label}-${randomUUID().slice(0, 8)}@example.test`,
    name: label === 'issuer' ? 'Test administrator' : 'Recovery account',
    role, passwordHash: await hashSecret(PASSWORD), totpEnabled: true, totpSecret: encrypt(secret),
  } });
  return { user, secret };
}

type Actor = Awaited<ReturnType<typeof account>>;

async function freshCode(actor: Actor) {
  const { totpLastStep } = await db.user.findUniqueOrThrow({ where: { id: actor.user.id }, select: { totpLastStep: true } });
  const step = Math.max(Math.floor(Date.now() / STEP_MS), (totpLastStep ?? -1) + 1);
  const delay = (step - 1) * STEP_MS + 350 - Date.now();
  if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));
  return authenticator.clone({ epoch: step * STEP_MS + 1_000 }).generate(actor.secret);
}

async function openUsers(page: Page, actor: Actor, touch = false) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(actor.user.email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(await freshCode(actor));
  await page.getByTestId('login-submit').click();
  await page.waitForURL(/\/admin\/stats$/, { waitUntil: 'domcontentloaded', timeout: 25_000 });
  if (touch) await page.getByRole('button', { name: '打开导航菜单' }).tap();
  const link = page.getByRole('link', { name: 'Account permissions', exact: true });
  await expect(link).toHaveAttribute('data-testid', 'admin-users-link');
  await frame(page, '00-entry');
  const read = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/admin/users'
    && response.request().method() === 'GET');
  await (touch ? link.tap() : link.click());
  expect((await read).status()).toBe(200);
  await expect(page).toHaveURL(/\/admin\/users$/);
}

function writes(page: Page) {
  const paths: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url()).pathname;
    if (request.method() === 'POST' && (url === REAUTH || url === ISSUE || url.endsWith('/reset-2fa'))) paths.push(url);
  });
  return paths;
}

async function frame(page: Page, label: string) {
  const out = process.env.M3T9_FRAMES_DIR;
  const viewport = page.viewportSize();
  if (!out || !viewport) return;
  const folder = path.join(out, String(viewport.width));
  mkdirSync(folder, { recursive: true });
  await page.screenshot({
    path: path.join(folder, label + '.png'), animations: 'disabled',
    mask: [page.getByTestId('recovery-permit-token'), page.getByTestId('reauth-password'), page.getByTestId('reauth-totp')],
    maskColor: '#e5e5e5',
  });
}

function postTo(suffix: string) {
  return (response: Response) => new URL(response.url()).pathname === suffix && response.request().method() === 'POST';
}

async function verifySelf(page: Page, issuer: Actor, target: Actor) {
  const responsePromise = page.waitForResponse(postTo(REAUTH));
  const password = page.getByLabel('Current password', { exact: true });
  const totp = page.getByLabel('6-digit authenticator code', { exact: true });
  await password.fill(PASSWORD);
  await totp.fill(await freshCode(issuer));
  await page.getByTestId('reauth-submit').click();
  const response = await responsePromise;
  expect(response.status()).toBe(200);
  const request = response.request().postDataJSON();
  expect(request.purpose).toBe('RECOVERY_AUTHORIZE');
  expect(request.targetId).toBe(target.user.id);
  const grants = await db.adminActionGrant.findMany({ where: { userId: issuer.user.id } });
  expect(grants).toHaveLength(1);
  const grant = grants[0];
  expect(grant).toMatchObject({ purpose: 'RECOVERY_AUTHORIZE', targetId: target.user.id, usedAt: null });
  await expect(page.getByTestId('reauth-password')).toHaveCount(0);
  await expect(page.getByTestId('reauth-totp')).toHaveCount(0);
  await expect(page.getByLabel('Reason for recovery', { exact: true })).toBeFocused();
  return grant.tokenHash;
}

async function measure(page: Page, type: 'work' | 'card', main: string, rail?: string) {
  const evidence = await page.evaluate(({ source, type, main, rail }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, rail, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, type, main, rail });
  expect(evidence.verdict.pass, JSON.stringify(evidence)).toBe(true);
  return evidence;
}

async function computed(locator: Locator) {
  return locator.evaluate((el) => {
    const css = getComputedStyle(el);
    return {
      border: css.borderTopWidth, borderColor: css.borderTopColor, radius: css.borderRadius, shadow: css.boxShadow,
      accent: css.getPropertyValue('--pj-accent').trim(), padding: css.paddingTop, gap: css.rowGap,
      outline: css.outlineColor,
    };
  });
}

async function assertBox(locator: Locator, isCard = false) {
  const style = await computed(locator);
  expect(style).toMatchObject({ border: '2px', borderColor: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none',
    accent: '#b45700', ...(isCard ? { padding: '16px', gap: '16px' } : {}),
  });
  return style;
}

const sizes = [
  { viewport: { width: 1920, height: 1080 }, hasTouch: false },
  { viewport: { width: 1440, height: 900 }, hasTouch: false },
  { viewport: { width: 390, height: 844 }, hasTouch: true },
];

for (const size of sizes) {
  test.describe(`${size.viewport.width}×${size.viewport.height}`, () => {
    test.use(size);
    test('E-13: a verified administrator issues one permit from another account row', async ({ page }, testInfo) => {
      test.setTimeout(90_000);
      const issuer = await account('issuer', 'ADMIN');
      const target = await account('target', 'SALES');
      const log = writes(page);
      await openUsers(page, issuer, size.hasTouch);
      await expect(page.getByRole('row').filter({ hasText: issuer.user.email })).toBeVisible();
      await expect(page.getByTestId(`user-authorize-recovery-${issuer.user.id}`)).toHaveCount(0);
      const button = page.getByTestId(`user-authorize-recovery-${target.user.id}`);
      await expect(button).toHaveAccessibleName('Authorize recovery');
      await expect(page.getByRole('row').filter({ hasText: target.user.email }).getByTestId(`user-authorize-recovery-${target.user.id}`)).toBeVisible();
      await button.scrollIntoViewIfNeeded();
      const rowStyle = await assertBox(button);
      const work = await measure(page, 'work', '.adm-table-wrap', size.hasTouch ? undefined : '.adm-side');
      await frame(page, '01-row');
      if (size.hasTouch) await button.tap();
      else {
        await button.focus();
        await expect(button).toBeFocused();
        await button.press('Enter');
      }
      const dialog = page.getByTestId('reauth-dialog');
      await expect(dialog).toBeVisible();
      await expect(dialog).toContainText(target.user.email);
      const dialogStyle = await assertBox(dialog, true);
      const verify = await measure(page, 'card', '[data-testid="reauth-dialog"]');
      if (size.hasTouch) {
        for (const control of [button, page.getByTestId('reauth-password'), page.getByTestId('reauth-totp'), page.getByTestId('reauth-submit')]) {
          const rect = await control.boundingBox();
          expect(rect?.height).toBeGreaterThanOrEqual(44);
          expect(rect?.width).toBeGreaterThanOrEqual(44);
        }
      }
      await frame(page, '02-verify');
      const grantHash = await verifySelf(page, issuer, target);
      expect(log).toEqual([REAUTH]);
      const reason = page.getByLabel('Reason for recovery', { exact: true });
      await reason.fill(REASON);
      expect((await computed(reason)).outline).toBe('rgb(180, 87, 0)');
      await frame(page, '03-confirm');
      if (size.viewport.width !== 1920) await page.clock.install();
      const issue = page.waitForResponse(postTo(ISSUE));
      const submit = page.getByTestId('reauth-confirm');
      if (size.hasTouch) await submit.tap();
      else await submit.press('Enter');
      const response = await issue;
      expect(response.status()).toBe(200);
      expect(response.headers()['cache-control']).toContain('no-store');
      const body = response.request().postDataJSON();
      expect(body.targetUserId).toBe(target.user.id);
      expect(body.reason).toBe(REASON);
      expect(createHash('sha256').update(body.actionGrant).digest('hex') === grantHash).toBe(true);
      const panel = page.getByTestId('recovery-permit-result');
      const title = panel.getByRole('heading', { name: 'Recovery permit issued', exact: true });
      await expect(title).toBeFocused();
      const token = panel.getByLabel('Recovery permit', { exact: true });
      const permit = RecoveryPermitDTOSchema.parse({
        token: await token.inputValue(),
        expiresAt: await panel.getByTestId('recovery-permit-deadline').getAttribute('datetime'),
      });
      const resultStyle = await assertBox(panel, true);
      const result = await measure(page, 'card', '[data-testid="recovery-permit-result"]');
      const evidence = JSON.stringify({ work, verify, result, rowStyle, dialogStyle, resultStyle }, null, 2);
      await testInfo.attach('density-and-style', { contentType: 'application/json', body: evidence });
      if (process.env.M3T9_FRAMES_DIR) {
        writeFileSync(path.join(process.env.M3T9_FRAMES_DIR, String(size.viewport.width), 'density-and-style.json'), evidence);
      }
      await frame(page, '04-issued-redacted');

      const permits = await db.adminRecoveryPermit.findMany({ where: { targetUserId: target.user.id } });
      expect(permits).toHaveLength(1);
      expect(permits[0]).toMatchObject({ issuedById: issuer.user.id, source: 'ADMIN', reason: REASON,
        tokenHash: createHash('sha256').update(permit.token).digest('hex'),
      });
      expect(permits[0].expiresAt.toISOString()).toBe(permit.expiresAt);
      expect(permits[0].expiresAt.getTime() - permits[0].createdAt.getTime()).toBe(15 * 60_000);
      const audit = await db.auditLog.findMany({ where: { action: 'recovery.issued', target: target.user.id } });
      expect(audit).toHaveLength(1);
      expect(audit[0]).toMatchObject({ actorId: issuer.user.id, target: target.user.id, meta: { source: 'ADMIN', reason: REASON } });
      const after = await db.user.findUniqueOrThrow({ where: { id: target.user.id } });
      for (const factor of ['totpSecret', 'totpEnabled', 'totpLastStep', 'passwordHash', 'passwordlessEnabled',
        'sessionVersion', 'recoveryCodes'] as const) {
        expect(JSON.stringify(after[factor]) === JSON.stringify(target.user[factor])).toBe(true);
      }
      if (size.viewport.width !== 1920) {
        const email = page.getByRole('textbox', { name: '邮箱', exact: true });
        if (size.hasTouch) await email.focus();
        const remaining = Date.parse(permit.expiresAt) - await page.evaluate(() => Date.now());
        await page.clock.fastForward(Math.max(0, remaining) + 1);
        await expect(token).toHaveCount(0);
        const expired = panel.getByRole('heading', { name: 'Recovery permit expired' });
        await expect(expired).toBeVisible();
        await expect(size.hasTouch ? email : expired).toBeFocused();
        await expired.scrollIntoViewIfNeeded();
        await frame(page, '05-expired');
        await panel.getByRole('button', { name: 'Return to account' }).click();
      } else {
        await panel.getByTestId('recovery-permit-dismiss').click();
      }
      await expect(token).toHaveCount(0);
      await expect(button).toBeFocused();
      expect(await page.evaluate((secret) => {
        const state = [location.href, document.cookie, JSON.stringify(localStorage), JSON.stringify(sessionStorage)];
        return state.some((value) => value.includes(secret));
      }, permit.token)).toBe(false);
      expect(log).toEqual([REAUTH, ISSUE]);
    });
  });
}

test('E-73: cancel is silent and a committed permit with lost response stays one issuance after reload', async ({ page }) => {
  test.setTimeout(100_000);
  const issuer = await account('issuer', 'ADMIN');
  const target = await account('target', 'EDITOR');
  const log = writes(page);
  await openUsers(page, issuer);
  const button = page.getByTestId(`user-authorize-recovery-${target.user.id}`);
  await button.click();
  await expect(page.getByTestId('reauth-dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('reauth-dialog')).toHaveCount(0);
  expect(log).toEqual([]);
  await expect(button).toBeFocused();
  await button.click();
  await verifySelf(page, issuer, target);
  await page.getByLabel('Reason for recovery', { exact: true }).fill(REASON);

  let committedStatus: number | undefined;
  await page.route('**' + ISSUE, async (route) => {
    const committed = await route.fetch({ maxRetries: 0 });
    committedStatus = committed.status();
    await route.abort('failed');
  });
  await page.getByTestId('reauth-confirm').click();
  const panel = page.getByTestId('recovery-permit-result');
  await expect(panel.getByRole('heading', { name: 'Issuance could not be confirmed', exact: true })).toBeFocused();
  expect(committedStatus).toBe(200);
  await expect(page.getByTestId('recovery-permit-token')).toHaveCount(0);
  const deadline = await panel.getByTestId('recovery-permit-deadline').getAttribute('datetime');
  const statusCheck = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/admin/users');
  await panel.getByRole('button', { name: 'Refresh account list', exact: true }).click();
  expect((await statusCheck).status()).toBe(200);
  await panel.getByTestId('recovery-permit-dismiss').click();
  await button.click();
  await expect(page.getByTestId('reauth-dialog')).toHaveCount(0);
  await expect(panel.getByTestId('recovery-permit-deadline')).toHaveAttribute('datetime', deadline!);
  await page.reload();
  await button.click();
  await expect(panel.getByTestId('recovery-permit-deadline')).toHaveAttribute('datetime', deadline!);
  await expect(page.getByTestId('reauth-dialog')).toHaveCount(0);
  expect(log).toEqual([REAUTH, ISSUE]);
  expect(await db.adminRecoveryPermit.count({ where: { targetUserId: target.user.id } })).toBe(1);
  expect(await db.auditLog.count({ where: { action: 'recovery.issued', target: target.user.id } })).toBe(1);
});
