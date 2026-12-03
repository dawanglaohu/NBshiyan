import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test as base, type Locator, type Page } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import {
  ActionGrantDTOSchema, DevicePageDTOSchema, SignedOutDTOSchema, type AccountRole,
} from '../src/lib/contracts/account';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';

const API = '/api/admin/account';
const DEVICES = API + '/devices';
const REAUTH = API + '/reauth';
const LOGOUT_ALL = API + '/logout-all';
const PASSWORD = 'e2e-only-signout-all-47!';
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

type ReadBody = (endpoint: string) => Promise<unknown>;

const test = base.extend<{ readBody: ReadBody }>({
  readBody: async ({ page }, provide) => {
    const bodies = new Map<string, unknown>();
    await page.exposeFunction('recordM3T13Body', (endpoint: string, body: unknown) => { bodies.set(endpoint, body); });
    // Chromium can release its network buffers as soon as the document navigates.
    await page.addInitScript((endpoints) => {
      const fetchFromBrowser = window.fetch.bind(window);
      window.fetch = async (...args) => {
        const response = await fetchFromBrowser(...args);
        const url = new URL(response.url, location.href);
        if (url.origin === location.origin && endpoints.includes(url.pathname)) {
          const record = (window as Window & { recordM3T13Body: (endpoint: string, body: unknown) => Promise<void> }).recordM3T13Body;
          await response.clone().json().then((body: unknown) => record(url.pathname, body)).catch(() => {});
        }
        return response;
      };
    }, [DEVICES, REAUTH, LOGOUT_ALL]);
    await provide(async (endpoint) => {
      await expect.poll(() => bodies.has(endpoint)).toBe(true);
      const body = bodies.get(endpoint);
      bodies.delete(endpoint);
      return body;
    });
  },
});

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function createActor(role: AccountRole) {
  const secret = authenticator.generateSecret();
  const user = await db.user.create({ data: {
    email: `signout-all-${randomUUID()}@example.test`, name: 'Sign-out test account', role,
    passwordHash: await hashSecret(PASSWORD), totpEnabled: true, totpSecret: encrypt(secret),
  }, select: { id: true, email: true } });
  return { ...user, secret };
}

type Actor = Awaited<ReturnType<typeof createActor>>;

async function freshCode(actor: Actor) {
  const { totpLastStep } = await db.user.findUniqueOrThrow({ where: { id: actor.id }, select: { totpLastStep: true } });
  const stepMs = 30_000;
  const step = Math.max(Math.floor(Date.now() / stepMs), (totpLastStep ?? 0) + 1);
  const wait = (step - 1) * stepMs + 300 - Date.now();
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  return authenticator.clone({ epoch: step * stepMs + 1_000 }).generate(actor.secret);
}

async function signIn(page: Page, actor: Actor, touch = false) {
  const activate = (locator: Locator) => touch ? locator.tap() : locator.click();
  if (new URL(page.url()).pathname !== '/admin-login') {
    await page.goto('/en');
    const reject = page.getByRole('button', { name: 'Reject all', exact: true });
    await activate(reject);
    await expect(reject).toBeHidden();
    await activate(page.getByTestId('footer-admin-login'));
    await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  }
  await activate(page.getByTestId('login-mode-password'));
  await page.getByTestId('login-email').fill(actor.email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(await freshCode(actor));
  await activate(page.getByTestId('login-submit'));
  await expect(page).toHaveURL(/\/admin\/stats$/);
  const session = (await page.context().cookies()).find(({ name }) => /^(?:__Secure-)?authjs\.session-token$/.test(name));
  if (!session) throw new Error('Sign-in did not issue an Auth.js session cookie');
  expect((await page.request.get(API)).status()).toBe(200);
  return { name: session.name, cookie: `${session.name}=${session.value}` };
}

function accountResponse(page: Page, endpoint: string, method: 'GET' | 'POST') {
  return page.waitForResponse((response) => new URL(response.url()).pathname === endpoint && response.request().method() === method);
}

async function openDevices<T>(page: Page, readBody: ReadBody, touch = false, beforeOpening?: () => Promise<T>) {
  if (touch) await page.getByRole('button', { name: '打开导航菜单' }).tap();
  await page.getByTestId('admin-account-link').click();
  await expect(page.getByRole('heading', { name: 'Personal information', exact: true })).toBeVisible();
  const accountEvidence = await beforeOpening?.();
  const devices = accountResponse(page, DEVICES, 'GET');
  await page.getByTestId('account-devices-link').click();
  await expect(page).toHaveURL(/\/admin\/account\/devices$/);
  const response = await devices;
  expect(response.status()).toBe(200);
  const list = DevicePageDTOSchema.parse(await readBody(DEVICES));
  await expect(page.getByTestId('device-list')).toBeVisible();
  expect(list.items.filter(({ current }) => current)).toHaveLength(1);
  return accountEvidence;
}

function observeWrites(page: Page) {
  const writes: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url()).pathname;
    if (request.method() === 'POST' && [REAUTH, LOGOUT_ALL, '/api/auth/signout'].includes(url)) writes.push(url);
  });
  return writes;
}

async function openVerification(page: Page, touch = false) {
  const activate = (locator: Locator) => touch ? locator.tap() : locator.click();
  await activate(page.getByTestId('devices-signout-all'));
  await activate(page.getByTestId('devices-signout-all-verify'));
  await expect(page.getByTestId('reauth-dialog')).toBeVisible();
}

async function verify(page: Page, actor: Actor, readBody: ReadBody) {
  const totp = await freshCode(actor);
  await page.getByLabel('Current password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('6-digit authenticator code', { exact: true }).fill(totp);
  const response = accountResponse(page, REAUTH, 'POST');
  await page.getByTestId('reauth-submit').click();
  const result = await response;
  expect(result.status()).toBe(200);
  const { purpose, password, totp: sentCode, ...extra } = result.request().postDataJSON();
  expect(purpose).toBe('LOGOUT_ALL');
  expect(password === PASSWORD && sentCode === totp).toBe(true);
  expect(Object.keys(extra)).toEqual([]);
  const grant = ActionGrantDTOSchema.parse(await readBody(REAUTH));
  expect(grant.purpose).toBe('LOGOUT_ALL');
  await expect(page.getByTestId('reauth-confirm')).toBeEnabled();
  return grant.token;
}

async function expectLogin(page: Page) {
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await expect(page.getByTestId('login-submit')).toBeVisible();
  await expect(page.getByTestId('device-list')).toHaveCount(0);
}

async function accountStatus(page: Page, cookie: string) {
  return (await page.request.get(API, { headers: { cookie } })).status();
}

async function measure(page: Page, type: 'form' | 'work' | 'card', main: string, rail?: string) {
  const report = await page.evaluate(({ source, type, main, rail }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, rail, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, type, main, rail });
  expect(report.verdict.pass, JSON.stringify(report)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
  if (type !== 'card') {
    expect(report.contentFound).toBe(true);
    return report;
  }

  // The shared probe excludes fixed subtrees. Measure the open dialog's own layout as well.
  const dialog = page.locator(main);
  await expect(dialog).toBeVisible();
  const geometry = await dialog.evaluate((element) => {
    const css = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return {
      width: rect.width, leftGutter: rect.left, rightGutter: innerWidth - rect.right,
      columns: css.gridTemplateColumns.split(' ').length, rowGap: css.rowGap,
      padding: [css.paddingTop, css.paddingRight, css.paddingBottom, css.paddingLeft],
      overflowX: element.scrollWidth - element.clientWidth,
    };
  });
  expect(geometry).toMatchObject({ columns: 1, rowGap: '16px', padding: Array(4).fill('16px'), overflowX: 0 });
  expect(geometry.width).toBeLessThanOrEqual(520);
  expect(geometry.leftGutter).toBeGreaterThanOrEqual(16);
  expect(geometry.rightGutter).toBeGreaterThanOrEqual(16);
  return { ...report, geometry };
}

async function inspectStyle(locator: Locator, touch = false) {
  const style = await locator.evaluate((element) => {
    const css = getComputedStyle(element);
    const { width, height } = element.getBoundingClientRect();
    return { border: css.borderBottomWidth, color: css.borderBottomColor, radius: css.borderRadius,
      shadow: css.boxShadow, accent: css.getPropertyValue('--pj-accent').trim(), width, height };
  });
  expect(style).toMatchObject({ border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none', accent: '#b45700' });
  if (touch) {
    expect(style.width).toBeGreaterThanOrEqual(44);
    expect(style.height).toBeGreaterThanOrEqual(44);
  }
  return style;
}

async function frame(page: Page, label: string) {
  if (!process.env.M3T13_FRAMES_DIR) return;
  const dir = path.join(process.env.M3T13_FRAMES_DIR, String(page.viewportSize()?.width));
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, label + '.png'), animations: 'disabled',
    mask: [page.locator('.adm-account-name'), page.getByTestId('reauth-password'), page.getByTestId('reauth-totp')],
    maskColor: '#767676',
  });
}

for (const { role, width, height } of [
  { role: 'ADMIN', width: 1920, height: 1080 },
  { role: 'SALES', width: 1440, height: 900 },
  { role: 'EDITOR', width: 390, height: 844 },
] as const) {
  test.describe(`M3-T13 ${role}`, () => {
    const touch = width === 390;
    test.use({ hasTouch: touch, viewport: { width, height } });

    test(`cancel and sign out both real browsers at ${width}`, async ({ page, browser, baseURL, readBody }, testInfo) => {
      test.setTimeout(150_000);
      const actor = await createActor(role);
      // A separate Chromium process has an independent cookie jar and remains signed in during cancellation.
      const other = await browser.browserType().launch();
      try {
        const otherPage = await other.newPage({ baseURL });
        const first = await signIn(otherPage, actor);
        const current = await signIn(page, actor, touch);
        expect(first.cookie === current.cookie).toBe(false);
        const form = await openDevices(page, readBody, touch, async () => {
          await expect(page.getByRole('region', { name: 'Account security', exact: true })).toBeVisible();
          return measure(page, 'form', '[data-testid="account-page"]', '.adm-side');
        });
        await expect(page.getByTestId('device-list').getByRole('listitem')).toHaveCount(2);
        const writes = observeWrites(page);
        const entry = page.getByTestId('devices-signout-all');
        await expect(entry).toHaveAccessibleName('Sign out all devices');
        const work = await measure(page, 'work', '[data-testid="devices-page"]', '.adm-side');
        const entryStyle = await inspectStyle(entry, touch);
        await frame(page, '00-devices');
        await page.getByRole('link', { name: 'Personal information', exact: true }).last().focus();
        await page.keyboard.press('Tab');
        await expect(entry).toBeFocused();
        await page.keyboard.press('Enter');
        const impact = page.getByTestId('devices-signout-all-impact');
        await expect(impact).toHaveAccessibleDescription('This signs you out on every device, including this one. You’ll need to sign in again.');
        const card = await measure(page, 'card', '[data-testid="devices-signout-all-impact"]');
        const impactStyle = await inspectStyle(impact);
        const cancel = impact.getByRole('button', { name: 'Cancel', exact: true });
        const verifyAction = page.getByTestId('devices-signout-all-verify');
        const cancelStyle = await inspectStyle(cancel, touch);
        const verifyActionStyle = await inspectStyle(verifyAction, touch);
        await frame(page, '01-impact');
        await cancel.click();
        await expect(impact).toHaveCount(0);
        await expect(entry).toBeFocused();
        expect(await accountStatus(page, current.cookie)).toBe(200);
        expect(await accountStatus(otherPage, first.cookie)).toBe(200);
        expect(writes).toEqual([]);

        await openVerification(page, touch);
        const dialog = page.getByTestId('reauth-dialog');
        await page.keyboard.press('Tab');
        await expect(dialog.getByLabel('Current password', { exact: true })).toBeFocused();
        const verificationCard = await measure(page, 'card', '[data-testid="reauth-dialog"]');
        const passwordStyle = await inspectStyle(page.getByTestId('reauth-password'), touch);
        const totpStyle = await inspectStyle(page.getByTestId('reauth-totp'), touch);
        const submitStyle = await inspectStyle(page.getByTestId('reauth-submit'), touch);
        await frame(page, '02-verify');
        const token = await verify(page, actor, readBody);
        const confirmStyle = await inspectStyle(page.getByTestId('reauth-confirm'), touch);
        await frame(page, '03-confirm');
        const finished = accountResponse(page, LOGOUT_ALL, 'POST').then(async (response) => ({
          response, headers: await response.headersArray(),
        }));
        const confirmation = page.getByTestId('reauth-confirm');
        const [{ response, headers }] = await Promise.all([finished, touch ? confirmation.tap() : confirmation.click()]);
        expect(response.ok()).toBe(true);
        const body = response.request().postDataJSON();
        expect(Object.keys(body)).toEqual(['actionGrant']);
        expect(body.actionGrant === token).toBe(true);
        expect(SignedOutDTOSchema.parse(await readBody(LOGOUT_ALL))).toEqual({ signedOut: true });
        const expiredCookie = headers.find(({ name, value }) => name.toLowerCase() === 'set-cookie' && value.startsWith(`${current.name}=;`));
        expect(expiredCookie?.value).toContain('Max-Age=0');
        expect(expiredCookie?.value).toContain('Expires=Thu, 01 Jan 1970');
        await expectLogin(page);
        expect(await accountStatus(page, current.cookie)).toBe(401);
        expect(await accountStatus(otherPage, first.cookie)).toBe(401);
        await otherPage.reload();
        await expectLogin(otherPage);
        expect(writes).toEqual([REAUTH, LOGOUT_ALL]);
        await frame(page, '04-login');
        await testInfo.attach('signout-all-density-and-style', { contentType: 'application/json', body: JSON.stringify({
          role, viewport: { width, height }, work, card, form, verificationCard, styles: { entryStyle, impactStyle, cancelStyle,
            verifyActionStyle, passwordStyle, totpStyle, submitStyle, confirmStyle },
          cancelWrites: 0, writes, oldCookieStatuses: [401, 401], cookieExpired: true,
        }, null, 2) });
      } finally {
        await other.close();
      }
    });
  });
}

test('M3-T13 rejects expiry and the wrong purpose without signing either browser out', async ({ page, browser, baseURL, readBody }) => {
  test.setTimeout(180_000);
  const actor = await createActor('SALES');
  const other = await browser.newContext({ baseURL });
  try {
    const otherPage = await other.newPage();
    const first = await signIn(otherPage, actor);
    const current = await signIn(page, actor);
    await openDevices(page, readBody);
    await openVerification(page);
    const writes = observeWrites(page);
    for (const scenario of ['expiry', 'purpose'] as const) {
      const token = await verify(page, actor, readBody);
      const where = { tokenHash: createHash('sha256').update(token).digest('hex') };
      const grant = await db.adminActionGrant.findUniqueOrThrow({ where });
      expect(grant.expiresAt.getTime() - grant.createdAt.getTime()).toBe(300_000);
      const expiresAt = new Date();
      await db.adminActionGrant.update({ where, data: scenario === 'expiry'
        ? { createdAt: new Date(expiresAt.getTime() - 300_000), expiresAt }
        : { purpose: 'PASSWORD' } });
      const rejected = accountResponse(page, LOGOUT_ALL, 'POST');
      await page.getByTestId('reauth-confirm').click();
      const response = await rejected;
      expect(response.status()).toBe(401);
      expect(await readBody(LOGOUT_ALL)).toMatchObject({ error: 'action_grant_invalid' });
      await expect(page.getByTestId('reauth-dialog').getByRole('alert')).toHaveText('Verify your identity again.');
      await expect(page.getByLabel('Current password', { exact: true })).toHaveValue('');
      expect(await accountStatus(page, current.cookie)).toBe(200);
      expect(await accountStatus(otherPage, first.cookie)).toBe(200);
      expect((await db.adminActionGrant.findUniqueOrThrow({ where })).usedAt).toBeNull();
    }
    expect(writes).toEqual([REAUTH, LOGOUT_ALL, REAUTH, LOGOUT_ALL]);
  } finally {
    await other.close();
  }
});

for (const committed of [true, false]) {
  test(`M3-T13 verifies ${committed ? 'a committed write with a lost reply' : 'a write interrupted before sending'} without replay`, async ({ page, readBody }) => {
    test.setTimeout(120_000);
    const actor = await createActor('EDITOR');
    const current = await signIn(page, actor);
    await openDevices(page, readBody);
    await openVerification(page);
    const writes = observeWrites(page);
    await verify(page, actor, readBody);
    let committedStatus: number | undefined;
    await page.route('**' + LOGOUT_ALL, async (route) => {
      if (committed) {
        const upstream = await route.fetch({ maxRetries: 0 });
        committedStatus = upstream.status();
      }
      await route.abort('connectionreset');
    });
    const checked = accountResponse(page, API, 'GET');
    await page.getByTestId('reauth-confirm').click();
    const result = await checked;
    expect(committedStatus).toBe(committed ? 200 : undefined);
    expect(result.status()).toBe(committed ? 401 : 200);
    if (committed) {
      await expectLogin(page);
      expect(await accountStatus(page, current.cookie)).toBe(401);
      await signIn(page, actor);
    } else {
      await expect(page).toHaveURL(/\/admin\/account\/devices$/);
      await expect(page.getByTestId('device-list')).toBeVisible();
      await expect(page.getByTestId('devices-signout-all-unconfirmed')).toContainText('Sign-out result could not be confirmed.');
      expect(await accountStatus(page, current.cookie)).toBe(200);
    }
    await page.waitForTimeout(15_000);
    expect(writes).toEqual([REAUTH, LOGOUT_ALL]);
  });
}

test('M3-T13 ordinary shell sign-out uses Auth.js and invalidates only the current cookie', async ({ page, browser, baseURL, readBody }) => {
  test.setTimeout(120_000);
  const actor = await createActor('ADMIN');
  const other = await browser.newContext({ baseURL });
  try {
    const otherPage = await other.newPage();
    const first = await signIn(otherPage, actor);
    const current = await signIn(page, actor);
    await openDevices(page, readBody);
    const writes = observeWrites(page);
    const finished = accountResponse(page, '/api/auth/signout', 'POST');
    await page.getByTestId('admin-signout').click();
    expect((await finished).ok()).toBe(true);
    await expectLogin(page);
    expect(writes).toEqual(['/api/auth/signout']);
    expect(await accountStatus(page, current.cookie)).toBe(401);
    expect(await accountStatus(otherPage, first.cookie)).toBe(200);
  } finally {
    await other.close();
  }
});
