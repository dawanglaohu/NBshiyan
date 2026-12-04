import { randomUUID } from 'node:crypto';
import { EventEmitter, once } from 'node:events';
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
import path from 'node:path';
import {
  expect, test, type APIResponse, type BrowserContext, type BrowserType, type Page, type Response, type TestInfo,
} from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { decode } from 'next-auth/jwt';
import { authenticator } from 'otplib';
import { AccountDTOSchema, SessionActivityDTOSchema } from '../src/lib/contracts/account';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';

const ACCOUNT = '/api/admin/account';
const ACTIVITY = ACCOUNT + '/session/activity';
const COOKIE = '__Secure-authjs.session-token';
const DAY = 86_400_000;
const PASSWORD = 'm7t2-browser-test-account-47!';
const DESKTOP = { width: 1440, height: 900 };
const viewports = [{ width: 1920, height: 1080 }, DESKTOP, { width: 390, height: 844 }];
const db = new PrismaClient();
const origin = `http://localhost:${Number(process.env.E2E_PORT ?? 3100)}`;

async function createActor() {
  const seed = authenticator.generateSecret();
  const user = await db.user.create({
    data: {
      email: `m7t2-browser-${randomUUID()}@example.test`, name: 'Session acceptance', role: 'ADMIN',
      passwordHash: await hashSecret(PASSWORD), totpEnabled: true, totpSecret: encrypt(seed),
    },
    select: { id: true, email: true },
  });
  return { ...user, code: () => authenticator.generate(seed) };
}

function liveCookie(context: BrowserContext) {
  return context.cookies(origin).then((cookies) => cookies.find(({ name }) => name === COOKIE));
}

async function cookieMetrics(response: Response, context: BrowserContext, effective: string, sid: string) {
  const emitted = (await response.headerValues('set-cookie')).filter((value) => value.startsWith(COOKIE + '='));
  expect(emitted.length).toBe(1);
  const stored = await liveCookie(context);
  if (!stored) throw new Error('Chromium did not store the issued session cookie');
  const [pair, ...attributes] = emitted[0].split(';');
  expect(pair === `${stored.name}=${stored.value}`).toBe(true);
  const expires = attributes.find((value) => /^\s*expires=/i.test(value));
  const maxAge = attributes.find((value) => /^\s*max-age=/i.test(value));
  const expiresMs = Date.parse(expires?.trim().slice('Expires='.length) ?? '');
  const lifetimeMs = Number(maxAge?.trim().slice('Max-Age='.length)) * 1_000;
  const token = await decode({ token: stored.value, salt: stored.name, secret: process.env.AUTH_SECRET! });
  expect(token?.sid === sid).toBe(true);
  expect(stored.httpOnly && stored.secure && stored.sameSite === 'Lax').toBe(true);
  expect(token?.effectiveExpiresAt).toBe(effective);
  expect(expiresMs).toBe((token?.exp ?? 0) * 1_000);
  expect(Date.parse(effective) - expiresMs).toBeGreaterThanOrEqual(0);
  expect(Date.parse(effective) - expiresMs).toBeLessThan(2_000);
  // Chromium applies Max-Age at receipt. Its stored epoch includes request time
  // and the fraction of a second rounded out of the server's Expires header.
  expect(lifetimeMs).toBeGreaterThan(0);
  expect(await response.finished()).toBeNull();
  const timing = response.request().timing();
  const storedAt = stored.expires * 1_000 - lifetimeMs;
  expect(storedAt).toBeGreaterThanOrEqual(timing.startTime - 100);
  expect(storedAt).toBeLessThanOrEqual(timing.startTime + timing.responseEnd + 100);
  return { expiresMs, browserExpiresMs: stored.expires * 1_000, cookie: stored };
}

function cookieCleared(values: string[]) {
  const session = values.filter((value) => value.startsWith(COOKIE + '='));
  return session.length > 0 && session.every((value) => {
    const maxAge = /;\s*Max-Age=(-?\d+)/i.exec(value)?.[1];
    const expires = /;\s*Expires=([A-Za-z]{3}, [^;,]+)/i.exec(value)?.[1];
    const expired = maxAge === undefined ? Date.parse(expires ?? '') <= Date.now() : Number(maxAge) <= 0;
    return value.startsWith(COOKIE + '=;') && expired;
  });
}

async function launch(chromium: BrowserType, profile: string, viewport: typeof DESKTOP) {
  return chromium.launchPersistentContext(profile, {
    headless: true, baseURL: origin, viewport, locale: 'en-US',
    hasTouch: viewport.width === 390, reducedMotion: 'reduce',
  });
}

function waitFor(page: Page, route: string, method: string) {
  return page.waitForResponse(
    (response) => new URL(response.url()).pathname === route && response.request().method() === method,
    { timeout: 15_000 },
  );
}

async function renewFromKeyboard(page: Page) {
  const receipts = new EventEmitter();
  await page.exposeFunction('captureActivityReceipt', (payload: unknown) => { receipts.emit('receipt', payload); });
  await page.evaluate((path) => {
    const nativeFetch = window.fetch;
    const activityUrl = new URL(path, location.origin).href;
    window.fetch = async (input, init) => {
      const url = new URL(input instanceof Request ? input.url : String(input), location.href);
      const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
      if (url.href !== activityUrl || method !== 'POST') return nativeFetch.call(window, input, init);
      window.fetch = nativeFetch;
      const response = await nativeFetch.call(window, input, init);
      // Copy the actual receipt out of the document before returning the original
      // response to the app. Chromium can evict a previous document's network body.
      const observer = window as Window & { captureActivityReceipt: (value: unknown) => Promise<void> };
      await observer.captureActivityReceipt(await response.clone().json().catch(() => null));
      return response;
    };
  }, ACTIVITY);
  const [[payload], response] = await Promise.all([
    once(receipts, 'receipt', { signal: AbortSignal.timeout(15_000) }),
    waitFor(page, ACTIVITY, 'POST'),
    page.keyboard.press('Shift'),
  ]);
  return { body: SessionActivityDTOSchema.parse(payload), response };
}

async function measure(page: Page, type: 'card' | 'work', main: string) {
  const source = await readFile('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
  const report = await page.evaluate(({ source, type, main }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source, type, main });
  expect(report.contentFound).toBe(true);
  expect(report.verdict.pass, JSON.stringify(report.verdict)).toBe(true);
  expect(await page.evaluate(() => Math.max(0, document.documentElement.scrollWidth - innerWidth))).toBe(0);
  return report;
}

async function openLogin(page: Page) {
  await page.goto('/en');
  const reject = page.getByRole('button', { name: 'Reject all', exact: true });
  await reject.click();
  await expect(reject).toBeHidden();
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await expect(page.getByTestId('login-submit')).toBeVisible();
}

async function loginStyle(page: Page, touch: boolean) {
  const card = await page.getByTestId('login-card').evaluate((element) => {
    const css = getComputedStyle(element);
    return {
      width: element.getBoundingClientRect().width, gap: css.rowGap, pad: css.paddingLeft,
      background: css.backgroundColor, foreground: css.color,
      border: css.borderTopWidth, radius: css.borderRadius, shadow: css.boxShadow,
    };
  });
  expect(card).toMatchObject({
    gap: '16px', pad: '16px', background: 'rgb(255, 255, 255)', foreground: 'rgb(0, 0, 0)',
    border: '2px', radius: '0px', shadow: 'none',
  });
  expect(card.width).toBeLessThanOrEqual(520);
  const submitHeight = (await page.getByTestId('login-submit').boundingBox())?.height ?? 0;
  expect(submitHeight).toBeGreaterThanOrEqual(touch ? 44 : 36);
  return { card, submitHeight };
}

async function signIn(page: Page, actor: Awaited<ReturnType<typeof createActor>>, viewport?: typeof DESKTOP) {
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-remember-device').check();
  if (viewport) await frame(page, '00-remember-device', viewport);
  await page.getByTestId('login-email').fill(actor.email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(actor.code());
  const [response] = await Promise.all([
    waitFor(page, '/api/auth/callback/credentials', 'POST'), page.getByTestId('login-submit').click(),
  ]);
  expect(response.ok() || response.status() === 302).toBe(true);
  expect(new URLSearchParams(response.request().postData() ?? '').get('rememberDevice')).toBe('true');
  await expect(page).toHaveURL(/\/admin\/stats$/);
  const account = await page.request.get(ACCOUNT);
  expect(account.status()).toBe(200);
  const dto = AccountDTOSchema.parse(await account.json());
  expect(dto.id === actor.id).toBe(true);
  expect(dto.currentDevice.remembered).toBe(true);
  const { id, createdAt, effectiveExpiresAt, absoluteExpiresAt } = dto.currentDevice;
  expect(Date.parse(effectiveExpiresAt) - Date.parse(createdAt)).toBe(7 * DAY);
  expect(Date.parse(absoluteExpiresAt ?? '') - Date.parse(createdAt)).toBe(30 * DAY);
  return { status: response.status(), id, createdAt, effectiveExpiresAt, absoluteExpiresAt, issued: await cookieMetrics(response, page.context(), effectiveExpiresAt, id) };
}

async function menu(page: Page, touch: boolean) {
  if (touch) await page.getByRole('button', { name: '打开导航菜单' }).click();
}

async function readOnlySsr(page: Page, sid: string) {
  const before = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: sid } });
  const response = await page.request.get('/admin/account', { maxRedirects: 0 });
  expect(response.status()).toBe(200);
  expect(await response.text()).toContain('Personal information');
  expect(response.headersArray().some(({ name, value }) =>
    name.toLowerCase() === 'set-cookie' && value.startsWith(COOKIE + '='))).toBe(false);
  const after = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: sid } });
  expect(after.lastActivityAt.getTime()).toBe(before.lastActivityAt.getTime());
}

async function ageDevice(sid: string, ageMs: number) {
  const row = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: sid } });
  if (!row.hardExpiresAt || !row.absoluteExpiresAt) throw new Error('Expected remembered device deadlines');
  const earlier = (date: Date) => new Date(date.getTime() - ageMs);
  return db.adminDeviceSession.update({
    where: { id: sid },
    data: {
      createdAt: earlier(row.createdAt), lastActivityAt: earlier(row.lastActivityAt),
      hardExpiresAt: earlier(row.hardExpiresAt), absoluteExpiresAt: earlier(row.absoluteExpiresAt),
    },
  });
}

async function profilePath(info: TestInfo) {
  await mkdir(info.outputDir, { recursive: true });
  return mkdtemp(path.join(info.outputDir, 'chromium-profile-'));
}

async function frame(page: Page, name: string, viewport: typeof DESKTOP) {
  const output = process.env.M7T2_GIF_FRAMES;
  if (!output || viewport !== DESKTOP) return;
  await mkdir(output, { recursive: true });
  if (name === '01-activity-renewed') await expect(page.getByTestId('account-email')).toBeVisible();
  await page.screenshot({
    path: path.join(output, name + '.png'), animations: 'disabled',
    mask: [page.locator('.adm-account-name'), ...['account-name', 'account-email', 'login-email', 'login-totp']
      .map((id) => page.getByTestId(id))],
    maskColor: '#767676',
  });
}

async function attach(info: TestInfo, evidence: unknown) {
  await info.attach('m7t2-session-evidence', { body: JSON.stringify(evidence, null, 2), contentType: 'application/json' });
}

function responseCookies(response: APIResponse) {
  return response.headersArray().filter(({ name }) => name.toLowerCase() === 'set-cookie').map(({ value }) => value);
}

if (process.env.M7T2_E2E === '1') {
  const url = new URL(process.env.DATABASE_URL ?? '');
  if (!['postgresql:', 'postgres:'].includes(url.protocol)
    || !['127.0.0.1', 'localhost'].includes(url.hostname)
    || !/^\/m7t2_session_e2e(?:_[a-z0-9]+)?$/.test(url.pathname)
    || url.search) throw new Error('M7T2_E2E requires its own local PostgreSQL test database');
  test.use({ trace: 'off', screenshot: 'off', video: 'off' });
  test.beforeAll(async () => {
    const [version] = await db.$queryRaw<Array<{ major: number }>>`
      SELECT (current_setting('server_version_num')::int / 10000) AS major
    `;
    expect(version.major).toBe(17);
  });
  test.afterAll(() => db.$disconnect());

  for (const viewport of viewports) {
    test(`M7-T2 E-01/E-04/E-71: remembered Chromium profile survives relaunch at ${viewport.width}×${viewport.height}`,
      async ({ playwright }, info) => {
        test.setTimeout(120_000);
        const touch = viewport.width === 390;
        const profile = await profilePath(info);
        const actor = await createActor();
        let context: BrowserContext | undefined;
        try {
          context = await launch(playwright.chromium, profile, viewport);
          let page = context.pages()[0];
          await openLogin(page);
          const login = await measure(page, 'card', '[data-testid="login-card"]');
          const style = await loginStyle(page, touch);
          const initial = await signIn(page, actor, viewport);
          await expect(page.locator('html')).toHaveAttribute('data-admin-activity', 'on');
          await expect(page.getByTestId('admin-account-link')).toBeAttached();
          const browserVersion = context.browser()?.version() ?? await page.evaluate(() => navigator.userAgent);

          // Age the entire device timeline together so the account DTO still sees
          // a valid date order while the browser holds the original signed cookie.
          const aged = await ageDevice(initial.id, 16 * 60_000);
          await readOnlySsr(page, initial.id);
          await expect.poll(() => Date.now()).toBeGreaterThan(Date.parse(initial.createdAt) + 2_000);
          await page.bringToFront();
          await expect.poll(() => page.evaluate(() => document.visibilityState === 'visible' && document.hasFocus())).toBe(true);
          const { response: renewed, body } = await renewFromKeyboard(page);
          expect(renewed.status()).toBe(200);
          expect(body.absoluteExpiresAt).toBe(aged.absoluteExpiresAt?.toISOString());
          const issued = await cookieMetrics(renewed, context, body.effectiveExpiresAt, initial.id);
          expect(issued.expiresMs).toBeGreaterThan(initial.issued.expiresMs);
          const persisted = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: initial.id } });
          expect(persisted.lastActivityAt.getTime()).toBeGreaterThan(aged.lastActivityAt.getTime());
          expect(persisted.lastActivityAt.getTime() + 7 * DAY).toBe(Date.parse(body.effectiveExpiresAt));
          await menu(page, touch);
          await page.getByTestId('admin-account-link').click({ timeout: 7_000 });
          await expect(page.getByRole('heading', { name: 'Personal information', exact: true })).toBeVisible();
          await frame(page, '01-activity-renewed', viewport);
          await page.getByTestId('account-devices-link').click();
          await expect(page.getByTestId('device-list')).toBeVisible();
          const devices = await measure(page, 'work', 'main.adm-main');

          await context.close();
          context = undefined;
          context = await launch(playwright.chromium, profile, viewport);
          expect((await liveCookie(context))?.value === issued.cookie.value).toBe(true);
          page = context.pages()[0];
          const requestsBefore: string[] = [];
          page.on('request', (request) => {
            if (request.method() === 'POST' && new URL(request.url()).pathname === ACTIVITY) requestsBefore.push(ACTIVITY);
          });
          const restored = await page.goto('/admin/account/devices');
          expect(restored?.status()).toBe(200);
          expect((await restored?.headerValues('set-cookie'))?.some((value) => value.startsWith(COOKIE + '='))).toBe(false);
          await expect(page.getByTestId('device-list')).toBeVisible();
          await expect(page.locator('html')).toHaveAttribute('data-admin-activity', 'on');
          const restoredAccount = await page.request.get(ACCOUNT);
          expect(restoredAccount.status()).toBe(200);
          expect(AccountDTOSchema.parse(await restoredAccount.json()).currentDevice.id === initial.id).toBe(true);
          expect(requestsBefore).toHaveLength(0);
          expect((await db.adminDeviceSession.findUniqueOrThrow({ where: { id: initial.id } })).lastActivityAt.getTime())
            .toBe(persisted.lastActivityAt.getTime());
          await frame(page, '02-profile-reopened', viewport);

          await menu(page, touch);
          const [signedOut] = await Promise.all([
            waitFor(page, '/api/auth/signout', 'POST'), page.getByTestId('admin-signout').click(),
          ]);
          expect(signedOut.status()).toBe(200);
          expect(cookieCleared(await signedOut.headerValues('set-cookie'))).toBe(true);
          expect((await db.adminDeviceSession.findUniqueOrThrow({ where: { id: initial.id } })).revokedReason).toBe('sign_out');
          await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
          await expect(page.getByTestId('login-submit')).toBeVisible();
          expect(Boolean(await liveCookie(context))).toBe(false);
          const replay = await page.request.get(ACCOUNT, { headers: { cookie: `${COOKIE}=${issued.cookie.value}` } });
          expect(replay.status()).toBe(401);
          await frame(page, '03-signed-out', viewport);
          await attach(info, {
            browserVersion, viewport, login, devices, style, loginStatus: initial.status, authJsBeta: '5.0.0-beta.32',
            initial: { expiresMs: initial.issued.expiresMs, browserExpiresMs: initial.issued.browserExpiresMs,
              effective: initial.effectiveExpiresAt, absolute: initial.absoluteExpiresAt },
            activity: { status: renewed.status(), expiresMs: issued.expiresMs, browserExpiresMs: issued.browserExpiresMs, ...body },
            ssr: { status: 200, sessionSetCookie: false, wroteActivity: false },
            sameDiskProfile: true, restore: { status: restored?.status(), protectedStatus: restoredAccount.status(), writes: 0 },
            signout: { status: signedOut.status(), cleared: true, reason: 'sign_out', oldCookieStatus: replay.status() },
          });
        } finally {
          await context?.close();
          await db.user.delete({ where: { id: actor.id } });
          await rm(profile, { recursive: true, force: true });
        }
      });
  }

  for (const invalid of ['expired', 'revoked'] as const) {
    test(`M7-T2 E-04/E-70: Chromium reopens with an original ${invalid} session and the server rejects it`,
      async ({ playwright, request }, info) => {
        test.setTimeout(90_000);
        const profile = await profilePath(info);
        const actor = await createActor();
        let context: BrowserContext | undefined;
        try {
          context = await launch(playwright.chromium, profile, DESKTOP);
          const page = context.pages()[0];
          await openLogin(page);
          const signed = await signIn(page, actor);
          await expect(page.locator('html')).toHaveAttribute('data-admin-activity', 'on');
          const beforeClose = await liveCookie(context);
          if (!beforeClose) throw new Error('Expected the live session before closing Chromium');
          const token = await decode({ token: beforeClose.value, salt: COOKIE, secret: process.env.AUTH_SECRET! });
          expect(token?.sid === signed.id).toBe(true);
          const original = `${COOKIE}=${beforeClose.value}`;
          await context.close();
          context = undefined;
          if (invalid === 'expired') {
            await ageDevice(signed.id, 7 * DAY + 1_000);
          } else {
            const csrf = await request.get('/api/auth/csrf', { headers: { cookie: original } });
            expect(csrf.status()).toBe(200);
            const csrfCookie = responseCookies(csrf).find((value) => /^(?:__Host-)?authjs\.csrf-token=/.test(value));
            if (!csrfCookie) throw new Error('Auth.js did not issue a CSRF cookie');
            const response = await request.post('/api/auth/signout', {
              maxRedirects: 0, headers: { Origin: origin, cookie: `${original}; ${csrfCookie.split(';', 1)[0]}` },
              form: { csrfToken: (await csrf.json()).csrfToken, callbackUrl: origin + '/admin-login' },
            });
            expect(response.status()).toBe(302);
            expect(cookieCleared(responseCookies(response))).toBe(true);
            expect((await db.adminDeviceSession.findUniqueOrThrow({ where: { id: signed.id } })).revokedReason).toBe('sign_out');
          }
          context = await launch(playwright.chromium, profile, DESKTOP);
          const recovered = await liveCookie(context);
          expect(Boolean(recovered), 'The original profile must load a persisted cookie').toBe(true);
          expect(recovered?.value === beforeClose.value, 'The persisted cookie must match the pre-close session').toBe(true);
          expect((recovered?.expires ?? -1) * 1_000).toBeGreaterThan(Date.now());
          const protectedRead = await context.request.get(ACCOUNT);
          expect(protectedRead.status()).toBe(401);
          expect(cookieCleared(responseCookies(protectedRead))).toBe(true);
          expect(Boolean(await liveCookie(context))).toBe(false);
          const reopen = context.pages()[0];
          await reopen.goto('/admin/account');
          await expect(reopen).toHaveURL(/\/admin-login\?callbackUrl=/);
          await expect(reopen.getByTestId('login-submit')).toBeVisible();
          await attach(info, { invalid, sameDiskProfile: true, originalCookieStillLiveAtClient: true,
            protectedStatus: protectedRead.status(), cleared: true, page: '/admin-login' });
        } finally {
          await context?.close();
          await db.user.delete({ where: { id: actor.id } });
          await rm(profile, { recursive: true, force: true });
        }
      });
  }
}
