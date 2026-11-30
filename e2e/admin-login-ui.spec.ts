import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { randomBytes } from 'node:crypto';
import { PrismaClient, type Role } from '@prisma/client';
import type { APIRequestContext, APIResponse, Browser, BrowserContext, Page, Response } from '@playwright/test';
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

/**
 * 读取页面真实触发的接口 JSON；当页面在拿到 200 后立刻触发整页跳转（如 window.location.assign）
 * 导致 CDP 回收旧文档响应体时，使用同一已登录浏览器上下文的真实 cookie 重放同一 URL 读取。
 */
async function readResponseJson(response: Response, context: BrowserContext): Promise<unknown> {
  try {
    return await response.json();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (!/No (resource|data) found|navigated away/i.test(message)) throw error;
    const replay = await context.request.get(response.url());
    expect(replay.status()).toBe(200);
    return replay.json();
  }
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
  }, testInfo) => {
    test.setTimeout(120_000);
    const totpAdmin = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: true });
    const passwordAdmin = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: false });
    const flowEvidence: Record<string, unknown> = {};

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
      const accountDto = AccountDTOSchema.parse(await readResponseJson(accountRes, context));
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
      const statsDto = StatsDTOSchema.parse(await readResponseJson(statsApiRes, context));
      expect(statsDto.sources.length).toBeGreaterThan(0);

      await expect(page).toHaveURL(/\/admin\/stats$/);
      await expect(page.getByRole('heading', { level: 1, name: '数据看板' })).toBeVisible();
      await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
      await expect(page.getByTestId('stats-table')).toBeVisible();

      flowEvidence.totpFlow = {
        entry: 'en footer-admin-login -> /admin-login',
        csrfSeen,
        postedFields: {
          mode: postedForm!.get('mode'),
          rememberDevice: postedForm!.get('rememberDevice'),
          hasPassword: postedForm!.has('password'),
          hasRecoveryCode: postedForm!.has('recoveryCode'),
        },
        hasSessionCookie: cookies.some((c) => /authjs\.session-token$/.test(c.name) && c.value.length > 0),
        account: {
          status: accountRes.status(),
          role: accountDto.role,
          remembered: accountDto.currentDevice.remembered,
          absoluteExpiresAt: accountDto.currentDevice.absoluteExpiresAt,
        },
        stats: {
          status: statsApiRes.status(),
          sourcesCount: statsDto.sources.length,
          finalPathname: new URL(page.url()).pathname,
          dashboardVisible: true,
        },
      };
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
      // R3：俄语版本同样不含 /admin-recovery 链接，展示不可交互恢复说明并保留首次绑定入口
      await expect(page.locator('a[href="/admin-recovery"]')).toHaveCount(0);
      await expect(page.getByTestId('login-recovery')).toHaveCount(0);
      await expect(page.getByTestId('login-enroll')).toHaveAttribute('href', '/admin-enroll');
      await expect(page.getByTestId('login-recovery-note')).toContainText('Самостоятельное восстановление');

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
      const accountDto = AccountDTOSchema.parse(await readResponseJson(accountRes, context));
      expect(accountDto.currentDevice.remembered).toBe(true);
      expect(accountDto.currentDevice.absoluteExpiresAt).not.toBeNull();

      expect(pwdForm).not.toBeNull();
      expect(pwdForm!.get('mode')).toBe('password');
      expect(pwdForm!.get('password')).toBe(PASSWORD);
      expect(pwdForm!.get('rememberDevice')).toBe('true');
      expect(pwdForm!.has('recoveryCode')).toBe(false);

      const pwdStatsRes = await statsApiPromise;
      expect(pwdStatsRes.status()).toBe(200);
      const pwdStatsDto = StatsDTOSchema.parse(await readResponseJson(pwdStatsRes, context));
      expect(pwdStatsDto.sources.length).toBeGreaterThan(0);
      await expect(page).toHaveURL(/\/admin\/stats$/);
      await expect(page.getByRole('heading', { level: 1, name: '数据看板' })).toBeVisible();
      await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
      const hasPwdCookie = (await context.cookies()).some((c) => /authjs\.session-token$/.test(c.name) && c.value.length > 0);
      expect(hasPwdCookie).toBe(true);

      flowEvidence.passwordFlow = {
        entry: 'ru footer-admin-login -> /admin -> /admin-login?callbackUrl=%2Fadmin',
        ruRecoveryNoteVisible: true,
        postedFields: {
          mode: pwdForm!.get('mode'),
          hasPassword: (pwdForm!.get('password')?.length ?? 0) > 0,
          rememberDevice: pwdForm!.get('rememberDevice'),
          hasRecoveryCode: pwdForm!.has('recoveryCode'),
        },
        hasSessionCookie: hasPwdCookie,
        account: {
          status: accountRes.status(),
          role: accountDto.role,
          remembered: accountDto.currentDevice.remembered,
          hasAbsoluteExpiresAt: accountDto.currentDevice.absoluteExpiresAt !== null,
        },
        stats: {
          status: pwdStatsRes.status(),
          sourcesCount: pwdStatsDto.sources.length,
          finalPathname: new URL(page.url()).pathname,
          dashboardVisible: true,
        },
      };
    } finally {
      await second.context.close();
    }

    await testInfo.attach('admin-login-flow-evidence.json', {
      body: Buffer.from(JSON.stringify(flowEvidence, null, 2), 'utf8'),
      contentType: 'application/json',
    });
  });

  test('验收 2/3：E-95 缺省/空白/非法 rememberDevice、E-96 四类负例直送同一通用失败与零设备差异、未上线与角色权限回跳实测', async ({
    browser,
    playwright,
  }, testInfo) => {
    test.setTimeout(180_000);
    const omittedRememberUser = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: true });
    const legacyDefaultUser = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: false });
    const totpRejectTarget = await seedLoginUser({ role: 'ADMIN', passwordlessEnabled: true });
    const standardUser = await seedLoginUser({
      role: 'ADMIN',
      passwordlessEnabled: false,
      withRecovery: true,
    });
    const editorAccountUser = await seedLoginUser({ role: 'EDITOR', passwordlessEnabled: true });
    const salesChatUser = await seedLoginUser({ role: 'SALES', passwordlessEnabled: true });
    const editorDeniedUser = await seedLoginUser({ role: 'EDITOR', passwordlessEnabled: true });
    const editorAllowedUser = await seedLoginUser({ role: 'EDITOR', passwordlessEnabled: true });
    const salesAllowedUser = await seedLoginUser({ role: 'SALES', passwordlessEnabled: true });
    const r1r2Evidence: Record<string, unknown> = {};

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
      // 1. E-95 & R1：缺省 rememberDevice 与旧默认表单空白字段 -> remembered=false；显式 password/totp 模式传空串/纯空白/非法值 -> 拒绝且不签 session、无设备行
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

      // R1：旧默认表单（mode='', rememberDevice='', recoveryCode=''）保持兼容并按普通 2h 设备签发
      const legacyDefault = await postCredentialsRaw({
        email: legacyDefaultUser.email,
        password: PASSWORD,
        totp: legacyDefaultUser.code(),
        mode: '',
        rememberDevice: '',
        recoveryCode: '',
      });
      expect(legacyDefault.response.status()).toBe(302);
      expect(hasSessionSetCookie(legacyDefault.response)).toBe(true);
      const legacyAccountRes = await legacyDefault.req.get('/api/admin/account');
      expect(legacyAccountRes.status()).toBe(200);
      const legacyAccount = AccountDTOSchema.parse(await legacyAccountRes.json());
      expect(legacyAccount.currentDevice.remembered).toBe(false);
      expect(legacyAccount.currentDevice.absoluteExpiresAt).toBeNull();
      const legacyDevices = await db.adminDeviceSession.findMany({ where: { userId: legacyDefaultUser.user.id } });
      expect(legacyDevices).toHaveLength(1);
      expect(legacyDevices[0]?.remembered).toBe(false);

      // R1：显式 password/totp 模式拒绝空串、纯空白及任意非法 rememberDevice
      const rejectedRememberCases: Array<{ mode: string; rememberDevice: string; signature: ReturnType<typeof credentialFailureSignature> }> = [];
      for (const badRemember of ['', '   ', '1', 'yes']) {
        const badPwd = await postCredentialsRaw({
          email: standardUser.email,
          password: PASSWORD,
          totp: standardUser.code(),
          mode: 'password',
          rememberDevice: badRemember,
        });
        const pwdSig = credentialFailureSignature(badPwd.response);
        expect(pwdSig).toEqual({
          status: 302,
          pathname: '/admin-login',
          error: 'CredentialsSignin',
          code: 'credentials',
          hasSessionCookie: false,
        });
        rejectedRememberCases.push({ mode: 'password', rememberDevice: badRemember, signature: pwdSig });

        const badTotp = await postCredentialsRaw({
          email: totpRejectTarget.email,
          totp: totpRejectTarget.code(),
          mode: 'totp',
          rememberDevice: badRemember,
        });
        const totpSig = credentialFailureSignature(badTotp.response);
        expect(totpSig).toEqual({
          status: 302,
          pathname: '/admin-login',
          error: 'CredentialsSignin',
          code: 'credentials',
          hasSessionCookie: false,
        });
        rejectedRememberCases.push({ mode: 'totp', rememberDevice: badRemember, signature: totpSig });
      }
      expect(await db.adminDeviceSession.count({ where: { userId: standardUser.user.id } })).toBe(0);
      expect(await db.adminDeviceSession.count({ where: { userId: totpRejectTarget.user.id } })).toBe(0);
      r1r2Evidence.r1 = {
        omittedRemembered: omittedAccount.currentDevice.remembered,
        omittedAbsoluteExpiresAt: omittedAccount.currentDevice.absoluteExpiresAt,
        legacyDefaultRemembered: legacyAccount.currentDevice.remembered,
        legacyDefaultAbsoluteExpiresAt: legacyAccount.currentDevice.absoluteExpiresAt,
        legacyDefaultDeviceCount: legacyDevices.length,
        rejectedExplicitCasesCount: rejectedRememberCases.length,
        rejectedTargetDeviceCounts: { passwordTarget: 0, totpTarget: 0 },
      };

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

      // 3. R2 & E-96：实测未上线路由（EDITOR->/admin/account）、非站内与无权路由（EDITOR->/admin/inquiries）均回到可见看板，
      //    同时实测有权限的已上线深链接（EDITOR->/admin/specs/corrugated-boxes、SALES->/admin/inquiries?status=NEW）仍可达。
      const redirectResults: Array<Record<string, unknown>> = [];

      async function verifyFallbackToStats(
        label: string,
        account: Awaited<ReturnType<typeof seedLoginUser>>,
        requestedCallback: string,
        expectedCardCallback: string,
      ) {
        const session = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
        try {
          const { page } = session;
          await page.goto(`/admin-login?callbackUrl=${encodeURIComponent(requestedCallback)}`);
          await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', expectedCardCallback);

          const statsDocPromise = page.waitForResponse(
            (res) => new URL(res.url()).pathname === '/admin/stats' && res.request().resourceType() === 'document',
          );
          const statsApiPromise = page.waitForResponse(
            (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/stats',
          );

          await page.getByTestId('login-email').fill(account.email);
          await page.getByTestId('login-totp').fill(account.code());
          await page.getByTestId('login-submit').click();

          const docStatus = (await statsDocPromise).status();
          expect(docStatus).toBe(200);
          const statsRes = await statsApiPromise;
          expect(statsRes.status()).toBe(200);
          const statsDto = StatsDTOSchema.parse(await readResponseJson(statsRes, session.context));
          const expectedSources = account.user.role === 'EDITOR' ? 7 : account.user.role === 'SALES' ? 12 : 17;
          expect(statsDto.sources).toHaveLength(expectedSources);
          await expect(page).toHaveURL(/\/admin\/stats$/);
          await expect(page.getByRole('heading', { level: 1, name: '数据看板' })).toBeVisible();
          await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
          redirectResults.push({
            label,
            role: account.user.role,
            requestedCallback,
            cardCallback: expectedCardCallback,
            finalPath: new URL(page.url()).pathname,
            docStatus,
            statsApiStatus: statsRes.status(),
            statsSourcesCount: statsDto.sources.length,
          });
        } finally {
          await session.context.close();
        }
      }

      // 校验非站内地址在页面归一化即收口到 /admin/stats
      const externalCheck = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
      try {
        await externalCheck.page.goto('/admin-login?callbackUrl=https%3A%2F%2Fevil.example%2Fphish');
        await expect(externalCheck.page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/stats');
      } finally {
        await externalCheck.context.close();
      }

      await verifyFallbackToStats('EDITOR->/admin/account', editorAccountUser, '/admin/account', '/admin/stats');
      await verifyFallbackToStats('EDITOR->/admin/inquiries', editorDeniedUser, '/admin/inquiries', '/admin/inquiries');

      const salesChat = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
      try {
        const { page } = salesChat;
        await page.goto('/admin-login?callbackUrl=%2Fadmin%2Fchat');
        await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/chat');
        const inboxPromise = page.waitForResponse((res) => {
          const url = new URL(res.url());
          return res.request().method() === 'GET' && url.pathname === '/api/admin/chat/conversations' &&
            url.searchParams.get('limit') === '25';
        });
        await page.getByTestId('login-email').fill(salesChatUser.email);
        await page.getByTestId('login-totp').fill(salesChatUser.code());
        await page.getByTestId('login-submit').click();
        const inboxStatus = (await inboxPromise).status();
        expect(inboxStatus).toBe(200);
        await expect(page).toHaveURL(/\/admin\/chat$/);
        await expect(page.getByRole('heading', { level: 1, name: 'Human conversations' })).toBeVisible();
        redirectResults.push({
          label: 'SALES->/admin/chat', role: salesChatUser.user.role, requestedCallback: '/admin/chat',
          cardCallback: '/admin/chat', finalPath: new URL(page.url()).pathname, inboxStatus,
        });
      } finally {
        await salesChat.context.close();
      }

      // 有权限的已上线深链接 1：EDITOR -> /admin/specs/corrugated-boxes
      const editorDeep = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
      try {
        const { page } = editorDeep;
        await page.goto('/admin-login?callbackUrl=%2Fadmin%2Fspecs%2Fcorrugated-boxes');
        await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/specs/corrugated-boxes');

        const docPromise = page.waitForResponse(
          (res) => new URL(res.url()).pathname === '/admin/specs/corrugated-boxes' && res.request().resourceType() === 'document',
        );
        const apiPromise = page.waitForResponse(
          (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/specs/corrugated-boxes',
        );

        await page.getByTestId('login-email').fill(editorAllowedUser.email);
        await page.getByTestId('login-totp').fill(editorAllowedUser.code());
        await page.getByTestId('login-submit').click();

        const docStatus = (await docPromise).status();
        expect(docStatus).toBe(200);
        const apiStatus = (await apiPromise).status();
        expect(apiStatus).toBe(200);
        await expect(page).toHaveURL(/\/admin\/specs\/corrugated-boxes$/);
        redirectResults.push({
          label: 'EDITOR->/admin/specs/corrugated-boxes',
          role: 'EDITOR',
          requestedCallback: '/admin/specs/corrugated-boxes',
          finalPath: new URL(page.url()).pathname,
          docStatus,
          apiStatus,
        });
      } finally {
        await editorDeep.context.close();
      }

      // 有权限的已上线深链接 2：SALES -> /admin/inquiries?status=NEW
      const salesDeep = await openCleanBrowserPage(browser, { width: 1440, height: 900 });
      try {
        const { page } = salesDeep;
        await page.goto('/admin-login?callbackUrl=%2Fadmin%2Finquiries%3Fstatus%3DNEW');
        await expect(page.getByTestId('login-card')).toHaveAttribute('data-callback', '/admin/inquiries?status=NEW');

        const docPromise = page.waitForResponse(
          (res) => new URL(res.url()).pathname === '/admin/inquiries' && res.request().resourceType() === 'document',
        );
        const apiPromise = page.waitForResponse(
          (res) => res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/inquiries',
        );

        await page.getByTestId('login-email').fill(salesAllowedUser.email);
        await page.getByTestId('login-totp').fill(salesAllowedUser.code());
        await page.getByTestId('login-submit').click();

        const docStatus = (await docPromise).status();
        expect(docStatus).toBe(200);
        const apiStatus = (await apiPromise).status();
        expect(apiStatus).toBe(200);
        await expect(page).toHaveURL(/\/admin\/inquiries\?status=NEW$/);
        await expect(page.getByRole('heading', { level: 1, name: /询盘管理/ })).toBeVisible();
        redirectResults.push({
          label: 'SALES->/admin/inquiries?status=NEW',
          role: 'SALES',
          requestedCallback: '/admin/inquiries?status=NEW',
          finalPath: new URL(page.url()).pathname + new URL(page.url()).search,
          docStatus,
          apiStatus,
        });
      } finally {
        await salesDeep.context.close();
      }

      r1r2Evidence.r2 = redirectResults;
      await testInfo.attach('admin-login-r1-r2-evidence.json', {
        body: Buffer.from(JSON.stringify(r1r2Evidence, null, 2), 'utf8'),
        contentType: 'application/json',
      });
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
        const saveFrame = (state: string) => page.screenshot({
          path: testInfo.outputPath(`login-flow-${vp.label}-${state}.png`),
          animations: 'disabled',
        });
        await saveFrame('01-footer');
        await footerLink.click();
        await expect(page).toHaveURL(/\/admin-login$/);
        await expect(page.getByTestId('login-mode-totp')).toHaveAttribute('aria-pressed', 'true');
        await saveFrame('02-authenticator');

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
        await saveFrame('03-password');

        // R3：恢复链接已改为不可交互说明，不含 /admin-recovery 链接，保留 /admin-enroll 首次绑定入口
        await expect(page.locator('a[href="/admin-recovery"]')).toHaveCount(0);
        await expect(page.getByTestId('login-recovery')).toHaveCount(0);
        await expect(page.getByTestId('login-enroll')).toHaveAttribute('href', '/admin-enroll');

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
          const recoveryEl = document.querySelector('[data-testid="login-recovery-note"]');
          if (!recoveryEl) throw new Error('missing login-recovery-note');
          const labelsMatch = ['admin-login-email', 'admin-login-password', 'admin-login-totp', 'admin-login-remember']
            .every((id) => Boolean(document.querySelector(`label[for="${id}"]`) && document.getElementById(id)));
          return {
            rootAccent,
            activeIndicatorBg: indicator.backgroundColor,
            titleFont: { size: title.fontSize, line: title.lineHeight, weight: title.fontWeight },
            labelsMatch,
            overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            recoveryNoteMeta: {
              tagName: recoveryEl.tagName,
              hasHref: recoveryEl.hasAttribute('href'),
              hasTabIndex: recoveryEl.hasAttribute('tabindex'),
              interactiveChildren: recoveryEl.querySelectorAll('a,button,input,select,textarea,[tabindex]').length,
              text: recoveryEl.textContent?.trim() ?? '',
            },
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
            recoveryNote: boxOf('[data-testid="login-recovery-note"]'),
          };
        });

        expect(styles.rootAccent).toBe('#b45700');
        expect(styles.activeIndicatorBg).toBe('rgb(180, 87, 0)');
        expect(styles.titleFont).toEqual({ size: '28px', line: '32px', weight: '700' });
        expect(styles.labelsMatch).toBe(true);
        expect(styles.overflowX).toBe(0);
        expect(styles.recoveryNoteMeta.tagName).toBe('P');
        expect(styles.recoveryNoteMeta.hasHref).toBe(false);
        expect(styles.recoveryNoteMeta.hasTabIndex).toBe(false);
        expect(styles.recoveryNoteMeta.interactiveChildren).toBe(0);
        expect(styles.recoveryNoteMeta.text).toContain('Self-service recovery is not yet available');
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
          ['recoveryNote', styles.recoveryNote],
        ] as const) {
          expect(box.borders, `${vp.label} ${name} 2px border`).toEqual(['2px', '2px', '2px', '2px']);
          expect(box.borderColor, `${vp.label} ${name} black border`).toBe('rgb(0, 0, 0)');
          expect(box.radii, `${vp.label} ${name} 0px radius`).toEqual(['0px', '0px', '0px', '0px']);
          expect(box.shadow, `${vp.label} ${name} no shadow`).toBe('none');
          expect(box.bgImage, `${vp.label} ${name} no gradient`).toBe('none');
        }

        const minControlHeight = mobile ? 44 : 36;
        const interactiveControls = [
          ['modeTotp', styles.modeTotp],
          ['modePassword', styles.modePassword],
          ['emailInput', styles.emailInput],
          ['passwordInput', styles.passwordInput],
          ['passwordToggle', styles.passwordToggle],
          ['totpInput', styles.totpInput],
          ['rememberLabel', styles.rememberLabel],
          ['submitBtn', styles.submitBtn],
          ['enrollLink', styles.enrollLink],
        ] as const;
        for (const [name, box] of interactiveControls) {
          expect(box.h, `${vp.label} ${name} height`).toBeGreaterThanOrEqual(minControlHeight);
          if (mobile) {
            expect(box.w, `${vp.label} ${name} touch width`).toBeGreaterThanOrEqual(44);
          }
        }

        // 先点击表单上方非交互标题以重置顺序焦点导航起点，再逐项验证键盘 Tab 可达与焦点环计算样式
        await page.locator('.lg-title').click();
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

        const tabOrder: string[] = ['login-mode-totp', 'login-mode-password'];
        for (const expectedTestId of [
          'login-email',
          'login-password',
          'login-password-toggle',
          'login-totp',
          'login-remember-device',
          'login-submit',
          'login-enroll',
        ]) {
          await page.keyboard.press('Tab');
          await expect(page.getByTestId(expectedTestId)).toBeFocused();
          tabOrder.push(expectedTestId);
        }
        expect(tabOrder).not.toContain('login-recovery-note');

        // 切回默认 totp 模式拍存档快照
        await page.getByTestId('login-mode-totp').click();
        const shotPath = testInfo.outputPath(`admin-login-${vp.label}.png`);
        await page.screenshot({ path: shotPath, fullPage: false });
        expect(existsSync(shotPath)).toBe(true);
        await testInfo.attach(`admin-login-${vp.label}`, { path: shotPath, contentType: 'image/png' });

        const member = await seedLoginUser({ passwordlessEnabled: true });
        const statsResponse = page.waitForResponse((res) =>
          res.request().method() === 'GET' && new URL(res.url()).pathname === '/api/admin/stats');
        await page.getByTestId('login-email').fill(member.email);
        await page.getByTestId('login-totp').fill(member.code());
        await page.getByTestId('login-submit').click();
        expect((await statsResponse).status()).toBe(200);
        await expect(page).toHaveURL(/\/admin\/stats$/);
        await expect(page.getByTestId('stats-source-visitors')).toBeVisible();
        await saveFrame('04-dashboard');

        reports.push({
          viewport: vp.label,
          mobile,
          probe,
          styles,
          keyboard: { focusStyle, inverseFocusStyle, tabOrder },
          touchMinPx: mobile
            ? {
                minWidth: Math.min(...interactiveControls.map(([, b]) => b.w)),
                minHeight: Math.min(...interactiveControls.map(([, b]) => b.h)),
              }
            : null,
        });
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
