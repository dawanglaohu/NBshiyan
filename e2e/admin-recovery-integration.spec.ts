import { randomBytes, randomUUID } from 'node:crypto';
import { mkdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { expect, test, type Frame, type Locator, type Page, type Request, type Response, type TestInfo } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import { encrypt, hashSecret, verifySecret } from '../src/lib/server/admin/crypto';

const API = '/api/auth-admin/recovery';
const PASSWORD = 'm7t5-browser-fixture-password!';
const VIEWPORTS = [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }, { width: 390, height: 844 }];
const FRAMES_DIR = process.env.M7T5_FRAMES_DIR;

const CREDENTIALS_CALLBACK = '/api/auth/callback/credentials';
const AUTH_SESSION = '/api/auth/session';
const ACCOUNT = '/api/admin/account';
const STATS = '/admin/stats';
type LoginTiming = {
  event: string;
  elapsedMs: number;
  path?: string;
  status?: number;
  present?: boolean;
};

async function fillPasswordSignIn(page: Page, email: string, secret: string) {
  await page.getByRole('button', { name: 'Password sign-in', exact: true }).click();
  await page.getByLabel('Account (email)').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('Authenticator code').fill(authenticator.generate(secret));
}

async function signIn(page: Page, email: string, secret: string) {
  await fillPasswordSignIn(page, email, secret);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/stats$/);
  expect((await page.request.get('/api/admin/account')).status()).toBe(200);
}

async function signInAfterRecovery(page: Page, email: string, secret: string, timeline: LoginTiming[]) {
  await fillPasswordSignIn(page, email, secret);
  const origin = new URL(page.url()).origin;
  const startedAt = performance.now();
  function record(event: string, fields: Omit<LoginTiming, 'event' | 'elapsedMs'> = {}) {
    timeline.push({ event, elapsedMs: Math.round(performance.now() - startedAt), ...fields });
  }
  function pathOf(request: Request) {
    const { origin: requestOrigin, pathname } = new URL(request.url());
    if (requestOrigin !== origin) return;
    const method = request.method();
    if (method === 'POST' && pathname === CREDENTIALS_CALLBACK) return pathname;
    if (method === 'GET' && (pathname === AUTH_SESSION || pathname === ACCOUNT)) return pathname;
  }
  const onRequest = (request: Request) => {
    const path = pathOf(request);
    if (path) record('request', { path });
  };
  const onResponse = (response: Response) => {
    const path = pathOf(response.request());
    if (path) record('response', { path, status: response.status() });
  };
  const onNavigation = (frame: Frame) => {
    if (frame === page.mainFrame() && frame.url() === origin + STATS) record('navigation', { path: STATS });
  };
  page.on('request', onRequest);
  page.on('response', onResponse);
  page.on('framenavigated', onNavigation);
  try {
    // The form loads the account to resolve its destination before it navigates.
    // Start the navigation deadline after that real lookup has returned.
    const [callback, account] = await Promise.all([
      page.waitForResponse((response) => pathOf(response.request()) === CREDENTIALS_CALLBACK),
      page.waitForResponse((response) => pathOf(response.request()) === ACCOUNT),
      page.getByRole('button', { name: 'Sign in', exact: true }).click(),
    ]);
    expect(callback.status()).toBe(200);
    expect(account.status()).toBe(200);
    const cookies = await page.context().cookies(origin);
    const present = cookies.some(({ name, value }) => /authjs\.session-token(?:\.\d+)?$/.test(name) && Boolean(value));
    record('session-cookie', { present });
    expect(present).toBe(true);

    await expect(page).toHaveURL(origin + STATS);
    const protectedAccount = await page.request.get(ACCOUNT);
    record('protected-get', { path: ACCOUNT, status: protectedAccount.status() });
    expect(protectedAccount.status()).toBe(200);
  } finally {
    page.off('request', onRequest);
    page.off('response', onResponse);
    page.off('framenavigated', onNavigation);
  }
}

async function clickRecovery(page: Page, action: string, button: Locator) {
  const [response] = await Promise.all([
    page.waitForResponse((reply) => new URL(reply.url()).pathname === `${API}/${action}`
      && reply.request().method() === 'POST'),
    button.click(),
  ]);
  return response;
}

async function measurement(page: Page, source: string, phase: string, phone: boolean) {
  const report = await page.evaluate(({ probeSource, state }) => {
    const probe = (0, eval)(`${probeSource}; densityProbe;`);
    const card = document.querySelector<HTMLElement>('.recovery-card')!;
    const style = getComputedStyle(card);
    const wrap = getComputedStyle(document.querySelector('main.lg-wrap')!);
    const active = getComputedStyle(document.activeElement!);
    return {
      phase: state,
      density: probe({ type: 'card', density: 7, gutter: 16, gap: 16, pad: 16, main: 'main.lg-wrap' }),
      width: card.getBoundingClientRect().width,
      padding: style.paddingInlineStart,
      gutter: wrap.paddingInlineStart,
      gap: style.rowGap,
      border: style.borderTopWidth,
      borderColor: style.borderTopColor,
      radius: style.borderTopLeftRadius,
      shadow: style.boxShadow,
      focusColor: active.outlineColor,
      focusWidth: active.outlineWidth,
      controls: [...card.querySelectorAll('button, input, select, a, summary')].map((control) => {
        const { height, width } = control.getBoundingClientRect();
        return { kind: control.tagName, height, width };
      }),
    };
  }, { probeSource: source, state: phase });
  expect(report.density.verdict.pass, JSON.stringify({
    phase, verdict: report.density.verdict, counts: report.density.counts,
    problems: report.density.layoutIssues?.map((item: { selector: string }) => item.selector),
  })).toBe(true);
  expect(report.density.overflowX).toBe(0);
  expect(report).toMatchObject({
    padding: '16px', gutter: '16px', gap: '16px', border: '2px', borderColor: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none',
  });
  expect(report.width).toBeLessThanOrEqual(520);
  for (const control of report.controls) {
    if (phone) expect(Math.min(control.height, control.width), `${phase} ${control.kind} touch target`).toBeGreaterThanOrEqual(44);
    else if (['INPUT', 'SELECT', 'BUTTON'].includes(control.kind)) expect(control.height).toBeGreaterThanOrEqual(36);
  }
  return report;
}

async function frame(page: Page, width: number, name: string) {
  if (!FRAMES_DIR) return;
  const directory = path.join(FRAMES_DIR, String(width));
  await mkdir(directory, { recursive: true });
  await page.screenshot({
    path: path.join(directory, `${name}.png`),
    mask: [page.locator('input'), page.locator('.recovery-qr, .recovery-uri, .recovery-codes')],
    maskColor: '#dddddd',
  });
}

async function openedFromLogin(page: Page) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login$/);
  await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);
  await page.getByRole('link', { name: 'Cannot use your authenticator?', exact: true }).click();
  await expect(page).toHaveURL(/\/admin-recovery$/);
  await expect(page.getByRole('heading', { name: 'Recover administrator access', exact: true })).toBeVisible();
}

async function enrollInBrowser(page: Page) {
  const response = await clickRecovery(page, 'enroll', page.getByRole('button', { name: 'Continue setup', exact: true }));
  expect(response.status()).toBe(200);
  await expect(page.getByRole('heading', { name: 'Set up your new authenticator', exact: true })).toBeFocused();
  await page.getByText('Show manual setup URI', { exact: true }).click();
  const uri = page.getByTestId('recovery-uri');
  await expect(uri).toBeVisible();
  const value = await uri.textContent();
  const expiry = await page.getByTestId('recovery-expiry').getAttribute('datetime');
  if (!value || !expiry) throw new Error('Missing recovery URI or expiry in the live wizard');
  return { value, expiry };
}

async function attach(testInfo: TestInfo, data: object) {
  await testInfo.attach('m7t5-recovery-evidence', { body: JSON.stringify(data, null, 2), contentType: 'application/json' });
}

// The owning CI gate invokes the isolated suite explicitly. Default A3 discovery is count-locked.
if (process.env.M7T5_E2E === '1') {
  const raw = process.env.DATABASE_URL;
  const url = new URL(raw ?? 'http://missing');
  if (!['postgresql:', 'postgres:'].includes(url.protocol)
    || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
    || url.pathname !== '/m7t5_recovery_e2e' || url.search) {
    throw new Error('M7T5_E2E requires a dedicated local m7t5_recovery_e2e database');
  }
  const db = new PrismaClient({ datasourceUrl: raw });
  test.use({ trace: 'off', screenshot: 'off', video: 'off' });
  test.afterAll(() => db.$disconnect());

  for (const viewport of VIEWPORTS) {
    test.describe(`M7-T5 recovery ${viewport.width}×${viewport.height}`, () => {
      test.use({ viewport, hasTouch: viewport.width === 390 });

      test('E-10/E-11/E-14/E-15 visible recovery, restricted re-entry and one-time completion', async ({ page, browser, baseURL }, testInfo) => {
        test.setTimeout(105_000);
        const source = await readFile('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
        const code = randomBytes(5).toString('hex');
        const spare = randomBytes(5).toString('hex');
        const oldSecret = authenticator.generateSecret();
        const user = await db.user.create({
          data: {
            email: `m7t5-${randomUUID()}@example.test`, name: 'Recovery acceptance', role: 'ADMIN',
            passwordHash: await hashSecret(PASSWORD), totpEnabled: true, totpSecret: encrypt(oldSecret),
            recoveryCodes: await Promise.all([code, spare].map(hashSecret)),
          },
        });
        const old = await browser.newContext({ baseURL });
        const phone = viewport.width === 390;
        const measurements = [];
        const network: { path: string; status: number }[] = [];
        const recoverySignIn: LoginTiming[] = [];
        page.on('response', (response) => {
          const pathname = new URL(response.url()).pathname;
          if (pathname.startsWith(`${API}/`) && response.request().method() === 'POST') {
            network.push({ path: pathname, status: response.status() });
          }
        });
        try {
          const oldPage = await old.newPage();
          await oldPage.goto('/admin-login');
          await signIn(oldPage, user.email, oldSecret);
          await openedFromLogin(page);

          const method = page.getByLabel('Recovery method');
          await page.keyboard.press('Tab');
          await expect(method).toBeFocused();
          const entry = await measurement(page, source, 'entry', phone);
          expect(entry).toMatchObject({ focusColor: 'rgb(180, 87, 0)', focusWidth: '2px' });
          measurements.push(entry);
          await frame(page, viewport.width, '00-entry');
          await method.selectOption('NONE');
          await expect(page.getByText(/Contact the server owner/)).toBeVisible();
          await expect(page.getByTestId('recovery-start')).toHaveCount(0);
          await expect(page.getByRole('button', { name: 'Continue setup' })).toHaveCount(0);
          measurements.push(await measurement(page, source, 'owner-help', phone));
          expect(network).toEqual([]);
          const headers = { origin: baseURL! };
          const authorizations = await page.request.post('/api/admin/account/recovery-authorizations', {
            headers, data: { targetUserId: user.id, reason: 'Browser acceptance' },
          });
          const passwordChange = await page.request.post('/api/admin/account/password', {
            headers, data: { newPassword: 'm7t5-anonymous-attempt-only!' },
          });
          expect([authorizations.status(), passwordChange.status()]).toEqual([401, 401]);
          expect(await db.adminRecoveryPermit.count({ where: { targetUserId: user.id } })).toBe(0);
          expect((await db.user.findUniqueOrThrow({ where: { id: user.id } })).passwordHash === user.passwordHash).toBe(true);

          await method.selectOption('RECOVERY_CODE');
          await page.getByLabel('Account (email)').fill(user.email);
          const credential = page.getByLabel('Recovery code', { exact: true });
          await expect(credential).toHaveAttribute('required', '');
          const start = page.getByTestId('recovery-start');
          await start.click();
          expect(network).toEqual([]);
          const wrong = [code, spare].includes('0000000000') ? '1111111111' : '0000000000';
          await credential.fill(wrong);
          expect((await clickRecovery(page, 'start', start)).status()).toBe(401);
          const rejection = page.getByRole('main').getByRole('alert');
          await expect(rejection).toBeVisible();
          await expect(rejection).toContainText('Recovery could not be verified.');
          measurements.push(await measurement(page, source, 'rejected', phone));
          await frame(page, viewport.width, '01-rejected');

          await credential.fill(code);
          const [started] = await Promise.all([
            page.waitForResponse((response) => new URL(response.url()).pathname === `${API}/start`
              && response.request().method() === 'POST'),
            db.$transaction(async (tx) => {
              await tx.$queryRaw`SELECT id FROM "User" WHERE id = ${user.id} FOR UPDATE`;
              await start.click();
              await expect(start).toHaveAttribute('aria-busy', 'true', { timeout: 3_000 });
              measurements.push(await measurement(page, source, 'submitting', phone));
            }, { timeout: 8_000 }),
          ]);
          expect(started.status()).toBe(200);
          const expiry = page.getByTestId('recovery-expiry');
          await expect(expiry).toBeVisible();
          const startsUntil = await expiry.getAttribute('datetime');
          expect(startsUntil).toBeTruthy();
          const restricted = (await page.context().cookies()).find(({ name }) => name === 'pj_recovery');
          expect(restricted && {
            path: restricted.path, secure: restricted.secure, httpOnly: restricted.httpOnly, sameSite: restricted.sameSite,
          }).toEqual({ path: API, secure: true, httpOnly: true, sameSite: 'Strict' });
          expect((await page.request.get('/api/admin/account')).status()).toBe(401);
          measurements.push(await measurement(page, source, 'restricted', phone));
          await frame(page, viewport.width, '02-restricted');

          const first = await enrollInBrowser(page);
          await page.reload();
          const resumed = await enrollInBrowser(page);
          expect(first.value === resumed.value).toBe(true);
          expect(first.expiry).toBe(resumed.expiry);
          expect(first.expiry).toBe(startsUntil);
          const active = await db.user.findUniqueOrThrow({ where: { id: user.id } });
          expect(active.totpSecret === user.totpSecret && active.passwordHash === user.passwordHash).toBe(true);
          measurements.push(await measurement(page, source, 'resumed', phone));
          await frame(page, viewport.width, '03-resumed');

          const newSecret = new URL(resumed.value).searchParams.get('secret');
          if (!newSecret) throw new Error('No secret in the live manual setup URI');
          await page.getByLabel('New authenticator code').fill(authenticator.generate(newSecret));
          expect((await clickRecovery(page, 'confirm', page.getByTestId('recovery-confirm'))).status()).toBe(200);
          const result = page.getByTestId('recovery-result');
          await expect(result).toBeVisible();
          await expect(result.getByRole('heading')).toBeFocused();
          const codes = await result.locator('li code').allTextContents();
          expect(new Set(codes).size).toBe(10);
          expect((await page.context().cookies()).some(({ name }) => name === 'pj_recovery' || /authjs\.session-token/.test(name))).toBe(false);
          expect((await page.request.get('/api/admin/account')).status()).toBe(401);
          expect((await oldPage.request.get('/api/admin/account')).status()).toBe(401);
          const after = await db.user.findUniqueOrThrow({ where: { id: user.id } });
          expect(after.sessionVersion).toBe(user.sessionVersion + 2);
          expect(after.totpSecret !== user.totpSecret && after.passwordHash === user.passwordHash).toBe(true);
          expect(after.recoveryCodes.length).toBe(10);
          for (const [index, material] of codes.entries()) expect(await verifySecret(after.recoveryCodes[index], material)).toBe(true);
          const oldMaterial = await page.request.post(`${API}/start`, {
            headers: { origin: baseURL! }, data: { email: user.email, credentialKind: 'RECOVERY_CODE', credential: spare },
          });
          expect(oldMaterial.status()).toBe(401);
          network.push({ path: `${API}/start`, status: oldMaterial.status() });
          measurements.push(await measurement(page, source, 'complete', phone));
          await frame(page, viewport.width, '04-complete');

          await page.getByTestId('recovery-login').click();
          await expect(page).toHaveURL(/\/admin-login$/);
          await frame(page, viewport.width, '05-login');
          await page.goBack();
          await expect(page).toHaveURL(/\/admin-recovery$/);
          await expect(result).toHaveCount(0);
          await page.reload();
          await expect(result).toHaveCount(0);
          expect(await page.evaluate((materials) => {
            const places = [document.body.textContent ?? '', JSON.stringify(localStorage), JSON.stringify(sessionStorage)];
            return materials.some((material) => places.some((place) => place.includes(material)));
          }, codes)).toBe(false);
          const confirmStep = after.totpLastStep;
          if (confirmStep === null) throw new Error('Missing final confirmation TOTP step');
          await delay(Math.max(0, (confirmStep + 1) * 30_000 + 120 - Date.now()));
          await page.getByTestId('recovery-login').click();
          await signInAfterRecovery(page, user.email, newSecret, recoverySignIn);
        } finally {
          await attach(testInfo, { viewport, network, measurements, recoverySignIn });
          await old.close();
        }
      });
    });
  }
}
