import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import {
  AccountDTOSchema, AccountModeDTOSchema, ActionGrantDTOSchema, PasswordChangeDTOSchema, TotpResetDTOSchema,
  type AccountRole, type ActionPurpose,
} from '../src/lib/contracts/account';
import { encrypt, hashSecret, verifySecret } from '../src/lib/server/admin/crypto';

const API = '/api/admin/account';
const PASSWORD = 'e2e-personal-security-old-46!';
const NEW_PASSWORD = 'e2e-personal-security-new-59!';
const TOTP_STEP_MS = 30_000;
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function fixture(passwordlessEnabled = false, role: AccountRole = 'ADMIN') {
  const secret = authenticator.generateSecret();
  const user = await db.user.create({
    data: {
      email: 'security-' + randomUUID() + '@example.test',
      name: 'Test administrator',
      role,
      passwordHash: await hashSecret(PASSWORD),
      passwordlessEnabled,
      totpEnabled: true,
      totpSecret: encrypt(secret),
    },
  });
  return { user, secret };
}

type Actor = Awaited<ReturnType<typeof fixture>>;

function codeAt(secret: string, step: number) {
  return authenticator.clone({ epoch: step * TOTP_STEP_MS + 1_000 }).generate(secret);
}

async function freshCode(actor: Actor) {
  const { totpLastStep } = await db.user.findUniqueOrThrow({ where: { id: actor.user.id }, select: { totpLastStep: true } });
  const nowStep = Math.floor(Date.now() / TOTP_STEP_MS);
  if (totpLastStep === null || nowStep > totpLastStep) return codeAt(actor.secret, nowStep);
  const next = totpLastStep + 1;
  // Wait only as long as needed for the next unused step to enter the server's window.
  await new Promise((resolve) => setTimeout(resolve, Math.max(0, (next - 1) * TOTP_STEP_MS + 300 - Date.now())));
  return codeAt(actor.secret, next);
}

async function visibleSignIn(page: Page, actor: Actor, mode: 'password' | 'totp') {
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await page.getByTestId('login-mode-' + mode).click();
  await page.getByTestId('login-email').fill(actor.user.email);
  const password = page.getByTestId('login-password');
  if (mode === 'password') await password.fill(PASSWORD);
  else {
    await expect(password).toHaveCount(0);
    await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);
  }
  const callback = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/auth/callback/credentials'
    && request.method() === 'POST');
  const code = await freshCode(actor);
  await page.getByTestId('login-totp').fill(code);
  await page.getByTestId('login-submit').click();
  const body = new URLSearchParams((await callback).postData() ?? '');
  expect(body.get('mode')).toBe(mode);
  if (mode === 'totp') expect(body.has('password')).toBe(false);
  await expect(page).toHaveURL(/\/admin\/stats$/);
  return code;
}

async function openAccount(page: Page, actor: Actor, touch = false, recordEntry = false) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  const loginCode = await visibleSignIn(page, actor, actor.user.passwordlessEnabled ? 'totp' : 'password');
  if (touch) await page.getByRole('button', { name: '打开导航菜单' }).tap();
  const accountLink = page.getByTestId('admin-account-link');
  await expect(accountLink).toHaveRole('link');
  if (touch) expect((await accountLink.boundingBox())?.height).toBeGreaterThanOrEqual(44);
  if (recordEntry) {
    await accountLink.scrollIntoViewIfNeeded();
    await frame(page, '00-entry');
  }
  const { response, payload } = await submitAndRead(page, '', 'GET', () => touch ? accountLink.tap() : accountLink.click());
  await expect(page).toHaveURL(/\/admin\/account$/);
  expect(response.status()).toBe(200);
  const data = AccountDTOSchema.parse(payload);
  expect(data.id).toBe(actor.user.id);
  if (data.passwordlessEnabled) await expect(page.getByTestId('login-mode-toggle')).toBeChecked();
  else await expect(page.getByTestId('login-mode-toggle')).not.toBeChecked();
  return loginCode;
}

function observeWrites(page: Page) {
  const writes: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith(API + '/') && url.pathname !== API + '/session/activity') {
      writes.push(request.method() + ' ' + url.pathname);
    }
  });
  return writes;
}

async function frame(page: Page, label: string) {
  const output = process.env.M3T12_FRAMES_DIR;
  const viewport = page.viewportSize();
  if (!output || !viewport) return;
  const dir = path.join(output, String(viewport.width));
  mkdirSync(dir, { recursive: true });
  const dialogVisible = await page.getByTestId('reauth-dialog').isVisible();
  await page.screenshot({
    path: path.join(dir, label + '.png'),
    animations: 'disabled',
    mask: dialogVisible ? [] : [page.getByTestId('account-name'), page.getByTestId('account-email'), page.locator('.adm-account-name')],
    maskColor: '#e5e5e5',
  });
}

async function inspectPanel(page: Page, locator: Locator) {
  const result = await locator.evaluate((el) => {
    const style = getComputedStyle(el);
    return {
      border: style.borderTopWidth,
      color: style.borderTopColor,
      radius: style.borderTopLeftRadius,
      shadow: style.boxShadow,
      accent: style.getPropertyValue('--pj-accent').trim(),
      height: el.getBoundingClientRect().height,
    };
  });
  expect(result).toMatchObject({ border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none', accent: '#b45700' });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBe(0);
  return result;
}

async function measure(page: Page, type: 'form' | 'card', main: string, rail?: string) {
  const result = await page.evaluate(({ source, type, main, rail }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, rail, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, type, main, rail });
  expect(result.verdict.pass, JSON.stringify(result)).toBe(true);
  return result;
}

async function enterVerification(page: Page, control: 'login-mode-toggle' | 'change-password' | 'change-authenticator', touch = false) {
  const trigger = page.getByTestId(control);
  await (touch ? trigger.tap() : trigger.click());
  const dialog = page.getByRole('dialog', { name: 'Verify your identity' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading')).toBeFocused();
  await expect(dialog.getByLabel('Current password')).toHaveAttribute('autocomplete', 'current-password');
  await expect(dialog.getByLabel('6-digit authenticator code')).toHaveAttribute('pattern', '[0-9]{6}');
  return dialog;
}

function accountResponse(page: Page, suffix: string, method: 'GET' | 'POST' | 'PATCH' = 'POST') {
  return page.waitForResponse((response) => new URL(response.url()).pathname === API + suffix && response.request().method() === method);
}

// Capture the original response while it still belongs to the active document.
async function submitAndRead(page: Page, suffix: string, method: 'GET' | 'POST' | 'PATCH', click: () => Promise<void>) {
  const capture = await page.evaluateHandle(({ endpoint, method }) => {
    const original = window.fetch;
    let restore = () => {};
    const payload = new Promise<unknown>((resolve, reject) => {
      const observe: typeof fetch = (input, options) => {
        const pending = original.call(window, input, options);
        const request = input instanceof Request ? input : undefined;
        const url = new URL(request?.url ?? String(input), location.href);
        if (url.origin === location.origin && url.pathname === endpoint && (options?.method ?? request?.method ?? 'GET') === method) {
          restore();
          pending.then((response) => response.clone().json()).then(resolve, reject);
        }
        return pending;
      };
      restore = () => { if (window.fetch === observe) window.fetch = original; };
      window.fetch = observe;
    });
    return { payload, restore };
  }, { endpoint: API + suffix, method });
  try {
    const [response, payload] = await Promise.all([
      accountResponse(page, suffix, method), capture.evaluate((value) => value.payload), click(),
    ]);
    return { response, payload };
  } finally {
    await capture.evaluate((value) => value.restore()).catch(() => {});
    await capture.dispose();
  }
}

async function reauth(page: Page, code: string, purpose: ActionPurpose, password = PASSWORD) {
  const dialog = page.getByTestId('reauth-dialog');
  await dialog.getByLabel('Current password').fill(password);
  await dialog.getByLabel('6-digit authenticator code').fill(code);
  const { response, payload } = await submitAndRead(page, '/reauth', 'POST', () => dialog.getByTestId('reauth-submit').click());
  const body = response.request().postDataJSON();
  expect(Object.keys(body).sort()).toEqual(['password', 'purpose', 'totp']);
  expect(body.purpose).toBe(purpose);
  expect(body.password === password && body.totp === code).toBe(true);
  return { response, payload };
}

async function validGrant(page: Page, code: string, purpose: ActionPurpose) {
  const { response, payload } = await reauth(page, code, purpose);
  expect(response.status()).toBe(200);
  const grant = ActionGrantDTOSchema.parse(payload);
  expect(grant.purpose).toBe(purpose);
  const remainingMs = Date.parse(grant.expiresAt) - Date.now();
  expect(remainingMs).toBeGreaterThan(285_000);
  expect(remainingMs).toBeLessThanOrEqual(301_000);
  await expect(page.getByTestId('reauth-confirm')).toBeVisible();
  await expect(page.getByTestId('reauth-password')).toHaveCount(0);
  await expect(page.getByTestId('reauth-totp')).toHaveCount(0);
  return grant.token;
}

async function currentSession(page: Page) {
  const cookie = (await page.context().cookies()).find(({ name }) => /^(?:__Secure-)?authjs\.session-token$/.test(name));
  if (!cookie) throw new Error('Auth.js did not issue a session cookie');
  return cookie.name + '=' + cookie.value;
}

async function assertNotStored(page: Page, ...values: string[]) {
  const present = await page.evaluate((secrets) => {
    const surfaces = [JSON.stringify(localStorage), JSON.stringify(sessionStorage), document.cookie,
      ...Array.from(document.querySelectorAll('input'), (input) => input.value)];
    return secrets.some((secret) => surfaces.some((surface) => surface.includes(secret)));
  }, values);
  expect(present).toBe(false);
}

for (const flow of [
  { name: 'mode', role: 'ADMIN', width: 1920, height: 1080, control: 'login-mode-toggle', purpose: 'LOGIN_MODE' },
  { name: 'password', role: 'SALES', width: 1440, height: 900, control: 'change-password', purpose: 'PASSWORD' },
  { name: 'authenticator', role: 'EDITOR', width: 390, height: 844, control: 'change-authenticator', purpose: 'TOTP_RESET' },
] as const) {
  test.describe('M3-T12 ' + flow.name, () => {
    const touch = flow.width === 390;
    test.use({ viewport: { width: flow.width, height: flow.height }, hasTouch: touch });

    test('visible entry, purpose-bound change and persisted result at ' + flow.width, async ({ page }, testInfo) => {
      test.setTimeout(95_000);
      const actor = await fixture(false, flow.role);
      await openAccount(page, actor, touch, true);
      const oldCookie = await currentSession(page);
      const writes = observeWrites(page);
      const pageDensity = await measure(page, 'form', '[data-testid="account-page"]', '.adm-side');
      const panelStyle = await inspectPanel(page, page.getByRole('region', { name: 'Account security' }));
      const requiredControls = page.getByTestId('account-page').locator('input, button, a');
      if (touch) {
        for (const control of await requiredControls.all()) {
          const rect = await control.boundingBox();
          expect(rect).not.toBeNull();
          expect(rect!.width).toBeGreaterThanOrEqual(44);
          expect(rect!.height).toBeGreaterThanOrEqual(44);
        }
      }
      await frame(page, '01-account');

      const dialog = await enterVerification(page, flow.control, touch);
      const dialogStyle = await inspectPanel(page, dialog);
      const cardDensity = await measure(page, 'card', '[data-testid="reauth-dialog"]');
      await page.keyboard.press('Tab');
      const password = dialog.getByLabel('Current password');
      await expect(password).toBeFocused();
      const outline = await password.evaluate((el) => ({
        color: getComputedStyle(el).outlineColor, width: getComputedStyle(el).outlineWidth,
      }));
      expect(outline).toEqual({ color: 'rgb(180, 87, 0)', width: '2px' });
      if (touch) {
        for (const control of await dialog.locator('input, button, a').all()) {
          const rect = await control.boundingBox();
          expect(rect).not.toBeNull();
          expect(rect!.width).toBeGreaterThanOrEqual(44);
          expect(rect!.height).toBeGreaterThanOrEqual(44);
        }
      }
      await testInfo.attach('density-and-style', {
        contentType: 'application/json',
        body: JSON.stringify({ pageDensity, cardDensity, panelStyle, dialogStyle, outline }, null, 2),
      });
      await frame(page, '02-verify');
      const token = await validGrant(page, await freshCode(actor), flow.purpose);
      expect(writes).toEqual(['POST ' + API + '/reauth']);
      await assertNotStored(page, PASSWORD, token);
      await frame(page, '03-confirm');

      const confirm = page.getByTestId('reauth-confirm');
      if (flow.name === 'password') await page.getByLabel('New password').fill(NEW_PASSWORD);
      const suffix = flow.name === 'mode' ? '/login-mode' : flow.name === 'password' ? '/password' : '/2fa/reset';
      const method = flow.name === 'mode' ? 'PATCH' : 'POST';
      const { response, payload } = await submitAndRead(page, suffix, method, () => touch ? confirm.tap() : confirm.click());
      const result = { status: response.status(), body: response.request().postDataJSON(), payload };
      expect(result.status).toBe(200);
      expect(result.body.actionGrant === token).toBe(true);
      const account = await db.user.findUniqueOrThrow({ where: { id: actor.user.id } });
      expect(account.sessionVersion).toBe(actor.user.sessionVersion + 1);
      if (flow.name === 'mode') {
        expect(Object.keys(result.body).sort()).toEqual(['actionGrant', 'passwordlessEnabled']);
        expect(result.body.passwordlessEnabled).toBe(true);
        expect(AccountModeDTOSchema.parse(result.payload).passwordlessEnabled).toBe(true);
        expect(account.passwordlessEnabled).toBe(true);
      } else if (flow.name === 'password') {
        expect(Object.keys(result.body).sort()).toEqual(['actionGrant', 'newPassword']);
        expect(result.body.newPassword === NEW_PASSWORD).toBe(true);
        expect(PasswordChangeDTOSchema.parse(result.payload)).toEqual({ ok: true, reauthRequired: true });
        expect(await verifySecret(account.passwordHash, NEW_PASSWORD)).toBe(true);
      } else {
        expect(Object.keys(result.body)).toEqual(['actionGrant']);
        const reset = TotpResetDTOSchema.parse(result.payload);
        expect(reset.reenrollRequired).toBe(true);
        expect(new URL(reset.enrollLink).pathname).toBe('/admin-recovery');
        expect(account.totpSecret === actor.user.totpSecret).toBe(true);
      }
      expect((await page.request.get(API, { headers: { cookie: oldCookie } })).status()).toBe(401);
      expect(writes).toEqual(['POST ' + API + '/reauth', method + ' ' + API + suffix]);

      if (flow.name === 'authenticator') {
        const setup = page.getByRole('link', { name: 'Continue setup', exact: true });
        await expect(setup).toBeFocused();
        await frame(page, '04-continue');
        await setup.tap();
        await expect(page).toHaveURL(/\/admin-recovery$/);
        await expect(page.getByRole('link', { name: 'Return to sign in' })).toBeVisible();
        await expect(page.getByRole('button', { name: 'Continue setup', exact: true })).toBeVisible();
        await frame(page, '05-recovery');
      } else {
        await expect(page).toHaveURL(/\/admin-login$/);
        await frame(page, '04-sign-in');
        if (flow.name === 'mode') {
          await visibleSignIn(page, actor, 'totp');
          await page.getByTestId('admin-account-link').click();
          await expect(page.getByTestId('login-mode-toggle')).toBeChecked();
          await frame(page, '05-mode-enabled');
        }
      }
    });
  });
}

async function waitForRateLimitCheck(page: Page, code: string) {
  await page.route('**' + API + '/reauth', (route) => route.fulfill({
    status: 429,
    headers: { 'Retry-After': '10' },
    json: { error: 'rate_limited', requestId: randomUUID() },
  }), { times: 1 });
  const { response, payload } = await reauth(page, code, 'LOGIN_MODE');
  expect(response.status()).toBe(429);
  expect(response.headers()['retry-after']).toBe('10');
  expect(payload).not.toHaveProperty('token');

  const dialog = page.getByTestId('reauth-dialog');
  await expect(dialog.getByRole('alert')).toContainText('Wait before trying again.');
  await expect(dialog.getByTestId('reauth-password')).toHaveCount(0);
  await expect(dialog.getByTestId('reauth-totp')).toHaveCount(0);
  const check = dialog.getByTestId('account-check-result');
  await page.clock.fastForward(5_000);
  await expect(check).toBeDisabled();
  await page.clock.fastForward(5_000);
  await expect(check).toBeEnabled();
  await expect(dialog.getByTestId('reauth-submit')).toHaveCount(0);
}

test('M3-T12 rejected credentials, used time step and real 409 preserve the current mode', async ({ page }) => {
  test.setTimeout(115_000);
  const actor = await fixture();
  const usedCode = await openAccount(page, actor);
  const writes = observeWrites(page);
  const dialog = await enterVerification(page, 'login-mode-toggle');
  const rejected = await reauth(page, usedCode, 'LOGIN_MODE', 'incorrect-passphrase');
  expect(rejected.response.status()).toBe(401);
  expect(rejected.payload).not.toHaveProperty('token');
  await expect(dialog.getByRole('alert')).toContainText('The details were not accepted.');
  await expect(dialog.getByLabel('Current password')).toHaveValue('');
  await expect(dialog.getByLabel('6-digit authenticator code')).toHaveValue('');
  const repeated = await reauth(page, usedCode, 'LOGIN_MODE');
  expect(repeated.response.status()).toBe(401);
  expect(repeated.payload).not.toHaveProperty('token');
  await expect(dialog.getByRole('alert')).toContainText('Wait for the next authenticator code.');
  expect(writes).toEqual(['POST ' + API + '/reauth', 'POST ' + API + '/reauth']);

  const requests: string[] = [];
  page.on('request', (request) => {
    const pathname = new URL(request.url()).pathname;
    if ([API, API + '/reauth', API + '/login-mode'].includes(pathname)) {
      requests.push(request.method() + ' ' + pathname);
    }
  });
  await page.clock.install();

  await test.step('R2 waits before GET 200 and requires a manual verification', async () => {
    await waitForRateLimitCheck(page, usedCode);
    expect(requests).toEqual(['POST ' + API + '/reauth']);
    await dialog.getByRole('button', { name: 'Close', exact: true }).click();
    await page.getByTestId('login-mode-toggle').click();
    await expect(dialog.getByTestId('reauth-submit')).toHaveCount(0);

    const { response, payload } = await submitAndRead(page, '', 'GET', () => dialog.getByTestId('account-check-result').click());
    expect(response.status()).toBe(200);
    expect(AccountDTOSchema.parse(payload).currentDevice.current).toBe(true);
    await expect(dialog.getByTestId('reauth-password')).toHaveValue('');
    await expect(dialog.getByTestId('reauth-totp')).toHaveValue('');
    await expect(dialog.getByTestId('reauth-submit')).toBeEnabled();
    expect(requests).toEqual(['POST ' + API + '/reauth', 'GET ' + API]);

    await validGrant(page, await freshCode(actor), 'LOGIN_MODE');
    expect(requests).toEqual(['POST ' + API + '/reauth', 'GET ' + API, 'POST ' + API + '/reauth']);
  });
  // Isolate the existing conflict branch after grant issuance while the device remains valid.
  await db.user.update({ where: { id: actor.user.id }, data: { totpSecret: null } });
  const { response, payload } = await submitAndRead(page, '/login-mode', 'PATCH', () => page.getByTestId('reauth-confirm').click());
  expect(response.status()).toBe(409);
  expect(payload).toMatchObject({ error: 'version_conflict' });
  await expect(dialog.getByRole('alert')).toHaveText('The sign-in method could not be changed. Your last confirmed setting is still shown.');
  await dialog.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(page.getByTestId('login-mode-toggle')).not.toBeChecked();
  expect(AccountDTOSchema.parse(await (await page.request.get(API)).json()).passwordlessEnabled).toBe(false);

  await test.step('R2 sends an invalid device to sign-in after GET 401', async () => {
    await enterVerification(page, 'login-mode-toggle');
    requests.length = 0;
    await waitForRateLimitCheck(page, usedCode);
    expect(requests).toEqual(['POST ' + API + '/reauth']);
    await db.user.update({ where: { id: actor.user.id }, data: { sessionVersion: { increment: 1 } } });
    const [read] = await Promise.all([
      accountResponse(page, '', 'GET'),
      dialog.getByTestId('account-check-result').click(),
    ]);
    expect(read.status()).toBe(401);
    await expect(page).toHaveURL(/\/admin-login$/);
    await expect(page.getByTestId('login-submit')).toBeVisible();
    expect(requests).toEqual(['POST ' + API + '/reauth', 'GET ' + API]);
  });
});

test('M3-T12 expired and wrong-purpose grants require a new verification', async ({ page }) => {
  test.setTimeout(100_000);
  const actor = await fixture();
  await openAccount(page, actor);
  const dialog = await enterVerification(page, 'login-mode-toggle');
  for (const invalid of ['expired', 'wrong-purpose', 'client-expired'] as const) {
    if (invalid === 'client-expired') await page.clock.install();
    const token = await validGrant(page, await freshCode(actor), 'LOGIN_MODE');
    if (invalid === 'client-expired') {
      const writes = observeWrites(page);
      await page.clock.fastForward(301_000);
      await expect(dialog.getByRole('alert')).toHaveText('Verify your identity again.');
      await expect(page.getByTestId('reauth-confirm')).toHaveCount(0);
      expect(writes).toEqual([]);
      break;
    }
    await db.adminActionGrant.update({
      where: { tokenHash: createHash('sha256').update(token).digest('hex') },
      data: invalid === 'expired' ? { expiresAt: new Date(0) } : { purpose: 'PASSWORD' },
    });
    const { response, payload } = await submitAndRead(page, '/login-mode', 'PATCH', () => page.getByTestId('reauth-confirm').click());
    expect(response.status()).toBe(401);
    expect(payload).toMatchObject({ error: 'action_grant_invalid' });
    await expect(dialog.getByRole('alert')).toHaveText('Verify your identity again.');
    await expect(dialog.getByLabel('Current password')).toHaveValue('');
    expect(AccountDTOSchema.parse(await (await page.request.get(API)).json()).passwordlessEnabled).toBe(false);
  }
});

test('M3-T12 passwordless sign-in has no sensitive fallback and closing clears credentials', async ({ page }) => {
  test.setTimeout(80_000);
  const actor = await fixture(true);
  await openAccount(page, actor);
  const writes = observeWrites(page);
  const dialog = await enterVerification(page, 'change-password');
  await dialog.getByLabel('6-digit authenticator code').fill(await freshCode(actor));
  await dialog.getByTestId('reauth-submit').click();
  await expect(dialog.getByLabel('Current password')).toBeFocused();
  expect(writes).toEqual([]);
  for (const body of [{ purpose: 'PASSWORD' }, { purpose: 'PASSWORD', totp: await freshCode(actor) }]) {
    const response = await page.request.post(API + '/reauth', {
      data: body, headers: { origin: new URL(page.url()).origin },
    });
    expect(response.status()).toBe(401);
    expect(await response.json()).not.toHaveProperty('token');
  }
  await dialog.getByLabel('Current password').fill(PASSWORD);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId('change-password')).toBeFocused();

  await enterVerification(page, 'change-password');
  await expect(dialog.getByLabel('Current password')).toHaveValue('');
  await expect(dialog.getByLabel('6-digit authenticator code')).toHaveValue('');
  const token = await validGrant(page, await freshCode(actor), 'PASSWORD');
  await page.getByLabel('New password').fill(NEW_PASSWORD);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })));
  await expect(dialog).toHaveCount(0);
  await assertNotStored(page, PASSWORD, NEW_PASSWORD, token);
  expect(writes).toEqual(['POST ' + API + '/reauth']);

  await enterVerification(page, 'change-password');
  await dialog.getByRole('link', { name: 'Forgot your current password? Open account recovery' }).click();
  await expect(page).toHaveURL(/\/admin-recovery$/);
  expect(AccountDTOSchema.parse(await (await page.request.get(API)).json()).passwordlessEnabled).toBe(true);
});

test('M3-T12 missing write response never replays and offers a safe settings read', async ({ browser, baseURL }) => {
  test.setTimeout(145_000);
  for (const dismissal of ['Escape', 'Close'] as const) {
    await test.step('R1 sign in again after ' + dismissal, async () => {
      const context = await browser.newContext({ baseURL, locale: 'en-US' });
      try {
        const page = await context.newPage();
        const actor = await fixture();
        await openAccount(page, actor);
        const writes = observeWrites(page);
        await enterVerification(page, 'login-mode-toggle');
        await validGrant(page, await freshCode(actor), 'LOGIN_MODE');
        const oldCookie = await currentSession(page);
        let receivedStatus: number | undefined;
        await page.route('**' + API + '/login-mode', async (route) => {
          const response = await route.fetch({ maxRetries: 0 });
          receivedStatus = response.status();
          await route.abort('connectionreset');
        });
        await page.getByTestId('reauth-confirm').click();
        const dialog = page.getByTestId('reauth-dialog');
        await expect(dialog.getByRole('alert')).toHaveText('The change could not be confirmed. Check your current settings before trying again.');
        expect(receivedStatus).toBe(200);
        await page.waitForTimeout(15_000);
        expect(writes).toEqual(['POST ' + API + '/reauth', 'PATCH ' + API + '/login-mode']);
        const [read] = await Promise.all([
          accountResponse(page, '', 'GET'),
          page.getByTestId('account-check-result').click(),
        ]);
        expect(read.status()).toBe(401);
        await expect(dialog.getByRole('link', { name: 'Sign in again' })).toBeVisible();
        if (dismissal === 'Escape') await page.keyboard.press('Escape');
        else await dialog.getByRole('button', { name: 'Close', exact: true }).click();
        await expect(page).toHaveURL(/\/admin-login$/);
        await expect(page.getByTestId('login-submit')).toBeVisible();
        expect((await page.request.get(API, { headers: { cookie: oldCookie } })).status()).toBe(401);
        expect((await db.user.findUniqueOrThrow({ where: { id: actor.user.id } })).passwordlessEnabled).toBe(true);
        await visibleSignIn(page, actor, 'totp');
        expect(writes).toEqual(['POST ' + API + '/reauth', 'PATCH ' + API + '/login-mode']);
      } finally {
        await context.close();
      }
    });
  }
});
