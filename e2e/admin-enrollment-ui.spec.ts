import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import { authenticator } from 'otplib';
import { PrismaClient } from '@prisma/client';

const PASSWORD = 'e2e-enrollment-Passw0rd!';
const ENROLL = '/api/auth-admin/enroll';
const CONFIRM = '/api/auth-admin/enroll/confirm';
const db = new PrismaClient();

test.use({ trace: 'off', screenshot: 'off' });

test.afterAll(async () => {
  await db.$disconnect();
});

function provisionAdmin() {
  const email = `e2e-m3-t10-${randomUUID()}@example.test`;
  const output = execFileSync('node', ['scripts/create-admin.mjs'], {
    stdio: 'pipe',
    env: {
      ...process.env,
      ADMIN_SEED_EMAIL: email,
      ADMIN_SEED_PASSWORD: PASSWORD,
      ADMIN_SEED_NAME: 'Enrollment E2E',
      ADMIN_SEED_ROLE: 'ADMIN',
      ADMIN_SEED_TOTP_SECRET: '',
    },
  });
  const token = /#t=([A-Za-z0-9_-]{43})/.exec(String(output))?.[1];
  if (!token) throw new Error('Test administrator did not receive an enrollment link');
  return { email, token };
}

function securityState(email: string) {
  return db.user.findUniqueOrThrow({
    where: { email },
    select: {
      totpEnabled: true,
      passwordlessEnabled: true,
      totpLastStep: true,
      sessionVersion: true,
      totpPendingUntil: true,
    },
  });
}

function posted(page: Page, path: string) {
  return page.waitForResponse((response) =>
    new URL(response.url()).pathname === path && response.request().method() === 'POST',
  );
}

async function openInvite(page: Page, token: string) {
  await page.goto(`/admin-enroll#t=${token}`);
  await expect(page.getByRole('heading', { name: '绑定两步验证' })).toBeVisible();
  await expect.poll(() => new URL(page.url()).hash).toBe('');
}

async function fillCredentials(page: Page, email: string) {
  await page.getByLabel('邮箱', { exact: true }).fill(email);
  await page.getByLabel('初始密码', { exact: true }).fill(PASSWORD);
}

test('visible setup entry accepts an enrollment token and signs in with the next code', async ({ page }) => {
  test.setTimeout(100_000);
  const { email, token } = provisionAdmin();
  await page.goto('/en');
  const footerLink = page.getByTestId('footer-admin-login');
  await expect(footerLink).toHaveText('Administrator sign-in');
  const loadingLogin = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/admin-login' && response.request().resourceType() === 'document',
  );
  await footerLink.click();
  expect((await loadingLogin).status()).toBe(200);
  await expect(page).toHaveURL(/\/admin-login$/);
  const entry = page.getByRole('link', { name: 'First authenticator setup' });
  await expect(entry).toHaveAttribute('data-testid', 'login-enroll');
  const loadingEnroll = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/admin-enroll' && response.request().resourceType() === 'document',
  );
  await entry.click();
  expect((await loadingEnroll).status()).toBe(200);
  await expect(page).toHaveURL(/\/admin-enroll$/);
  const tokenInput = page.getByLabel('绑定令牌', { exact: true });
  await expect(tokenInput).toBeVisible();
  await expect(tokenInput).toBeEmpty();
  const continueSetup = page.getByRole('button', { name: '继续', exact: true });
  const before = await securityState(email);
  const noInvite = await page.request.post(ENROLL, {
    headers: { Origin: new URL(page.url()).origin },
    data: { email },
  });
  expect(noInvite.ok()).toBe(false);
  expect(await securityState(email)).toEqual(before);

  await fillCredentials(page, email);
  await continueSetup.click();
  await expect(tokenInput).toBeFocused();
  expect(await securityState(email)).toEqual(before);

  await tokenInput.fill('A'.repeat(43));
  const invalidToken = posted(page, ENROLL);
  await continueSetup.click();
  expect((await invalidToken).status()).toBe(401);
  await expect(page.getByRole('main').getByRole('alert')).toContainText('绑定令牌无效或已过期');
  expect(await securityState(email)).toEqual(before);

  await tokenInput.fill(token);
  await page.getByLabel('初始密码', { exact: true }).fill(PASSWORD);
  const starting = posted(page, ENROLL);
  await continueSetup.click();
  const start = await starting;
  expect(start.status()).toBe(200);
  await expect(page).toHaveURL(/\/admin-enroll$/);
  await expect(page.getByRole('heading', { name: '扫码并确认' })).toBeFocused();
  const secret = new URL((await start.json()).otpauthUri).searchParams.get('secret');
  if (!secret) throw new Error('Enrollment did not return authenticator material');
  const pending = await securityState(email);
  expect(pending).toMatchObject({ totpEnabled: false, passwordlessEnabled: false });
  expect(pending.totpPendingUntil).toBeInstanceOf(Date);

  const input = page.getByLabel('6 位验证码');
  const confirm = page.getByRole('button', { name: '确认绑定' });
  const now = Date.now();
  const validWindow = [-30_000, 0, 30_000].map((offset) => authenticator.clone({ epoch: now + offset }).generate(secret));
  const wrongCode = ['000000', '111111', '222222', '333333'].find((code) => !validWindow.includes(code))!;
  await input.fill(wrongCode);
  const rejecting = posted(page, CONFIRM);
  await confirm.click();
  expect((await rejecting).status()).toBe(401);
  await expect(page.getByRole('main').getByRole('alert')).toHaveText('验证码不正确或已过期');
  expect(await securityState(email)).toEqual(pending);

  const enrolledCode = authenticator.generate(secret);
  await input.fill(enrolledCode);
  const confirming = posted(page, CONFIRM);
  await confirm.click();
  expect((await confirming).status()).toBe(200);
  await expect(page.getByRole('heading', { name: '保存恢复码' })).toBeFocused();
  await expect(page.getByRole('list', { name: '10 个恢复码' }).getByRole('listitem')).toHaveCount(10);
  await expect(page.getByRole('img', { name: /绑定用二维码/ })).toHaveCount(0);
  expect(await securityState(email)).toMatchObject({ totpEnabled: true, passwordlessEnabled: false, totpPendingUntil: null });

  const go = page.getByRole('link', { name: '去登录' });
  await page.getByLabel('我已保存恢复码').check();
  await expect(go).toHaveAttribute('aria-disabled', 'true');
  await expect(go).not.toHaveAttribute('aria-disabled', 'true', { timeout: 35_000 });
  await go.click();
  await expect(page).toHaveURL(/\/admin-login\?/);
  await page.goBack({ waitUntil: 'commit' });
  await expect(tokenInput).toBeEmpty();
  await expect(page.getByRole('list', { name: '10 个恢复码' })).toHaveCount(0);
  await page.getByRole('link', { name: '去登录' }).click();
  const signin = page.getByRole('button', { name: 'Sign in', exact: true });
  await expect(signin).toBeEnabled();
  await page.getByRole('button', { name: 'Password sign-in', exact: true }).click();
  await page.getByLabel('Account (email)').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  const loginCode = page.getByLabel('Authenticator code');
  await expect(loginCode).toBeEmpty();
  const freshCode = authenticator.generate(secret);
  expect(freshCode === enrolledCode).toBe(false);
  await loginCode.fill(freshCode);
  const loggingIn = posted(page, '/api/auth/callback/credentials');
  const dashboardRead = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/admin/stats' && response.request().method() === 'GET',
  );
  await signin.click();
  expect((await loggingIn).ok()).toBe(true);
  expect((await dashboardRead).status()).toBe(200);
  await expect(page).toHaveURL(/\/admin\/stats(?:\?|$)/);
  await expect(page.getByRole('heading', { name: '数据看板', exact: true })).toBeVisible();
  expect((await page.request.get('/api/admin/inquiries')).status()).toBe(200);
});

test('pagehide clears enrollment material and a late real response cannot reopen setup', async ({ page }) => {
  const { email, token } = provisionAdmin();
  await openInvite(page, token);
  const tokenInput = page.getByLabel('绑定令牌', { exact: true });
  expect((await tokenInput.inputValue()) === token).toBe(true);
  await fillCredentials(page, email);

  // Hold the real response at the browser boundary so the lifetime race is deterministic.
  let releaseResponse!: () => void;
  const released = new Promise<void>((resolve) => { releaseResponse = resolve; });
  let receivedResponse!: (status: number) => void;
  const received = new Promise<number>((resolve) => { receivedResponse = resolve; });
  await page.route(ENROLL, async (route) => {
    const response = await route.fetch();
    receivedResponse(response.status());
    await released;
    await route.fulfill({ response });
  });

  try {
    await page.getByRole('button', { name: '继续', exact: true }).click();
    expect(await received).toBe(200);
    for (const field of ['绑定令牌', '邮箱', '初始密码']) {
      expect(await page.getByLabel(field, { exact: true }).isEditable(), field).toBe(false);
    }
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })));
    await expect(tokenInput).toBeEmpty();
    await expect(page.getByLabel('初始密码')).toBeEmpty();
  } finally {
    releaseResponse();
    await page.unrouteAll({ behavior: 'wait' });
  }
  await expect(tokenInput).toBeEmpty();
  await expect(page.getByRole('img', { name: /绑定用二维码/ })).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});
