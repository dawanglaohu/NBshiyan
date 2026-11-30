import { execFileSync } from 'node:child_process';
import { authenticator } from 'otplib';
import { test, expect } from './fixtures';
import { BASE } from './base-url';
import { E2E_TOTP } from './shared-admin';

// 自定义 /admin-login 基础回归（保留在 A3 main 段，仅发 1 次真实 Credentials POST，不越单 IP 登录预算）。
const PASSWORD = 'e2e-login-Passw0rd!';

function seedAccount(email: string, withTotp: boolean) {
  const env = {
    ...process.env,
    ADMIN_SEED_EMAIL: email,
    ADMIN_SEED_PASSWORD: PASSWORD,
    ADMIN_SEED_NAME: 'E2E login',
    ADMIN_SEED_ROLE: 'ADMIN',
    ADMIN_SEED_TOTP_SECRET: withTotp ? E2E_TOTP : '',
  };
  try {
    execFileSync('node', ['scripts/create-admin.mjs'], { stdio: 'pipe', env });
  } catch (error) {
    const stderr = String((error as { stderr?: Buffer }).stderr ?? '');
    throw new Error(stderr.includes('已存在') ? 'account exists' : 'create-admin failed');
  }
}

test('未登录打开登录页得到 200 且无重定向，密码显隐切换与本地空字段拦截不发请求', async ({ page }) => {
  test.setTimeout(90_000);
  const response = await page.goto('/admin-login');
  expect(response?.status()).toBe(200);
  expect(response?.request().redirectedFrom()).toBeNull();
  const headers = response?.headers() ?? {};
  expect(headers['cache-control'] ?? '').toContain('no-store');
  expect(headers['x-robots-tag'] ?? '').toContain('noindex');
  expect(headers['referrer-policy']).toBe('no-referrer');

  // 默认 totp 模式不含密码输入框，日常登录不含 recoveryCode 输入框
  await expect(page.locator('input[name="password"]')).toHaveCount(0);
  await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);

  await page.getByTestId('login-mode-password').click();
  const passwordInput = page.getByTestId('login-password');
  await expect(passwordInput).toHaveAttribute('type', 'password');

  const toggle = page.getByTestId('login-password-toggle');
  await expect(toggle).toBeVisible();
  await expect(toggle).not.toHaveAttribute('aria-pressed');
  await expect(toggle.locator('svg')).toHaveAttribute('aria-hidden', 'true');
  await toggle.click();
  await expect(passwordInput).toHaveAttribute('type', 'text');
  await toggle.click();
  await expect(passwordInput).toHaveAttribute('type', 'password');

  let credentialPosts = 0;
  page.on('request', (req) => {
    if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/auth/callback/credentials') {
      credentialPosts += 1;
    }
  });
  await passwordInput.fill('kept-secret');
  await page.getByTestId('login-email').fill('');
  await page.getByTestId('login-totp').fill('123456');
  await page.getByTestId('login-submit').click();
  await expect(page.getByTestId('login-email')).toHaveAttribute('aria-invalid', 'true');
  await expect(passwordInput).toHaveValue('kept-secret');
  expect(credentialPosts).toBe(0);
});

test('开了两步验证的 ADMIN 从 /api/auth/signin 同源绝对地址回到 /admin/settings', async ({ page }) => {
  test.setTimeout(90_000);
  const email = `e2e-login-totp-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.test`;
  seedAccount(email, true);

  const models = await page.request.get('/admin/models?x=1', { maxRedirects: 0 });
  expect([303, 307]).toContain(models.status());
  const modelsLocation = models.headers()['location'] ?? '';
  expect(new URL(modelsLocation, BASE).pathname).toBe('/admin-login');
  expect(modelsLocation).toContain('callbackUrl=%2Fadmin%2Fmodels%3Fx%3D1');

  const settings = await page.request.get('/admin/settings', { maxRedirects: 0 });
  expect([303, 307]).toContain(settings.status());
  const settingsLocation = settings.headers()['location'] ?? '';
  expect(new URL(settingsLocation, BASE).pathname).toBe('/admin-login');
  expect(settingsLocation).toContain('callbackUrl=%2Fadmin%2Fsettings');

  await page.goto(`/api/auth/signin?callbackUrl=${encodeURIComponent(`${BASE}/admin/settings`)}`);
  await expect(page).toHaveURL(/\/admin-login/);
  await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/settings');
  await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);

  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(authenticator.generate(E2E_TOTP));

  const pending = page.waitForResponse(
    (item) => item.url().includes('/admin/settings') && item.request().resourceType() === 'document',
  );
  await page.getByTestId('login-submit').click();
  expect((await pending).status()).toBe(200);
  await expect(page).toHaveURL(/\/admin\/settings/);
  await expect(page.getByRole('heading', { level: 1, name: '公司介绍（/about 页）' })).toBeVisible();
});

test('提交失败时清空密码与验证码并重置密码遮罩，浏览器拦截不计服务端登录额度', async ({ page }) => {
  test.setTimeout(90_000);
  let intercepted = 0;
  await page.route('**/api/auth/callback/credentials**', async (route) => {
    intercepted += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ url: `${BASE}/admin-login?error=CredentialsSignin&code=credentials` }),
    });
  });

  await page.goto('/admin-login');
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill('ada@example.test');
  await page.getByTestId('login-password').fill('kept-secret');
  await page.getByTestId('login-password-toggle').click();
  await expect(page.getByTestId('login-password')).toHaveAttribute('type', 'text');
  await page.getByTestId('login-totp').fill('123456');
  await page.getByTestId('login-submit').click();

  await expect(page.getByTestId('login-email')).toHaveValue('ada@example.test');
  await expect(page.getByTestId('login-password')).toHaveValue('');
  await expect(page.getByTestId('login-password')).toHaveAttribute('type', 'password');
  await expect(page.getByTestId('login-totp')).toHaveValue('');
  const alert = page.locator('#admin-login-alert');
  await expect(alert).toHaveAttribute('role', 'alert');
  await expect(alert).toContainText('Sign-in failed. Check your details and try again.');
  expect(intercepted).toBe(1);
});
