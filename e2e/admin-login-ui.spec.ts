import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { randomBytes } from 'node:crypto';
import { PrismaClient, type Role } from '@prisma/client';
import type { APIRequestContext, APIResponse, Browser, Page } from '@playwright/test';
import { authenticator } from 'otplib';
import { test, expect } from './fixtures';
import { BASE } from './base-url';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';
import { AccountDTOSchema } from '../src/lib/contracts/account';
import { StatsDTOSchema } from '../src/lib/contracts/ops';

test.use({ video: 'on' });

const PASSWORD = 'm3t6-login-Passw0rd!';
const DENSITY_PROBE_SOURCE = readFileSync(
  path.resolve(process.cwd(), 'docs/PackJoyU-开发文档/_run/density_probe.js'),
  'utf8',
);

const VIEWPORTS = [
  { label: '1920x1080', width: 1920, height: 1080 },
  { label: '1440x900', width: 1440, height: 900 },
  { label: '390x844', width: 390, height: 844 },
] as const;

type DensityVerdict = {
  D1: 'pass' | 'fail' | 'n/a';
  D2: 'pass' | 'fail' | 'n/a';
  D3: 'pass' | 'fail' | 'n/a';
  D4: 'pass' | 'fail' | 'n/a';
  D5: 'pass' | 'fail' | 'n/a';
  D6: 'pass' | 'fail' | 'n/a';
  overflow: 'pass' | 'fail';
  pass: boolean;
  note?: string;
};

type DensityReport = {
  contentFound: boolean;
  overflowX: number;
  fill: number;
  leftGap: number;
  rightGap: number;
  verdict: DensityVerdict;
};

function hasSessionSetCookie(response: APIResponse): boolean {
  return response
    .headersArray()
    .filter((header) => header.name.toLowerCase() === 'set-cookie')
    .some((header) => {
      const pair = header.value.split(';', 1)[0] ?? '';
      const eq = pair.indexOf('=');
      if (eq < 0) return false;
      const name = pair.slice(0, eq).trim();
      const value = pair.slice(eq + 1).trim();
      return ['authjs.session-token', '__Secure-authjs.session-token'].includes(name) && value.length > 0;
    });
}

function credentialFailureSignature(response: APIResponse) {
  const location = response.headers()['location'] ?? '';
  const parsed = location ? new URL(location, BASE) : null;
  return {
    status: response.status(),
    pathname: parsed?.pathname ?? '',
    error: parsed?.searchParams.get('error') ?? '',
    code: parsed?.searchParams.get('code') ?? '',
    hasSessionCookie: hasSessionSetCookie(response),
  };
}

async function runCardDensityProbe(page: Page): Promise<DensityReport> {
  return page.evaluate(
    ({ src, opts }) => {
      const fn = (0, eval)(`${src}; densityProbe;`) as (options: Record<string, unknown>) => DensityReport;
      return fn(opts);
    },
    {
      src: DENSITY_PROBE_SOURCE,
      opts: {
        type: 'card',
        density: 7,
        gutter: 16,
        gap: 16,
        pad: 16,
        main: 'main.lg-wrap',
      },
    },
  );
}

test.describe('M3-T6 唯一后台登录页、明确登录方式字段、E-09/E-95/E-96 与核心看板回跳', () => {
  let db: PrismaClient;
  const createdUserIds: string[] = [];

  test.beforeAll(() => {
    if (!process.env.DATABASE_URL || !process.env.ADMIN_TOTP_KEY) {
      throw new Error('M3-T6 E2E requires dedicated DATABASE_URL and ADMIN_TOTP_KEY');
    }
    db = new PrismaClient();
  });

  test.afterAll(async () => {
    if (db) {
      if (createdUserIds.length > 0) {
        await db.adminDeviceSession.deleteMany({ where: { userId: { in: createdUserIds } } }).catch(() => undefined);
        await db.auditLog.deleteMany({ where: { actorId: { in: createdUserIds } } }).catch(() => undefined);
        await db.user.deleteMany({ where: { id: { in: createdUserIds } } }).catch(() => undefined);
      }
      await db.$disconnect();
    }
  });

  async function seedLoginUser(options: {
    role?: Role;
    passwordlessEnabled?: boolean;
    withRecovery?: boolean;
  } = {}) {
    const secret = authenticator.generateSecret();
    const email = `m3t6-${randomBytes(8).toString('hex')}@example.test`;
    const plainRecovery = options.withRecovery ? randomBytes(5).toString('hex') : null;
    const recoveryCodes = plainRecovery ? [await hashSecret(plainRecovery)] : [];
    const user = await db.user.create({
      data: {
        email,
        name: 'M3-T6 Acceptance',
        role: options.role ?? 'ADMIN',
        passwordHash: await hashSecret(PASSWORD),
        totpEnabled: true,
        totpSecret: encrypt(secret),
        passwordlessEnabled: options.passwordlessEnabled ?? false,
        recoveryCodes,
      },
    });
    createdUserIds.push(user.id);
    return {
      user,
      email,
      secret,
      plainRecovery,
      code: () => authenticator.generate(secret),
    };
  }

  async function openCleanBrowserPage(
    browser: Browser,
    options: { width?: number; height?: number; hasTouch?: boolean; isMobile?: boolean } = {},
  ) {
    const context = await browser.newContext({
      baseURL: BASE,
      viewport: { width: options.width ?? 1440, height: options.height ?? 900 },
      hasTouch: options.hasTouch ?? false,
      isMobile: options.isMobile ?? false,
    });
    const page = await context.newPage();
    return { context, page };
  }

  test('验收 1/2/4：公开页脚 footer-admin-login 进入 /admin-login，totp 与 password 真实登录核验 cookie/GET account/rememberDevice 并落到真实 /admin/stats', async ({
    browser,
  }) => {
    test.setTimeout(120_000);
    const totpAdmin = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: true });
    const passwordAdmin = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: false });

    // 1. 访客从 /en 公开页脚可见控件点击进入 /admin-login，以默认 totp 模式（未勾选记住设备）登录并默认回跳 /admin/stats
    const first = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
    try {
      const { context, page } = first;
      const homeRes = await page.goto('/en');
      expect(homeRes?.status()).toBe(200);

      const footerLink = page.getByTestId('footer-admin-login');
      await footerLink.scrollIntoViewIfNeeded();
      await expect(footerLink).toBeVisible();
      await expect(footerLink).toHaveText('Administrator sign-in');
      await expect(footerLink).toHaveAttribute('href', '/admin-login');

      const loginDocPromise = page.waitForResponse(
        (res) => new URL(res.url()).pathname === '/admin-login' && res.request().resourceType() === 'document',
      );
      await footerLink.click();
      expect((await loginDocPromise).status()).toBe(200);
      await expect(page).toHaveURL(/\/admin-login$/);

      // E-09 说明可见，明确说明无密码模式为账号+验证器码，账号标识不是第二个独立因素
      const e09Note = page.getByTestId('login-e09-note');
      await expect(e09Note).toBeVisible();
      await expect(e09Note).toContainText('2FA');
      await expect(e09Note).toContainText('account identifier');
      await expect(e09Note).toContainText('not an independent second verification factor');

      // 默认 totp 模式：无密码输入框、无日常恢复码输入框、rememberDevice 未勾选
      await expect(page.getByTestId('login-mode-totp')).toHaveAttribute('aria-pressed', 'true');
      await expect(page.locator('input[name="password"]')).toHaveCount(0);
      await expect(page.locator('input[name="recoveryCode"]')).toHaveCount(0);
      await expect(page.getByTestId('login-remember-device')).not.toBeChecked();

      let csrfSeen = false;
      let postedForm: URLSearchParams | null = null;
      page.on('request', (req) => {
        const pathname = new URL(req.url()).pathname;
        if (req.method() === 'GET' && pathname === '/api/auth/csrf') csrfSeen = true;
        if (req.method() === 'POST' && pathname === '/api/auth/callback/credentials') {
          postedForm = new URLSearchParams(req.postData() ?? '');
        }
      });

      const accountResponsePromise = page.waitForResponse(
        (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/account',
      );
      const statsDocPromise = page.waitForResponse(
        (res) => new URL(res.url()).pathname === '/admin/stats' && res.request().resourceType() === 'document',
      );
      const statsApiPromise = page.waitForResponse(
        (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/stats',
      );

      await page.getByTestId('login-email').fill(totpAdmin.email);
      await page.getByTestId('login-totp').fill(totpAdmin.code());
      await page.getByTestId('login-submit').click();

      const accountRes = await accountResponsePromise;
      expect(accountRes.status()).toBe(200);
      const accountDto = AccountDTOSchema.parse(await accountRes.json());
      expect(accountDto.email).toBe(totpAdmin.email);
      expect(accountDto.currentDevice.remembered).toBe(false);
      expect(accountDto.currentDevice.absoluteExpiresAt).toBeNull();

      expect(csrfSeen).toBe(true);
      expect(postedForm).not.toBeNull();
      expect(postedForm!.get('email')).toBe(totpAdmin.email);
      expect(postedForm!.get('mode')).toBe('totp');
      expect(postedForm!.get('rememberDevice')).toBe('false');
      expect(postedForm!.get('csrfToken')?.length ?? 0).toBeGreaterThan(10);
      expect(postedForm!.has('password')).toBe(false);
      expect(postedForm!.has('recoveryCode')).toBe(false);

      const cookies = await context.cookies();
      expect(cookies.some((c) => /authjs\.session-token$/.test(c.name) && c.value.length > 0)).toBe(true);

      // 验收 4：空 callback 真实到达 /admin/stats（200 文档响应 + GET /api/admin/stats 200 + 核心看板可见）
      expect((await statsDocPromise).status()).toBe(200);
      const statsApiRes = await statsApiPromise;
      expect(statsApiRes.status()).toBe(200);
      const statsDto = StatsDTOSchema.parse(await statsApiRes.json());
      expect(statsDto.sources.length).toBeGreaterThan(0);

      await expect(page).toHaveURL(/\/admin\/stats$/);
      await expect(page.getByRole('heading', { level: 1, name: '数据看板' })).toBeVisible();
      await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
      await expect(page.getByTestId('stats-table')).toBeVisible();
    } finally {
      await first.context.close();
    }

    // 2. 访客从 /ru 页脚进入，验证默认 /admin 回跳同样归一到 /admin/stats，且 password 模式提交 password + rememberDevice=true
    const second = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
    try {
      const { context, page } = second;
      const ruRes = await page.goto('/ru');
      expect(ruRes?.status()).toBe(200);
      const ruFooterLink = page.getByTestId('footer-admin-login');
      await ruFooterLink.scrollIntoViewIfNeeded();
      await expect(ruFooterLink).toBeVisible();
      await expect(ruFooterLink).toHaveText('Вход для администратора');
      await ruFooterLink.click();
      await expect(page).toHaveURL(/\/admin-login$/);
      await expect(page.locator('html')).toHaveAttribute('lang', 'ru');

      // 访问 /admin 默认入口再跳回 /admin-login?callbackUrl=%2Fadmin，验证默认 /admin 回跳归一
      await page.goto('/admin');
      await expect(page).toHaveURL(/\/admin-login\?callbackUrl=%2Fadmin$/);
      await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/stats');

      await page.getByTestId('login-mode-password').click();
      const pwInput = page.getByTestId('login-password');
      await expect(pwInput).toBeVisible();
      await expect(pwInput).toHaveAttribute('name', 'password');
      await expect(pwInput).toHaveAttribute('type', 'password');

      await page.getByTestId('login-remember-device').check();
      await expect(page.getByTestId('login-remember-device')).toBeChecked();

      let pwdForm: URLSearchParams | null = null;
      page.on('request', (req) => {
        if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/auth/callback/credentials') {
          pwdForm = new URLSearchParams(req.postData() ?? '');
        }
      });

      const accountPromise = page.waitForResponse(
        (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/account',
      );
      const statsApiPromise = page.waitForResponse(
        (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/stats',
      );

      await page.getByTestId('login-email').fill(passwordAdmin.email);
      await pwInput.fill(PASSWORD);
      await page.getByTestId('login-totp').fill(passwordAdmin.code());
      await page.getByTestId('login-submit').click();

      const accountRes = await accountPromise;
      expect(accountRes.status()).toBe(200);
      const accountDto = AccountDTOSchema.parse(await accountRes.json());
      expect(accountDto.currentDevice.remembered).toBe(true);
      expect(accountDto.currentDevice.absoluteExpiresAt).not.toBeNull();

      expect(pwdForm).not.toBeNull();
      expect(pwdForm!.get('mode')).toBe('password');
      expect(pwdForm!.get('password')).toBe(PASSWORD);
      expect(pwdForm!.get('rememberDevice')).toBe('true');
      expect(pwdForm!.has('recoveryCode')).toBe(false);

      expect((await statsApiPromise).status()).toBe(200);
      await expect(page).toHaveURL(/\/admin\/stats$/);
      await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
      expect((await context.cookies()).some((c) => /authjs\.session-token$/.test(c.name))).toBe(true);
    } finally {
      await second.context.close();
    }
  });

  test('验收 2/3：E-95 缺省/非法 rememberDevice、E-96 四类负例直送同一通用失败与零设备差异、非站内与无角色权限回跳不采用', async ({
    browser,
    playwright,
  }) => {
    test.setTimeout(120_000);
    const omittedRememberUser = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: true });
    const standardUser = await seedLoginUser({
      role: 'ADMIN',
      passwordlessEnabled: false,
      withRecovery: true,
    });
    const editorUser = await seedLoginUser({ role: 'EDITOR', passwordlessEnabled: true });

    const contexts: APIRequestContext[] = [];
    async function newReq() {
      const ctx = await playwright.request.newContext({ baseURL: BASE });
      contexts.push(ctx);
      return ctx;
    }

    async function postCredentialsRaw(fields: Record<string, string>) {
      const req = await newReq();
      const csrfRes = await req.get('/api/auth/csrf');
      expect(csrfRes.status()).toBe(200);
      const { csrfToken } = (await csrfRes.json()) as { csrfToken: string };
      const response = await req.post('/api/auth/callback/credentials', {
        maxRedirects: 0,
        headers: { Origin: BASE },
        form: {
          csrfToken,
          callbackUrl: `${BASE}/admin`,
          ...fields,
        },
      });
      return { req, response };
    }

    try {
      // 1. E-95：缺省 rememberDevice 的真实表单请求 -> remembered=false；非法值 -> 拒绝且不签 session、无设备行
      const omitted = await postCredentialsRaw({
        email: omittedRememberUser.email,
        totp: omittedRememberUser.code(),
        mode: 'totp',
      });
      expect(omitted.response.status()).toBe(302);
      expect(hasSessionSetCookie(omitted.response)).toBe(true);
      const omittedAccountRes = await omitted.req.get('/api/admin/account');
      expect(omittedAccountRes.status()).toBe(200);
      const omittedAccount = AccountDTOSchema.parse(await omittedAccountRes.json());
      expect(omittedAccount.currentDevice.remembered).toBe(false);
      expect(omittedAccount.currentDevice.absoluteExpiresAt).toBeNull();

      for (const badRemember of ['1', 'yes']) {
        const badRes = await postCredentialsRaw({
          email: standardUser.email,
          password: PASSWORD,
          totp: standardUser.code(),
          mode: 'password',
          rememberDevice: badRemember,
        });
        expect(credentialFailureSignature(badRes.response)).toEqual({
          status: 302,
          pathname: '/admin-login',
          error: 'CredentialsSignin',
          code: 'credentials',
          hasSessionCookie: false,
        });
      }
      expect(await db.adminDeviceSession.count({ where: { userId: standardUser.user.id } })).toBe(0);

      // 2. E-96：不存在账号、未知 mode、未开启 totp 账号、非空 recoveryCode 直送 Credentials -> 同一通用失败、无新增设备、无恢复码核销
      const missingEmail = `missing-${randomBytes(6).toString('hex')}@example.test`;
      const missingAttempt = await postCredentialsRaw({
        email: missingEmail,
        password: PASSWORD,
        totp: '000000',
        mode: 'password',
      });
      const baseline = credentialFailureSignature(missingAttempt.response);
      expect(baseline).toEqual({
        status: 302,
        pathname: '/admin-login',
        error: 'CredentialsSignin',
        code: 'credentials',
        hasSessionCookie: false,
      });

      const unknownModeAttempt = await postCredentialsRaw({
        email: standardUser.email,
        password: PASSWORD,
        totp: standardUser.code(),
        mode: 'magic',
      });
      expect(credentialFailureSignature(unknownModeAttempt.response)).toEqual(baseline);

      const unenabledTotpAttempt = await postCredentialsRaw({
        email: standardUser.email,
        totp: standardUser.code(),
        mode: 'totp',
      });
      expect(credentialFailureSignature(unenabledTotpAttempt.response)).toEqual(baseline);

      const recoveryAttempt = await postCredentialsRaw({
        email: standardUser.email,
        password: PASSWORD,
        recoveryCode: standardUser.plainRecovery!,
        mode: 'password',
      });
      expect(credentialFailureSignature(recoveryAttempt.response)).toEqual(baseline);

      const refreshedStandard = await db.user.findUniqueOrThrow({ where: { id: standardUser.user.id } });
      expect(await db.adminDeviceSession.count({ where: { userId: standardUser.user.id } })).toBe(0);
      expect(refreshedStandard.recoveryCodes).toHaveLength(1);
      expect(refreshedStandard.totpLastStep).toBeNull();

      // 3. E-96：非站内回跳与无当前角色权限回跳（EDITOR -> /admin/inquiries）均不采用，安全落到 /admin/stats（200）
      const editorSession = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
      try {
        const { page } = editorSession;
        await page.goto('/admin-login?callbackUrl=https%3A%2F%2Fevil.example%2Fphish');
        await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/stats');

        await page.goto('/admin-login?callbackUrl=%2Fadmin%2Finquiries');
        await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/inquiries');

        const statsDocPromise = page.waitForResponse(
          (res) => new URL(res.url()).pathname === '/admin/stats' && res.request().resourceType() === 'document',
        );
        const statsApiPromise = page.waitForResponse(
          (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/stats',
        );

        await page.getByTestId('login-email').fill(editorUser.email);
        await page.getByTestId('login-totp').fill(editorUser.code());
        await page.getByTestId('login-submit').click();

        expect((await statsDocPromise).status()).toBe(200);
        const editorStatsRes = await statsApiPromise;
        expect(editorStatsRes.status()).toBe(200);
        const editorStatsDto = StatsDTOSchema.parse(await editorStatsRes.json());
        expect(editorStatsDto.sources).toHaveLength(7);
        await expect(page).toHaveURL(/\/admin\/stats$/);
        await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
      } finally {
        await editorSession.context.close();
      }
    } finally {
      await Promise.all(contexts.map((ctx) => ctx.dispose()));
    }
  });

  test('验收 3：1920x1080 / 1440x900 / 390x844 minimalist-flat 计算样式、card 密度 D1-D6/overflow、键盘焦点与 44px 触屏目标', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const reports: Array<Record<string, unknown>> = [];

    for (const vp of VIEWPORTS) {
      const mobile = vp.width < 768;
      const session = await openCleanBrowserPage(browser, {
        width: vp.width,
        height: vp.height,
        hasTouch: mobile,
        isMobile: mobile,
      });
      try {
        const { page } = session;
        await page.goto('/en');
        const footerLink = page.getByTestId('footer-admin-login');
        await footerLink.scrollIntoViewIfNeeded();
        await footerLink.click();
        await expect(page).toHaveURL(/\/admin-login$/);

        const probe = await runCardDensityProbe(page);
        expect(probe.contentFound, `${vp.label} contentFound`).toBe(true);
        expect(probe.overflowX, `${vp.label} overflowX`).toBe(0);
        expect(probe.verdict.overflow, `${vp.label} verdict.overflow`).toBe('pass');
        expect(probe.verdict.D3, `${vp.label} verdict.D3`).toBe('pass');
        expect(probe.verdict.pass, `${vp.label} verdict.pass`).toBe(true);

        if (!mobile) {
          expect(probe.verdict.D1, `${vp.label} D1`).toBe('pass');
          expect(probe.verdict.D2, `${vp.label} card D2`).toBe('n/a');
          expect(probe.verdict.D3, `${vp.label} D3`).toBe('pass');
          expect(probe.verdict.D4, `${vp.label} D4`).toBe('pass');
          expect(probe.verdict.D5, `${vp.label} D5`).toBe('pass');
          expect(probe.verdict.D6, `${vp.label} card D6`).toBe('n/a');
        } else {
          for (const key of ['D1', 'D2', 'D4', 'D5', 'D6'] as const) {
            expect(probe.verdict[key], `${vp.label} mobile ${key}`).toBe('n/a');
          }
        }

        // 切到 password 模式以同时测量密码框与显隐按钮的几何尺寸和计算样式
        await page.getByTestId('login-mode-password').click();
        await expect(page.getByTestId('login-password')).toBeVisible();

        const styles = await page.evaluate(() => {
          const cs = (el: Element) => getComputedStyle(el);
          const boxOf = (selector: string) => {
            const el = document.querySelector(selector);
            if (!el) throw new Error(`missing ${selector}`);
            const s = cs(el);
            const r = el.getBoundingClientRect();
            return {
              borders: [s.borderTopWidth, s.borderRightWidth, s.borderBottomWidth, s.borderLeftWidth],
              borderColor: s.borderTopColor,
              radii: [s.borderTopLeftRadius, s.borderTopRightRadius, s.borderBottomRightRadius, s.borderBottomLeftRadius],
              shadow: s.boxShadow,
              bgImage: s.backgroundImage,
              pad: [s.paddingTop, s.paddingRight, s.paddingBottom, s.paddingLeft],
              w: Math.round(r.width * 100) / 100,
              h: Math.round(r.height * 100) / 100,
            };
          };
          const rootAccent = cs(document.documentElement).getPropertyValue('--pj-accent').trim();
          const indicator = cs(document.querySelector('.lg-mode-btn[aria-pressed="true"] .lg-mode-indicator')!);
          const title = cs(document.querySelector('.lg-title')!);
          const labelsMatch = ['admin-login-email', 'admin-login-password', 'admin-login-totp', 'admin-login-remember']
            .every((id) => Boolean(document.querySelector(`label[for="${id}"]`) && document.getElementById(id)));
          return {
            rootAccent,
            activeIndicatorBg: indicator.backgroundColor,
            titleFont: { size: title.fontSize, line: title.lineHeight, weight: title.fontWeight },
            labelsMatch,
            overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            card: boxOf('[data-testid="login-card"]'),
            modeTotp: boxOf('[data-testid="login-mode-totp"]'),
            modePassword: boxOf('[data-testid="login-mode-password"]'),
            emailInput: boxOf('[data-testid="login-email"]'),
            passwordInput: boxOf('[data-testid="login-password"]'),
            passwordToggle: boxOf('[data-testid="login-password-toggle"]'),
            totpInput: boxOf('[data-testid="login-totp"]'),
            rememberLabel: boxOf('[data-testid="login-remember-label"]'),
            submitBtn: boxOf('[data-testid="login-submit"]'),
            enrollLink: boxOf('[data-testid="login-enroll"]'),
            recoveryLink: boxOf('[data-testid="login-recovery"]'),
          };
        });

        expect(styles.rootAccent).toBe('#b45700');
        expect(styles.activeIndicatorBg).toBe('rgb(180, 87, 0)');
        expect(styles.titleFont).toEqual({ size: '28px', line: '32px', weight: '700' });
        expect(styles.labelsMatch).toBe(true);
        expect(styles.overflowX).toBe(0);
        expect(styles.card.pad).toEqual(['16px', '16px', '16px', '16px']);
        expect(styles.card.w).toBeLessThanOrEqual(520);

        for (const [name, box] of [
          ['card', styles.card],
          ['modeTotp', styles.modeTotp],
          ['modePassword', styles.modePassword],
          ['emailInput', styles.emailInput],
          ['passwordInput', styles.passwordInput],
          ['passwordToggle', styles.passwordToggle],
          ['totpInput', styles.totpInput],
          ['rememberLabel', styles.rememberLabel],
          ['submitBtn', styles.submitBtn],
          ['enrollLink', styles.enrollLink],
          ['recoveryLink', styles.recoveryLink],
        ] as const) {
          expect(box.borders, `${vp.label} ${name} 2px border`).toEqual(['2px', '2px', '2px', '2px']);
          expect(box.borderColor, `${vp.label} ${name} black border`).toBe('rgb(0, 0, 0)');
          expect(box.radii, `${vp.label} ${name} 0px radius`).toEqual(['0px', '0px', '0px', '0px']);
          expect(box.shadow, `${vp.label} ${name} no shadow`).toBe('none');
          expect(box.bgImage, `${vp.label} ${name} no gradient`).toBe('none');
        }

        const minControlHeight = mobile ? 44 : 36;
        for (const [name, box] of [
          ['modeTotp', styles.modeTotp],
          ['modePassword', styles.modePassword],
          ['emailInput', styles.emailInput],
          ['passwordInput', styles.passwordInput],
          ['passwordToggle', styles.passwordToggle],
          ['totpInput', styles.totpInput],
          ['rememberLabel', styles.rememberLabel],
          ['submitBtn', styles.submitBtn],
          ['enrollLink', styles.enrollLink],
          ['recoveryLink', styles.recoveryLink],
        ] as const) {
          expect(box.h, `${vp.label} ${name} height`).toBeGreaterThanOrEqual(minControlHeight);
          if (mobile) {
            expect(box.w, `${vp.label} ${name} touch width`).toBeGreaterThanOrEqual(44);
          }
        }

        // 键盘 Tab 可达与焦点环计算样式校验（白底控件为 #b45700，黑底激活控件为白色）
        await page.keyboard.press('Tab');
        await expect(page.getByTestId('login-mode-totp')).toBeFocused();
        const focusStyle = await page.getByTestId('login-mode-totp').evaluate((el) => {
          const s = getComputedStyle(el);
          return { width: s.outlineWidth, color: s.outlineColor, offset: s.outlineOffset };
        });
        expect(focusStyle).toEqual({ width: '2px', color: 'rgb(180, 87, 0)', offset: '2px' });

        await page.keyboard.press('Tab');
        await expect(page.getByTestId('login-mode-password')).toBeFocused();
        const inverseFocusStyle = await page.getByTestId('login-mode-password').evaluate((el) => {
          const s = getComputedStyle(el);
          return { width: s.outlineWidth, color: s.outlineColor, offset: s.outlineOffset };
        });
        expect(inverseFocusStyle).toEqual({ width: '2px', color: 'rgb(255, 255, 255)', offset: '2px' });

        // 切回默认 totp 模式拍存档快照
        await page.getByTestId('login-mode-totp').click();
        const shotPath = testInfo.outputPath(`admin-login-${vp.label}.png`);
        await page.screenshot({ path: shotPath, fullPage: false });
        expect(existsSync(shotPath)).toBe(true);
        await testInfo.attach(`admin-login-${vp.label}`, { path: shotPath, contentType: 'image/png' });

        reports.push({ viewport: vp.label, mobile, probe, styles });
      } finally {
        await session.context.close();
      }
    }

    await testInfo.attach('admin-login-density-and-styles.json', {
      body: Buffer.from(JSON.stringify(reports, null, 2), 'utf8'),
      contentType: 'application/json',
    });
  });
});
