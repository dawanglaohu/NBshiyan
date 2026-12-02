import { randomBytes, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';
import { RecoveryCompleteDTOSchema, RecoveryEnrollDTOSchema, RecoveryStateDTOSchema } from '../src/lib/contracts/recovery';

const API = '/api/auth-admin/recovery';
const PASSWORD = 'e2e-only-recovery-Passw0rd!';
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function createAccount() {
  const secret = authenticator.generateSecret();
  const credential = randomBytes(5).toString('hex');
  const user = await db.user.create({
    data: {
      email: `recovery-${randomUUID()}@example.test`,
      role: 'ADMIN',
      name: 'Recovery test administrator',
      passwordHash: await hashSecret(PASSWORD),
      totpEnabled: true,
      totpSecret: encrypt(secret),
      recoveryCodes: [await hashSecret(credential)],
    },
  });
  return { user, credential, secret };
}

function postResponse(page: Page, operation: string) {
  return page.waitForResponse((response) =>
    new URL(response.url()).pathname === `${API}/${operation}` && response.request().method() === 'POST',
  );
}

// Read a clone of the original POST response while the page still owns it.
async function readRecoveryPost(page: Page, operation: string, button: Locator) {
  const capture = await page.evaluateHandle((path) => {
    const original = window.fetch;
    let restore = () => {};
    const payload = new Promise<unknown>((resolve, reject) => {
      const observe: typeof fetch = (input, init) => {
        const pending = original.call(window, input, init);
        const request = input instanceof Request ? input : undefined;
        const url = new URL(request?.url ?? String(input), document.baseURI);
        if (url.origin === location.origin && url.pathname === path && (init?.method ?? request?.method) === 'POST') {
          restore();
          pending.then((response) => response.clone().json()).then(resolve, reject);
        }
        return pending;
      };
      restore = () => { if (window.fetch === observe) window.fetch = original; };
      window.fetch = observe;
    });
    return { payload, restore };
  }, `${API}/${operation}`);
  try {
    const [response, payload] = await Promise.all([
      postResponse(page, operation), capture.evaluate((value) => value.payload), button.click(),
    ]);
    return { response, payload };
  } finally {
    if (!page.isClosed()) await capture.evaluate((value) => value.restore());
    await capture.dispose();
  }
}

function observeRecoveryRequests(page: Page) {
  const requests: string[] = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith(API) || path.endsWith('/recovery-authorizations')) requests.push(`${request.method()} ${path}`);
  });
  return requests;
}

async function openFromHome(page: Page) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login$/);
  await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);
  const link = page.getByRole('link', { name: 'Cannot use your authenticator?' });
  await expect(link).toHaveAttribute('data-testid', 'login-recovery');
  await link.click();
  await expect(page).toHaveURL(/\/admin-recovery$/);
  await expect(page.getByRole('heading', { name: 'Recover administrator access' })).toBeVisible();
  await expect(page.locator('input[type="password"], input[name="password"], input[name="newPassword"], input[name="passwordHash"]')).toHaveCount(0);
}

async function start(page: Page, email: string, credential: string) {
  await page.getByLabel('Account (email)').fill(email);
  await page.getByLabel('Recovery code', { exact: true }).fill(credential);
  const { response, payload } = await readRecoveryPost(page, 'start', page.getByTestId('recovery-start'));
  expect(response.status()).toBe(200);
  const body = response.request().postDataJSON();
  expect(Object.keys(body).sort()).toEqual(['credential', 'credentialKind', 'email']);
  expect(body.email === email && body.credential === credential && body.credentialKind === 'RECOVERY_CODE').toBe(true);
  const data = RecoveryStateDTOSchema.parse(payload);
  await expect(page.getByTestId('recovery-expiry')).toHaveAttribute('datetime', data.expiresAt);
  return data;
}

async function enroll(page: Page) {
  const { response, payload } = await readRecoveryPost(page, 'enroll', page.getByRole('button', { name: 'Continue setup', exact: true }));
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toEqual({});
  const data = RecoveryEnrollDTOSchema.parse(payload);
  await expect(page.getByRole('heading', { name: 'Set up your new authenticator' })).toBeFocused();
  await expect(page.getByTestId('recovery-expiry')).toHaveAttribute('datetime', data.expiresAt);
  await page.getByText('Show manual setup URI', { exact: true }).click();
  await expect(page.getByTestId('recovery-uri')).toBeVisible();
  expect((await page.getByTestId('recovery-uri').textContent()) === data.otpauthUri).toBe(true);
  const secret = new URL(data.otpauthUri).searchParams.get('secret');
  if (!secret) throw new Error('Recovery enroll did not return authenticator material');
  return { ...data, secret };
}

async function signIn(page: Page, email: string, secret: string, succeeds: boolean) {
  await page.getByRole('button', { name: 'Password sign-in', exact: true }).click();
  await page.getByLabel('Account (email)').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  const code = authenticator.generate(secret);
  await page.getByLabel('Authenticator code').fill(code);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  if (succeeds) {
    await expect(page).toHaveURL(/\/admin\/stats$/);
    expect((await page.request.get('/api/admin/account')).status()).toBe(200);
  } else {
    await expect(page.getByRole('main').getByRole('alert')).toBeVisible();
    expect((await page.request.get('/api/admin/account')).status()).toBe(401);
  }
  return code;
}

async function assertNoCodes(page: Page, codes: string[]) {
  const present = await page.evaluate((secrets) => {
    const surfaces = [JSON.stringify(localStorage), JSON.stringify(sessionStorage), document.body.textContent ?? ''];
    return secrets.some((secret) => surfaces.some((surface) => surface.includes(secret)));
  }, codes);
  expect(present).toBe(false);
}

test('visible recovery link, restricted resume, one-time codes and fresh login', async ({ page, browser, baseURL }) => {
  test.setTimeout(100_000);
  const { user, credential, secret } = await createAccount();
  const old = await browser.newContext({ baseURL });
  try {
    const oldPage = await old.newPage();
    await oldPage.goto('/admin-login');
    await signIn(oldPage, user.email, secret, true);

    await openFromHome(page);
    const requests = observeRecoveryRequests(page);
    const started = await start(page, user.email, credential);
    expect(requests).toEqual([`POST ${API}/start`]);
    const cookie = (await page.context().cookies()).find(({ name }) => name === 'pj_recovery');
    if (!cookie) throw new Error('The restricted cookie was not issued');
    expect({ secure: cookie.secure, httpOnly: cookie.httpOnly, sameSite: cookie.sameSite, path: cookie.path }).toEqual({
      secure: true, httpOnly: true, sameSite: 'Strict', path: API,
    });
    const unauthorized = await page.request.get('/api/admin/account', { headers: { cookie: `${cookie.name}=${cookie.value}` } });
    expect(unauthorized.status()).toBe(401);
    expect(Object.keys(await unauthorized.json()).filter((key) => ['id', 'name', 'email', 'role', 'device'].includes(key))).toEqual([]);
    expect((await oldPage.request.get('/api/admin/account')).status()).toBe(401);

    const first = await enroll(page);
    expect(Date.parse(first.expiresAt)).toBeLessThanOrEqual(Date.parse(started.expiresAt));
    await page.reload();
    const resumed = await enroll(page);
    expect(resumed.otpauthUri === first.otpauthUri).toBe(true);
    expect(resumed.expiresAt).toBe(first.expiresAt);
    const retained = await db.user.findUniqueOrThrow({ where: { id: user.id } });
    expect(retained.totpSecret === user.totpSecret && retained.passwordHash === user.passwordHash).toBe(true);

    const code = authenticator.generate(resumed.secret);
    await page.getByLabel('New authenticator code').fill(code);
    const { response, payload } = await readRecoveryPost(page, 'confirm', page.getByTestId('recovery-confirm'));
    expect(response.status()).toBe(200);
    const body = response.request().postDataJSON();
    expect(Object.keys(body)).toEqual(['totp']);
    expect(body.totp === code).toBe(true);
    const { recoveryCodes } = RecoveryCompleteDTOSchema.parse(payload);
    const panel = page.getByTestId('recovery-result');
    await expect(panel.getByRole('listitem')).toHaveCount(10);
    expect((await panel.getByRole('listitem').allTextContents()).every((value, index) => value === recoveryCodes[index])).toBe(true);
    expect(requests).toEqual(['start', 'enroll', 'enroll', 'confirm'].map((operation) => `POST ${API}/${operation}`));
    expect((await page.context().cookies()).some(({ name }) => name === 'pj_recovery')).toBe(false);

    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })));
    await expect(panel).toHaveCount(0);
    await assertNoCodes(page, recoveryCodes);
    await page.getByRole('link', { name: 'Return to sign in' }).click();
    await expect(page).toHaveURL(/\/admin-login$/);
    await assertNoCodes(page, recoveryCodes);
    await page.goBack();
    await expect(panel).toHaveCount(0);
    await page.getByRole('link', { name: 'Return to sign in' }).click();
    await expect.poll(() => authenticator.generate(resumed.secret) !== code, { timeout: 35_000 }).toBe(true);
    await signIn(page, user.email, secret, false);
    await signIn(page, user.email, resumed.secret, true);
  } finally {
    await old.close();
  }
});

test('a real SELF_REAUTH cookie continues through enroll without recovery start', async ({ page }) => {
  test.setTimeout(65_000);
  const { user, secret } = await createAccount();
  await page.goto('/admin-login');
  const signInCode = await signIn(page, user.email, secret, true);
  await expect.poll(() => authenticator.generate(secret) !== signInCode, { timeout: 35_000 }).toBe(true);
  const origin = new URL(page.url()).origin;
  const reset = await page.request.post('/api/admin/account/2fa/reset', {
    headers: { origin },
    data: { currentPassword: PASSWORD, totp: authenticator.generate(secret) },
  });
  expect(reset.status()).toBe(200);
  const { enrollLink, reenrollRequired } = await reset.json();
  expect(reenrollRequired).toBe(true);
  expect(new URL(enrollLink).pathname).toBe('/admin-recovery');
  const requests = observeRecoveryRequests(page);
  await page.goto(enrollLink);
  const { secret: newSecret } = await enroll(page);
  await page.getByLabel('New authenticator code').fill(authenticator.generate(newSecret));
  const confirming = postResponse(page, 'confirm');
  await page.getByTestId('recovery-confirm').click();
  expect((await confirming).status()).toBe(200);
  await expect(page.getByTestId('recovery-result').getByRole('listitem')).toHaveCount(10);
  expect(requests).toEqual([`POST ${API}/enroll`, `POST ${API}/confirm`]);
});

test('server expiry removes pending material and preserves the original factors', async ({ page }) => {
  const { user, credential } = await createAccount();
  await openFromHome(page);
  await start(page, user.email, credential);
  const pending = await enroll(page);
  await db.adminRecoverySession.updateMany({ where: { userId: user.id }, data: { pendingUntil: new Date() } });
  await page.getByLabel('New authenticator code').fill(authenticator.generate(pending.secret));
  const { response, payload } = await readRecoveryPost(page, 'confirm', page.getByTestId('recovery-confirm'));
  expect(response.status()).toBe(401);
  expect(payload).toMatchObject({ error: 'recovery_expired' });
  await expect(page.getByTestId('recovery-uri')).toHaveCount(0);
  await expect(page.getByLabel('New authenticator code')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Recovery authorization has expired' })).toBeFocused();
  const retained = await db.user.findUniqueOrThrow({ where: { id: user.id } });
  expect(retained.totpSecret === user.totpSecret && retained.passwordHash === user.passwordHash).toBe(true);
  await page.getByRole('button', { name: 'Use new recovery authorization' }).click();
  await expect(page.getByTestId('recovery-start')).toBeVisible();
});

test('a committed confirmation with a lost response is neither replayed nor retrieved', async ({ page }) => {
  test.setTimeout(45_000);
  const { user, credential } = await createAccount();
  await openFromHome(page);
  await start(page, user.email, credential);
  const { secret } = await enroll(page);
  const requests = observeRecoveryRequests(page);
  let serverStatus = 0;
  await page.route(`${API}/confirm`, async (route) => {
    const real = await route.fetch({ maxRetries: 0 });
    serverStatus = real.status();
    await route.abort('connectionreset');
  });
  await page.getByLabel('New authenticator code').fill(authenticator.generate(secret));
  await page.getByTestId('recovery-confirm').click();
  await expect(page.getByRole('heading', { name: 'Recovery result could not be confirmed' })).toBeFocused();
  expect(serverStatus).toBe(200);
  await expect(page.getByTestId('recovery-result')).toHaveCount(0);
  await expect(page.getByTestId('recovery-uri')).toHaveCount(0);
  await page.waitForTimeout(15_000);
  expect(requests).toEqual([`POST ${API}/confirm`]);
  await page.getByRole('link', { name: 'Return to sign in' }).click();
  await expect(page).toHaveURL(/\/admin-login$/);
});

test('owner fallback and accessible minimalist-flat recovery card at three sizes', async ({ page }, testInfo) => {
  const requests = observeRecoveryRequests(page);
  await openFromHome(page);
  const documentResponse = await page.reload();
  expect(documentResponse?.headers()).toMatchObject({
    'cache-control': expect.stringContaining('no-store'),
    'x-robots-tag': 'noindex, nofollow',
    'referrer-policy': 'no-referrer',
  });
  const measurements = [];
  for (const [width, height] of [[1920, 1080], [1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.keyboard.press('Tab');
    const method = page.getByLabel('Recovery method');
    await expect(method).toBeFocused();
    const report = await page.evaluate((source) => {
      const probe = (0, eval)(`${source}; densityProbe;`);
      const card = document.querySelector('.recovery-card')!;
      const control = document.querySelector('select')!;
      const style = getComputedStyle(card);
      const focus = getComputedStyle(control);
      return {
        density: probe({ type: 'card', density: 7, gutter: 16, gap: 16, pad: 16, main: 'main.lg-wrap' }),
        border: style.borderTopWidth,
        color: style.borderTopColor,
        radius: style.borderTopLeftRadius,
        shadow: style.boxShadow,
        accent: focus.outlineColor,
        focusWidth: focus.outlineWidth,
        cardWidth: card.getBoundingClientRect().width,
        controls: [...card.querySelectorAll('input, select, button, a')].map((el) => {
          const { width, height } = el.getBoundingClientRect();
          return Math.min(width, height);
        }),
      };
    }, probeSource);
    expect(report.density.verdict.pass).toBe(true);
    expect(report.density.overflowX).toBe(0);
    expect(report).toMatchObject({
      border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none',
      accent: 'rgb(180, 87, 0)', focusWidth: '2px',
    });
    expect(report.cardWidth).toBeLessThanOrEqual(520);
    if (width === 390) expect(Math.min(...report.controls)).toBeGreaterThanOrEqual(44);
    measurements.push({ width, height, ...report });
    await method.selectOption('NONE');
    await expect(page.getByText(/Contact the server owner/)).toBeVisible();
    await expect(page.getByTestId('recovery-start')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Continue setup' })).toHaveCount(0);
    await page.reload();
  }
  expect(requests).toEqual([]);
  await testInfo.attach('recovery-density.json', { body: JSON.stringify(measurements, null, 2), contentType: 'application/json' });
});
