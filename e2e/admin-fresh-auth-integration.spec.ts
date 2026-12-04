import { execFileSync } from 'node:child_process';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { expect, test, type Page, type Response as BrowserResponse } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import { AccountDTOSchema, ActionGrantDTOSchema } from '../src/lib/contracts/account';
import { LegacyEnrollDTOSchema, RecoveryEnrollDTOSchema, RecoveryStateDTOSchema } from '../src/lib/contracts/recovery';
import { decrypt, encrypt, hashSecret } from '../src/lib/server/admin/crypto';

const ACCOUNT = '/api/admin/account';
const RECOVERY = '/api/auth-admin/recovery';
const PASSWORD = 'fresh-auth-test-current-password!';
const STEP_MS = 30_000;
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
const viewports = [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }, { width: 390, height: 844 }];

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function actor(passwordlessEnabled: boolean) {
  const secret = authenticator.generateSecret();
  const recoveryCode = randomBytes(5).toString('hex');
  const user = await db.user.create({ data: {
    name: 'Acceptance account',
    email: `m7t6-${randomUUID()}@example.test`,
    role: 'ADMIN',
    passwordHash: await hashSecret(PASSWORD),
    totpEnabled: true,
    totpSecret: encrypt(secret),
    passwordlessEnabled,
    recoveryCodes: [await hashSecret(recoveryCode)],
  } });
  return { user, secret, recoveryCode };
}

type Actor = Awaited<ReturnType<typeof actor>>;

async function freshCode(member: Actor) {
  const { totpLastStep } = await db.user.findUniqueOrThrow({
    where: { id: member.user.id }, select: { totpLastStep: true },
  });
  const current = Math.floor(Date.now() / STEP_MS);
  const step = Math.max(current, (totpLastStep ?? current - 1) + 1);
  // The following step is accepted as soon as it enters the server's one-step window.
  await new Promise((resolve) => setTimeout(resolve, Math.max(0, (step - 1) * STEP_MS + 300 - Date.now())));
  return authenticator.clone({ epoch: step * STEP_MS + 1_000 }).generate(member.secret);
}

function responseFor(page: Page, pathname: string, method: string) {
  return page.waitForResponse((response) => new URL(response.url()).pathname === pathname && response.request().method() === method);
}

// Chromium can discard a no-store response before Playwright reads its body.
// Compare the real browser receipt to the consumer and database using only a digest.
async function observePostReceipt(page: Page, pathname: string, submit: () => Promise<BrowserResponse>) {
  const observer = await page.evaluateHandle((path) => {
    const url = new URL(path, location.origin).href;
    const nativeFetch = window.fetch;
    let restore = () => {};
    const digest = new Promise<number[]>((resolve, reject) => {
      const observe: typeof fetch = (input, init) => {
        const href = new URL(input instanceof Request ? input.url : String(input), location.href).href;
        const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
        if (href !== url || method !== 'POST') return nativeFetch.call(window, input, init);
        restore();
        const result = nativeFetch.call(window, input, init);
        void result.then(async (response) => {
          const json = await response.clone().json();
          const canonical = JSON.stringify(json, Object.keys(json).sort());
          const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonical));
          resolve(Array.from(new Uint8Array(bytes)));
        }).catch(reject);
        return result;
      };
      restore = () => { if (window.fetch === observe) window.fetch = nativeFetch; };
      window.fetch = observe;
    });
    return { digest, restore: () => restore() };
  }, pathname);
  try {
    const response = await submit();
    const digest = Buffer.from(await observer.evaluate((receipt) => receipt.digest));
    return {
      response,
      expectBody(dto: Record<string, unknown>) {
        const canonical = JSON.stringify(dto, Object.keys(dto).sort());
        expect(digest.equals(createHash('sha256').update(canonical).digest())).toBe(true);
      },
    };
  } finally {
    await observer.evaluate((receipt) => receipt.restore());
    await observer.dispose();
  }
}

async function checkExpiredEnrollmentCode(page: Page) {
  const enroll = '/api/auth-admin/enroll';
  const confirmPath = `${enroll}/confirm`;
  const email = `m7t6-enroll-${randomUUID()}@example.test`;
  const setup = execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
    stdio: 'pipe',
    env: { ...process.env, ADMIN_SEED_EMAIL: email, ADMIN_SEED_PASSWORD: PASSWORD,
      ADMIN_SEED_NAME: 'Enrollment acceptance', ADMIN_SEED_ROLE: 'ADMIN', ADMIN_SEED_TOTP_SECRET: '' },
  });
  const token = /#t=([A-Za-z0-9_-]{43})/.exec(String(setup))?.[1];
  if (!token) throw new Error('Enrollment fixture did not receive a binding token');

  await page.goto('/admin-enroll');
  await page.getByLabel('绑定令牌', { exact: true }).fill(token);
  await page.getByLabel('邮箱', { exact: true }).fill(email);
  await page.getByLabel('初始密码', { exact: true }).fill(PASSWORD);
  const started = responseFor(page, enroll, 'POST');
  await page.getByRole('button', { name: '继续', exact: true }).click();
  const enrollment = await started;
  expect(enrollment.status()).toBe(200);
  const { otpauthUri } = LegacyEnrollDTOSchema.parse(await enrollment.json());
  const secret = new URL(otpauthUri).searchParams.get('secret');
  if (!secret) throw new Error('Enrollment did not return authenticator material');
  await expect(page.getByRole('heading', { name: '扫码并确认' })).toBeFocused();

  const readState = () => db.user.findUniqueOrThrow({ where: { email } });
  const pending = await readState();
  const totpAt = (epoch: number) => authenticator.clone({ epoch, step: STEP_MS / 1000, window: 1 });
  const issuedAt = Date.now();
  const issuedStep = Math.floor(issuedAt / STEP_MS);
  const oldCode = totpAt(issuedAt).generate(secret);
  expect(totpAt(issuedAt).checkDelta(oldCode, secret)).toBe(0);

  // A one-step lookback still accepts the original code during the following step.
  await delay(Math.max(0, (issuedStep + 2) * STEP_MS + 500 - Date.now()));
  await expect.poll(() => totpAt(Date.now()).checkDelta(oldCode, secret), { timeout: STEP_MS + 1_000 }).toBeNull();
  const now = Date.now();
  const elapsedSteps = Math.floor(now / STEP_MS) - issuedStep;
  const tokenRemainingMs = (pending.enrollTokenExpiresAt?.getTime() ?? 0) - now;
  const pendingRemainingMs = (pending.totpPendingUntil?.getTime() ?? 0) - now;
  expect(elapsedSteps).toBeGreaterThanOrEqual(2);
  expect(pending.enrollTokenHash === createHash('sha256').update(token).digest('hex')).toBe(true);
  expect(tokenRemainingMs).toBeGreaterThan(0);
  expect(pendingRemainingMs).toBeGreaterThan(0);
  expect(pending.totpSecret !== null && decrypt(pending.totpSecret) === secret).toBe(true);
  expect(pending).toMatchObject({ totpEnabled: false, passwordlessEnabled: false, totpLastStep: null });

  async function submit(code: string) {
    await page.getByLabel('6 位验证码').fill(code);
    const response = responseFor(page, confirmPath, 'POST');
    await page.getByRole('button', { name: '确认绑定', exact: true }).click();
    const result = await response;
    const body = result.request().postDataJSON();
    expect(body.token === token && body.totp === code).toBe(true);
    return result;
  }

  const denied = await submit(oldCode);
  expect(denied.status()).toBe(401);
  const deniedBody = await denied.json();
  expect(deniedBody).toEqual({ error: 'bad_totp' });
  await expect(page.getByRole('main').getByRole('alert')).toHaveText('验证码不正确或已过期');
  const rejected = await readState();
  const factorsPreserved = rejected.passwordHash === pending.passwordHash && rejected.totpSecret === pending.totpSecret
    && JSON.stringify(rejected.recoveryCodes) === JSON.stringify(pending.recoveryCodes);
  const bindingPreserved = rejected.enrollTokenHash === pending.enrollTokenHash
    && rejected.enrollTokenExpiresAt?.getTime() === pending.enrollTokenExpiresAt?.getTime()
    && rejected.totpPendingUntil?.getTime() === pending.totpPendingUntil?.getTime();
  expect(factorsPreserved && bindingPreserved).toBe(true);
  expect(rejected).toMatchObject({
    totpEnabled: false, passwordlessEnabled: false, totpLastStep: null, sessionVersion: pending.sessionVersion,
    totpEnrollFails: pending.totpEnrollFails + 1,
  });

  const validCode = totpAt(Date.now()).generate(secret);
  const accepted = await submit(validCode);
  expect(accepted.status()).toBe(200);
  await expect(page.getByRole('heading', { name: '保存恢复码' })).toBeFocused();
  const confirmed = await readState();
  expect(confirmed).toMatchObject({
    totpEnabled: true, passwordlessEnabled: false, sessionVersion: pending.sessionVersion + 1,
    enrollTokenHash: null, enrollTokenExpiresAt: null, totpPendingUntil: null, totpEnrollFails: 0,
  });
  expect(confirmed.totpLastStep).not.toBeNull();
  expect(confirmed.passwordHash === pending.passwordHash && confirmed.totpSecret === pending.totpSecret).toBe(true);
  expect(confirmed.recoveryCodes).toHaveLength(10);

  return {
    endpoint: `POST ${confirmPath}`, elapsedSteps, tokenRemainingMs, pendingRemainingMs,
    expired: {
      status: denied.status(), error: deniedBody.error, factorsPreserved, bindingPreserved,
      totpEnabled: rejected.totpEnabled, passwordlessEnabled: rejected.passwordlessEnabled,
      credentialVersionIncrement: rejected.sessionVersion - pending.sessionVersion,
      failuresIncrement: rejected.totpEnrollFails - pending.totpEnrollFails,
    },
    fresh: {
      status: accepted.status(), totpEnabled: confirmed.totpEnabled, passwordlessEnabled: confirmed.passwordlessEnabled,
      credentialVersionIncrement: confirmed.sessionVersion - pending.sessionVersion, failures: confirmed.totpEnrollFails,
    },
  };
}

async function signIn(page: Page, member: Actor, mode: 'password' | 'totp') {
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await page.getByTestId(`login-mode-${mode}`).click();
  await page.getByTestId('login-email').fill(member.user.email);
  const password = page.getByTestId('login-password');
  if (mode === 'password') await password.fill(PASSWORD);
  else await expect(password).toHaveCount(0);
  await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);
  const code = await freshCode(member);
  await page.getByTestId('login-totp').fill(code);
  const callback = responseFor(page, '/api/auth/callback/credentials', 'POST');
  await page.getByTestId('login-submit').click();
  const form = new URLSearchParams((await callback).request().postData() ?? '');
  expect(form.get('mode')).toBe(mode);
  if (mode === 'totp') expect(form.has('password')).toBe(false);
  await expect(page).toHaveURL(/\/admin\/stats(?:\?|$)/);
  await expect.poll(async () => (await page.request.get(ACCOUNT)).status()).toBe(200);
  return code;
}

async function openAccount(page: Page, member: Actor, touch: boolean) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  const loginCode = await signIn(page, member, member.user.passwordlessEnabled ? 'totp' : 'password');
  if (touch) await page.getByRole('button', { name: '打开导航菜单' }).tap();
  const entry = page.getByTestId('admin-account-link');
  await expect(entry).toBeVisible();
  await (touch ? entry.tap() : entry.click());
  await expect(page).toHaveURL(/\/admin\/account$/);
  await expect(page.getByTestId('account-email')).toHaveText(member.user.email);
  return loginCode;
}

async function measure(page: Page, type: 'form' | 'card', main: string, rail?: string) {
  const data = await page.evaluate(({ source, type, main, rail }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, rail, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, type, main, rail });
  expect(data.contentFound, main).toBe(true);
  expect(data.verdict.pass, JSON.stringify(data)).toBe(true);
  return data;
}

// The page density probe excludes fixed elements. Measure the open dialog's own grids.
async function measureDialog(page: Page) {
  const dialog = page.getByRole('dialog', { name: 'Verify your identity', exact: true });
  await expect(dialog).toBeVisible();
  const geometry = await dialog.evaluate((panel) => {
    function grid(element: Element) {
      const css = getComputedStyle(element);
      const items = [...element.children].filter(child => child.getClientRects().length > 0)
        .map(child => child.getBoundingClientRect());
      const gaps = items.slice(1).map((item, i) => item.top - items[i].bottom);
      return {
        display: css.display, rows: css.gridTemplateRows.split(' ').length,
        columns: css.gridTemplateColumns.split(' ').length, visibleItems: items.length,
        maxGap: Math.max(0, ...gaps),
      };
    }
    const css = getComputedStyle(panel);
    const box = panel.getBoundingClientRect();
    const form = panel.querySelector('form')!;
    return {
      card: grid(panel), form: grid(form),
      padding: Math.max(...[css.paddingTop, css.paddingRight, css.paddingBottom, css.paddingLeft].map(parseFloat)),
      fitsViewport: box.width > 0 && box.height > 0 && box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight,
      overflowX: panel.scrollWidth - panel.clientWidth,
    };
  });
  for (const grid of [geometry.card, geometry.form]) {
    expect(grid.display).toBe('grid');
    expect(grid.columns).toBe(1);
    expect(grid.visibleItems).toBeGreaterThan(0);
    expect(grid.rows).toBe(grid.visibleItems);
    expect(grid.maxGap).toBeLessThanOrEqual(24);
  }
  expect(geometry.padding).toBeLessThanOrEqual(20);
  expect(geometry.fitsViewport).toBe(true);
  expect(geometry.overflowX).toBe(0);
  return geometry;
}

async function style(page: Page, selector: string) {
  const data = await page.locator(selector).evaluate((element) => {
    const css = getComputedStyle(element);
    return {
      border: css.borderTopWidth, color: css.borderTopColor, radius: css.borderTopLeftRadius,
      shadow: css.boxShadow, accent: css.getPropertyValue('--pj-accent').trim(),
      overflow: document.documentElement.scrollWidth - window.innerWidth,
    };
  });
  expect(data).toEqual({ border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none', accent: '#b45700', overflow: 0 });
  return data;
}

async function frame(page: Page, width: number, name: string) {
  const output = process.env.M7T6_FRAMES_DIR;
  if (!output) return;
  const directory = path.join(output, String(width));
  mkdirSync(directory, { recursive: true });
  const dialogOpen = await page.getByTestId('reauth-dialog').isVisible();
  await page.screenshot({
    path: path.join(directory, `${name}.png`), animations: 'disabled',
    mask: dialogOpen ? [] : [page.getByTestId('account-name'), page.getByTestId('account-email'), page.locator('.adm-account-name')],
    maskColor: '#e5e5e5',
  });
}

for (const viewport of viewports) {
  const touch = viewport.width === 390;
  test.describe(`${viewport.width}×${viewport.height}`, () => {
    test.use({ viewport, hasTouch: touch, isMobile: touch });

    test('M7T6_FRESH_AUTH visible mode change requires a fresh grant and persists once', async ({ page }, info) => {
      const checkEnrollment = viewport === viewports[0];
      test.setTimeout(checkEnrollment ? 155_000 : 105_000);
      if (checkEnrollment) {
        const enrollment = await test.step('E-08 refuses an expired code while the binding is valid', () => checkExpiredEnrollmentCode(page));
        await info.attach('expired-enrollment-observed', { body: JSON.stringify(enrollment), contentType: 'application/json' });
      }
      const member = await actor(false);
      const loginCode = await openAccount(page, member, touch);
      const initialDevice = await db.adminDeviceSession.findFirstOrThrow({ where: { userId: member.user.id } });
      const account = await measure(page, 'form', '[data-testid="account-page"]', '.adm-side');
      const panelStyle = await style(page, 'section[aria-labelledby="account-security-heading"]');
      await frame(page, viewport.width, '00-account');

      const toggle = page.getByTestId('login-mode-toggle');
      await expect(toggle).not.toBeChecked();
      if (touch) expect((await toggle.locator('..').boundingBox())?.height).toBeGreaterThanOrEqual(44);
      await (touch ? toggle.tap() : toggle.click());
      const dialog = page.getByRole('dialog', { name: 'Verify your identity', exact: true });
      await expect(dialog.getByRole('heading')).toBeFocused();
      const card = await measureDialog(page);
      const dialogStyle = await style(page, '[data-testid="reauth-dialog"]');
      await frame(page, viewport.width, '01-challenge');

      async function verify(password: string, code: string) {
        await dialog.getByTestId('reauth-password').fill(password);
        await dialog.getByTestId('reauth-totp').fill(code);
        const response = responseFor(page, `${ACCOUNT}/reauth`, 'POST');
        await dialog.getByTestId('reauth-submit').click();
        const result = await response;
        const body = result.request().postDataJSON();
        expect(Object.keys(body).sort()).toEqual(['password', 'purpose', 'totp']);
        expect(body.purpose).toBe('LOGIN_MODE');
        expect(body.password === password && body.totp === code).toBe(true);
        return result;
      }

      const reused = await verify(PASSWORD, loginCode);
      expect(reused.status()).toBe(401);
      await expect(dialog.getByRole('alert')).toHaveText('Wait for the next authenticator code.');
      const errorCard = await measureDialog(page);
      await frame(page, viewport.width, '02-used-step');

      const fresh = await freshCode(member);
      const wrongPassword = await verify('incorrect-current-password', fresh);
      expect(wrongPassword.status()).toBe(401);
      await expect(dialog.getByTestId('reauth-submit')).toBeEnabled();
      expect(await db.adminActionGrant.count({ where: { userId: member.user.id } })).toBe(0);

      const receipt = await observePostReceipt(page, `${ACCOUNT}/reauth`, () => verify(PASSWORD, fresh));
      const issued = receipt.response;
      expect(issued.status()).toBe(200);
      const rows = await db.adminActionGrant.findMany({ where: { userId: member.user.id } });
      expect(rows.length).toBe(1);
      const [row] = rows;
      expect(row.purpose).toBe('LOGIN_MODE');
      expect(row.deviceSessionId).toBe(initialDevice.id);
      expect(row.sessionVersion).toBe(member.user.sessionVersion);
      expect(row.expiresAt.getTime() - row.createdAt.getTime()).toBe(300_000);
      expect(row.usedAt).toBeNull();
      const unchangedDevice = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: initialDevice.id } });
      expect(unchangedDevice.hardExpiresAt).toEqual(initialDevice.hardExpiresAt);
      expect(unchangedDevice.absoluteExpiresAt).toEqual(initialDevice.absoluteExpiresAt);

      const confirm = dialog.getByTestId('reauth-confirm');
      await expect(confirm).toBeVisible();
      await expect(dialog.getByTestId('reauth-password')).toHaveCount(0);
      await frame(page, viewport.width, '03-confirm');
      const changed = responseFor(page, `${ACCOUNT}/login-mode`, 'PATCH');
      await (touch ? confirm.tap() : confirm.click());
      const changeResponse = await changed;
      expect(changeResponse.status()).toBe(200);
      const changeBody = changeResponse.request().postDataJSON();
      expect(changeBody.passwordlessEnabled).toBe(true);
      const grant = ActionGrantDTOSchema.parse({
        token: changeBody.actionGrant, purpose: row.purpose, expiresAt: row.expiresAt.toISOString(),
      });
      receipt.expectBody(grant);
      const tokenHash = createHash('sha256').update(grant.token).digest('hex');
      expect(row.tokenHash === tokenHash).toBe(true);
      await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
      await expect(page.getByTestId('login-mode-totp')).toBeVisible();
      const previousSession = await page.request.get(ACCOUNT);
      expect(previousSession.status()).toBe(401);
      const persisted = await db.user.findUniqueOrThrow({ where: { id: member.user.id } });
      expect(persisted.passwordlessEnabled).toBe(true);
      expect(persisted.sessionVersion).toBe(member.user.sessionVersion + 1);
      expect(persisted.totpSecret === member.user.totpSecret).toBe(true);
      expect((await db.adminActionGrant.findUniqueOrThrow({ where: { tokenHash } })).usedAt).not.toBeNull();
      await frame(page, viewport.width, '04-sign-in');
      await info.attach('fresh-auth-density', { body: JSON.stringify({ viewport, account, card, errorCard, panelStyle, dialogStyle }), contentType: 'application/json' });
      await info.attach('fresh-auth-observed', { body: JSON.stringify({
        viewport,
        reauth: { usedStep: reused.status(), wrongPassword: wrongPassword.status(), freshFactors: issued.status() },
        grantLifetimeMs: row.expiresAt.getTime() - row.createdAt.getTime(),
        loginMode: changeResponse.status(), previousSession: previousSession.status(),
        credentialVersionIncrement: persisted.sessionVersion - member.user.sessionVersion,
      }), contentType: 'application/json' });
    });
  });
}

test('M7T6_FRESH_AUTH passwordless business access stays separate from limited recovery', async ({ page, browser, baseURL }, info) => {
  test.setTimeout(100_000);
  const member = await actor(true);
  await openAccount(page, member, false);
  const stats = await page.request.get('/api/admin/stats');
  expect(stats.status()).toBe(200);
  const current = async () => db.user.findUniqueOrThrow({ where: { id: member.user.id } });
  const before = await current();
  const headers = { Origin: new URL(page.url()).origin };
  const totp = await freshCode(member);
  const deniedReauth = [];
  for (const data of [{ purpose: 'PASSWORD' }, { purpose: 'PASSWORD', totp }]) {
    const denied = await page.request.post(`${ACCOUNT}/reauth`, { headers, data });
    expect(denied.status()).toBe(401);
    expect(await denied.json()).toMatchObject({ error: 'bad_credentials' });
    deniedReauth.push(denied.status());
  }
  const deniedPassword = [];
  for (const data of [{ newPassword: 'another-test-password!' }, { newPassword: 'another-test-password!', totp }]) {
    const denied = await page.request.post(`${ACCOUNT}/password`, { headers, data });
    expect(denied.status()).toBe(400);
    expect(await denied.json()).toMatchObject({ error: 'invalid' });
    deniedPassword.push(denied.status());
  }
  expect(await db.adminActionGrant.count({ where: { userId: member.user.id } })).toBe(0);
  expect(JSON.stringify(await current()) === JSON.stringify(before)).toBe(true);

  await page.getByTestId('change-password').click();
  await page.getByRole('link', { name: 'Forgot your current password? Open account recovery', exact: true }).click();
  await expect(page).toHaveURL(/\/admin-recovery$/);
  await expect(page.getByRole('heading', { name: 'Recover administrator access', exact: true })).toBeVisible();

  const isolated = await browser.newContext({ baseURL });
  try {
    const recovery = await isolated.newPage();
    await recovery.goto(new URL(page.url()).pathname);
    const recoveryDensity = [];
    for (const viewport of viewports) {
      await recovery.setViewportSize(viewport);
      recoveryDensity.push({ viewport, card: await measure(recovery, 'card', '.recovery-card'), style: await style(recovery, '.recovery-card') });
    }
    await recovery.setViewportSize(viewports[1]);
    await recovery.getByLabel('Account (email)').fill(member.user.email);
    await recovery.getByLabel('Recovery code', { exact: true }).fill(member.recoveryCode);
    const start = responseFor(recovery, `${RECOVERY}/start`, 'POST');
    await recovery.getByTestId('recovery-start').click();
    const started = await start;
    expect(started.status()).toBe(200);
    expect(RecoveryStateDTOSchema.parse(await started.json()).restricted).toBe(true);
    const cookies = await isolated.cookies();
    expect(cookies.some(({ name }) => /authjs\.session-token/.test(name))).toBe(false);
    const restricted = cookies.find(({ name }) => name === 'pj_recovery');
    expect(restricted).toMatchObject({ httpOnly: true, secure: true, sameSite: 'Strict', path: RECOVERY });
    const restrictedAccount = await recovery.request.get(ACCOUNT);
    expect(restrictedAccount.status()).toBe(401);
    expect((await page.request.get(ACCOUNT)).status()).toBe(401);

    const enrollPath = `${RECOVERY}/enroll`;
    const receipt = await observePostReceipt(recovery, enrollPath, async () => {
      const response = responseFor(recovery, enrollPath, 'POST');
      await recovery.getByRole('button', { name: 'Continue setup', exact: true }).click();
      return response;
    });
    const enrolled = receipt.response;
    expect(enrolled.status()).toBe(200);
    const session = () => db.adminRecoverySession.findFirstOrThrow({ where: { userId: member.user.id } });
    const pending = await session();
    const data = RecoveryEnrollDTOSchema.parse({
      otpauthUri: await recovery.getByTestId('recovery-uri').textContent(),
      expiresAt: pending.pendingUntil?.toISOString(),
    });
    receipt.expectBody(data);
    const secret = new URL(data.otpauthUri).searchParams.get('secret');
    if (!secret) throw new Error('Missing authenticator material');
    expect(pending.source).toBe('RECOVERY_CODE');
    expect(pending.pendingPasswordHash).toBeNull();
    expect(pending.passwordResetSource).toBeNull();
    expect((await current()).passwordHash === before.passwordHash).toBe(true);

    const code = authenticator.generate(secret);
    await recovery.getByLabel('New authenticator code', { exact: true }).fill(code);
    const confirm = responseFor(recovery, `${RECOVERY}/confirm`, 'POST');
    await recovery.getByTestId('recovery-confirm').click();
    const confirmed = await confirm;
    expect(confirmed.status()).toBe(200);
    await expect(recovery.getByTestId('recovery-result')).toBeVisible();
    const after = await current();
    expect(after.passwordHash === before.passwordHash).toBe(true);
    expect(after.passwordlessEnabled).toBe(true);
    expect(after.totpEnabled).toBe(true);
    expect(after.totpSecret !== null && decrypt(after.totpSecret) === secret).toBe(true);
    expect((await session()).pendingPasswordHash).toBeNull();
    const audit = await db.auditLog.findMany({
      where: { target: member.user.id, action: { in: ['recovery.started', 'recovery.completed'] } },
      orderBy: { id: 'asc' },
    });
    expect(audit.map(({ action }) => action).sort()).toEqual(['recovery.completed', 'recovery.started']);
    expect(audit.find(({ action }) => action === 'recovery.started')).toMatchObject({
      actorId: null, meta: { source: 'RECOVERY_CODE', kind: 'RECOVERY_CODE' },
    });
    expect(audit.find(({ action }) => action === 'recovery.completed')).toMatchObject({
      actorId: member.user.id, meta: { source: 'RECOVERY_CODE', passwordReset: false },
    });
    expect(await db.adminActionGrant.count({ where: { userId: member.user.id } })).toBe(0);
    expect((await recovery.request.get(ACCOUNT)).status()).toBe(401);

    await recovery.getByTestId('recovery-login').click();
    await signIn(recovery, { ...member, secret }, 'totp');
    const account = AccountDTOSchema.parse(await (await recovery.request.get(ACCOUNT)).json());
    expect(account.id).toBe(member.user.id);
    await info.attach('recovery-density', { body: JSON.stringify(recoveryDensity), contentType: 'application/json' });
    await info.attach('recovery-observed', { body: JSON.stringify({
      stats: stats.status(), deniedReauth, deniedPassword, restrictedAccount: restrictedAccount.status(),
      start: started.status(), enroll: enrolled.status(), confirm: confirmed.status(),
      auditActions: audit.map(({ action }) => action).sort(),
      passwordPreserved: after.passwordHash === before.passwordHash,
    }), contentType: 'application/json' });
  } finally {
    await isolated.close();
  }
});
