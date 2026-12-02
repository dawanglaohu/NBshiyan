import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import * as React from 'react';
(globalThis as { React?: typeof React }).React = React;
import { renderToStaticMarkup } from 'react-dom/server';
import { CredentialsSignin } from 'next-auth';
import LoginForm, {
  adminLoginCopy,
  buildLoginCredentials,
  classifySignInFailure,
  normalizeTotpInput,
} from '../src/components/admin/auth/LoginForm';
import AdminLoginPage from '../src/app/admin-login/page';
import { credentialsFromRaw, parseLogin } from '../src/auth';
import { RememberDeviceSchema } from '../src/lib/contracts/account';
import { throwTotpRequired } from '../src/lib/server/admin/login-challenge';
import { TOTP_REQUIRED_CODE } from '../src/lib/admin/login-step';
import {
  ADMIN_ROUTE_ROLES,
  rolesForAdminPath,
} from '../src/lib/server/admin/layout-gate';
import {
  AUTH_ROUTES,
  DELIVERED_ADMIN_ROUTE_ROLES,
} from '../src/lib/navigation/routes';
import {
  LOGIN_DEFAULT_CALLBACK,
  adminCallbackPath,
  authRedirectUrl,
  loginCallbackPath,
  resolveAdminLoginLocale,
  resolveLoginRedirectPath,
  type AdminLoginLocale,
} from '../src/lib/admin/safe-callback';

function markup(props: {
  callbackUrl?: string;
  urlError?: boolean;
  initialMode?: 'totp' | 'password';
  initialEmail?: string;
  initialLang?: AdminLoginLocale;
} = {}) {
  return renderToStaticMarkup(
    React.createElement(LoginForm, { callbackUrl: '/admin/stats', ...props }),
  );
}

test('default totp mode renders account + 6-digit code, rememberDevice, E-09 note, and omits password and recoveryCode', () => {
  for (const lang of ['en', 'ru'] as const) {
    const html = markup({ initialLang: lang, initialEmail: 'ada@example.com' });
    const copy = adminLoginCopy(lang);
    assert.match(html, /data-mode="totp"/);
    assert.match(html, /data-callback="\/admin\/stats"/);
    assert.match(html, /data-testid="login-mode-totp"[^>]*aria-current="page"/);
    assert.doesNotMatch(html, /data-testid="login-mode-password"[^>]*aria-current=/);
    assert.ok(html.includes(copy.modeTotp));
    assert.ok(html.includes(copy.modePassword));
    assert.ok(html.includes(copy.securityNote));
    assert.match(html, /data-testid="login-e09-note"/);
    assert.match(html, /for="admin-login-email"/);
    assert.match(html, /<input(?=[^>]*\bid="admin-login-email")(?=[^>]*\btype="email")/);
    assert.match(html, /auto[Cc]omplete="username"/);
    assert.match(html, /for="admin-login-totp"/);
    assert.match(html, /<input(?=[^>]*\bid="admin-login-totp")(?=[^>]*\binput[Mm]ode="numeric")/);
    assert.match(html, /auto[Cc]omplete="one-time-code"/);
    assert.match(html, /id="admin-login-remember"[^>]*type="checkbox"/);
    assert.match(html, /data-testid="login-submit"[^>]*disabled/);
    assert.match(html, /data-testid="login-enroll"[^>]*href="\/admin-enroll"/);
    assert.match(html, /<p(?=[^>]*\bid="admin-login-recovery-note")(?=[^>]*\bdata-testid="login-recovery-note")/);
    assert.ok(html.includes(copy.recoveryNotePrefix));
    assert.ok(html.includes(copy.recoveryNote));
    assert.match(html, /<a(?=[^>]*\bdata-testid="login-recovery")(?=[^>]*\bhref="\/admin-recovery")(?=[^>]*\baria-describedby="admin-login-recovery-note")/);
    assert.equal(AUTH_ROUTES.recovery.path, '/admin-recovery');
    assert.doesNotMatch(html, /id="admin-login-password"|name="password"|type="password"/);
    assert.doesNotMatch(html, /name="recoveryCode"|recoveryCode/i);
  }
});

test('before hydration the selected mode link renders its form on the server and preserves the callback', async () => {
  const first = markup({ callbackUrl: '/admin/chat' });
  const link = first.match(/<a\b(?=[^>]*data-testid="login-mode-password")(?=[^>]*href="([^"]+)")[^>]*>/);
  assert.ok(link, 'password mode must work before React installs its click handler');
  const url = new URL(link[1].replaceAll('&amp;', '&'), 'http://localhost');
  assert.equal(url.pathname, '/admin-login');
  assert.equal(url.searchParams.get('callbackUrl'), '/admin/chat');
  const page = await AdminLoginPage({ searchParams: Promise.resolve(Object.fromEntries(url.searchParams)) });
  assert.match(renderToStaticMarkup(page), /data-mode="password"/);
});

test('password mode adds the password input and show/hide button while still omitting recoveryCode', () => {
  for (const lang of ['en', 'ru'] as const) {
    const html = markup({ initialMode: 'password', initialLang: lang });
    const copy = adminLoginCopy(lang);
    assert.match(html, /data-mode="password"/);
    assert.match(html, /data-testid="login-mode-password"[^>]*aria-current="page"/);
    assert.match(html, /for="admin-login-password"/);
    assert.match(html, /id="admin-login-password"[^>]*name="password"/);
    assert.match(html, /id="admin-login-password"[^>]*type="password"/);
    assert.match(html, /auto[Cc]omplete="current-password"/);
    assert.match(html, new RegExp(`data-testid="login-password-toggle"[^>]*aria-label="${copy.showPassword}"`));
    assert.doesNotMatch(html, /data-testid="login-password-toggle"[^>]*aria-pressed/);
    assert.match(html, /<svg[^>]*aria-hidden="true"/);
    assert.doesNotMatch(html, /name="recoveryCode"|recoveryCode/i);
  }
});

test('credentials payload and Auth.js schema parsing enforce E-95 rememberDevice and E-96 mode/recovery rules', () => {
  assert.equal(normalizeTotpInput(' 001 234 '), '001234');
  assert.equal(normalizeTotpInput('098-765'), '098765');

  const totpUnchecked = buildLoginCredentials({
    mode: 'totp',
    email: '  Ada@Example.com ',
    password: 'ignored-in-totp-mode',
    totp: ' 001 234 ',
    rememberDevice: false,
  });
  assert.deepEqual(totpUnchecked, {
    email: 'Ada@Example.com',
    totp: '001234',
    mode: 'totp',
    rememberDevice: 'false',
  });
  assert.equal('password' in totpUnchecked, false);
  assert.equal('recoveryCode' in totpUnchecked, false);

  const pwdChecked = buildLoginCredentials({
    mode: 'password',
    email: 'ada@example.com',
    password: 'correct-horse-battery',
    totp: '004567',
    rememberDevice: true,
  });
  assert.deepEqual(pwdChecked, {
    email: 'ada@example.com',
    password: 'correct-horse-battery',
    totp: '004567',
    mode: 'password',
    rememberDevice: 'true',
  });
  assert.equal('recoveryCode' in pwdChecked, false);

  // E-95 & R1: explicit password/totp modes accept omitted/false/'false' -> false and 'true' -> true,
  // but reject blank/whitespace and arbitrary invalid rememberDevice strings.
  assert.equal(RememberDeviceSchema.parse('false'), false);
  assert.equal(RememberDeviceSchema.parse(undefined), false);
  assert.equal(RememberDeviceSchema.parse(false), false);
  assert.equal(RememberDeviceSchema.parse('true'), true);
  for (const invalid of ['', '   ', '\t\n', '1', '0', 'on', 'yes', 'TRUE', true, 1, {}]) {
    assert.equal(RememberDeviceSchema.safeParse(invalid).success, false, `must reject ${JSON.stringify(invalid)}`);
    for (const explicitPayload of [
      { email: 'ada@example.com', totp: '001234', mode: 'totp', rememberDevice: invalid },
      { email: 'ada@example.com', password: 'secret', totp: '001234', mode: 'password', rememberDevice: invalid },
      { email: 'ada@example.com', password: 'secret', mode: 'password', rememberDevice: invalid },
    ]) {
      assert.equal(
        parseLogin(explicitPayload).success,
        false,
        `parseLogin must reject explicit mode rememberDevice=${JSON.stringify(invalid)}`,
      );
      assert.equal(
        credentialsFromRaw(explicitPayload),
        null,
        `credentialsFromRaw must reject explicit mode rememberDevice=${JSON.stringify(invalid)}`,
      );
    }
  }

  const omittedTotp = parseLogin({ email: 'ada@example.com', totp: '001234', mode: 'totp' });
  assert.equal(omittedTotp.success && omittedTotp.data.rememberDevice, false);
  const omittedPassword = parseLogin({ email: 'ada@example.com', password: 'secret', totp: '001234', mode: 'password' });
  assert.equal(omittedPassword.success && omittedPassword.data.rememberDevice, false);
  const falsePassword = parseLogin({ email: 'ada@example.com', password: 'secret', totp: '001234', mode: 'password', rememberDevice: 'false' });
  assert.equal(falsePassword.success && falsePassword.data.rememberDevice, false);
  const truePassword = parseLogin({ email: 'ada@example.com', password: 'secret', totp: '001234', mode: 'password', rememberDevice: 'true' });
  assert.equal(truePassword.success && truePassword.data.rememberDevice, true);

  // R1 legacy default form compatibility: blank/whitespace rememberDevice without an explicit mode falls back to false,
  // while non-blank invalid values stay rejected.
  const legacyBlank = parseLogin({
    email: 'ada@example.com',
    password: 'secret',
    totp: '001234',
    mode: '',
    rememberDevice: '',
    recoveryCode: '',
  });
  assert.equal(legacyBlank.success && legacyBlank.data.rememberDevice, false);
  const legacyWhitespace = credentialsFromRaw({
    email: 'ada@example.com',
    password: 'secret',
    totp: '001234',
    mode: '   ',
    rememberDevice: '   ',
  });
  assert.equal(legacyWhitespace?.rememberDevice, false);
  const legacyStepOne = credentialsFromRaw({
    email: 'ada@example.com',
    password: 'secret',
    rememberDevice: '',
  });
  assert.equal(legacyStepOne?.rememberDevice, false);
  assert.equal(
    credentialsFromRaw({ email: 'ada@example.com', password: 'secret', totp: '001234', mode: '', rememberDevice: '1' }),
    null,
  );

  // E-96: failure classification collapses unknown errors into generic failure
  assert.equal(classifySignInFailure({ error: null, code: null }, 'totp'), '');
  assert.equal(classifySignInFailure({ error: 'CredentialsSignin', code: 'credentials' }, 'totp'), 'failed');
  assert.equal(classifySignInFailure({ error: 'CredentialsSignin', code: 'totp_setup_required' }, 'totp'), 'failed');
  assert.equal(classifySignInFailure({ error: 'CredentialsSignin', code: 'totp_setup_required' }, 'password'), 'setup');
  assert.equal(classifySignInFailure({ error: 'CredentialsSignin', code: 'rate_limited' }, 'totp'), 'rate');
  assert.equal(classifySignInFailure(undefined, 'password'), 'failed');
});

test('a crafted query normalizes callback to /admin/stats and renders only the generic sign-in failure', async () => {
  const html = renderToStaticMarkup(
    await AdminLoginPage({
      searchParams: Promise.resolve({
        callbackUrl: 'https://evil.example/phish',
        error: 'CredentialsSignin',
        code: TOTP_REQUIRED_CODE,
      }),
    }),
  );
  assert.match(html, /data-callback="\/admin\/stats"/);
  assert.match(html, /role="alert"/);
  assert.match(html, /Sign-in failed\. Check your details and try again\./);
  assert.doesNotMatch(html, /totp_required|CredentialsSignin|evil\.example/);

  const defaultAdmin = renderToStaticMarkup(
    await AdminLoginPage({
      searchParams: Promise.resolve({ callbackUrl: '/admin' }),
    }),
  );
  assert.match(defaultAdmin, /data-callback="\/admin\/stats"/);
  assert.doesNotMatch(defaultAdmin, /role="alert"/);

  const kept = renderToStaticMarkup(
    await AdminLoginPage({
      searchParams: Promise.resolve({ callbackUrl: '/admin/inquiries?tab=open' }),
    }),
  );
  assert.match(kept, /data-callback="\/admin\/inquiries\?tab=open"/);
  assert.doesNotMatch(kept, /role="alert"/);
});

test('login page stays outside the admin guard, uses --pj-* minimalist-flat tokens, and wires footer entry', () => {
  assert.throws(
    throwTotpRequired,
    (error: unknown) => error instanceof CredentialsSignin && error.code === TOTP_REQUIRED_CODE,
  );
  const layout = readFileSync('src/app/admin-login/layout.tsx', 'utf8');
  assert.match(layout, /robots: \{ index: false, follow: false \}/);
  assert.match(layout, /referrer: 'no-referrer'/);
  assert.match(layout, /<html lang=\{lang\}/);
  assert.doesNotMatch(layout, /checkAdminSession|adminGate|enforceAdminPage/);
  assert.match(readFileSync('src/app/admin-login/page.tsx', 'utf8'), /export const dynamic = 'force-dynamic'/);
  assert.match(readFileSync('src/auth.ts', 'utf8'), /pages: \{ signIn: '\/admin-login' \}/);
  assert.match(
    readFileSync('next.config.ts', 'utf8'),
    /'\/admin-enroll', '\/admin-login'\]\.map\(\(source\) => \(\{ source, headers: adminHeaders \}\)\)/,
  );
  assert.match(readFileSync('src/app/admin/page.tsx', 'utf8'), /redirect\('\/admin\/stats'\)/);

  const footer = readFileSync('src/components/layout/SiteFooter.tsx', 'utf8');
  assert.match(footer, /AUTH_ROUTES\.login\.entryId/);
  assert.match(footer, /AUTH_ROUTES\.login\.path/);

  const css = readFileSync('src/app/admin-login/login.css', 'utf8');
  assert.match(css, /var\(--pj-admin-gutter\)/);
  assert.match(css, /var\(--pj-admin-card-pad\)/);
  assert.match(css, /var\(--pj-admin-block-gap\)/);
  assert.match(css, /var\(--pj-border-width\) solid var\(--pj-border\)/);
  assert.match(css, /border-radius:\s*var\(--pj-radius\)/);
  assert.match(css, /box-shadow:\s*var\(--pj-shadow\)/);
  assert.match(css, /var\(--pj-accent\)/);
  assert.doesNotMatch(css, /linear-gradient|radial-gradient|conic-gradient|backdrop-filter/);
});

test('locale resolution, loginCallbackPath, role-filtered redirects, and authRedirectUrl follow E-96 and section 07', () => {
  assert.equal(resolveAdminLoginLocale('ru', 'en-US,en;q=0.9'), 'ru');
  assert.equal(resolveAdminLoginLocale('en', 'ru-RU,ru;q=0.9'), 'en');
  assert.equal(resolveAdminLoginLocale(undefined, 'ru-RU,ru;q=0.9,en;q=0.5'), 'ru');
  assert.equal(resolveAdminLoginLocale(undefined, 'zh-CN,zh;q=0.9,en;q=0.4'), 'en');
  assert.equal(resolveAdminLoginLocale(null, null), 'en');

  // Legacy adminCallbackPath stays backward-compatible for layout-gate / page-gate
  assert.equal(adminCallbackPath('/admin'), '/admin');
  assert.equal(adminCallbackPath('/admin/inquiries'), '/admin/inquiries');
  assert.equal(adminCallbackPath('https://evil.example/phish'), '/admin/inquiries');

  // New loginCallbackPath normalizes empty, /admin, external, traversal, closed mail, and undelivered routes to /admin/stats
  for (const fallbackCase of [
    null,
    undefined,
    '',
    '/admin',
    '/admin/',
    '/en/products',
    '//evil.com',
    'https://evil.example/phish',
    '/admin/%2e%2e/secret',
    '/admin/%2Fsecret',
    '/admin/%5Csecret',
    '/admin/mail/unassigned',
    '/admin/account/unpublished',
    '/admin/account/unpublished?tab=devices',
    '/admin/chat/thread-1/extra',
    '/admin/chat/thread-1//',
    '/admin/chat/unrelated/../thread-1',
    '/admin/chat/thread.!',
    '/admin/chat/thread%2Fextra',
    '/admin/chat/' + 'a'.repeat(129),
    '/admin/samples',
    '/admin/content',
    '/admin/stats/unpublished',
    '/admin/settings/unpublished',
    '/admin/models/unpublished',
    '/admin/specs/unknown-category',
    '/admin/inquiries/123/unpublished',
  ]) {
    assert.equal(loginCallbackPath(fallbackCase), LOGIN_DEFAULT_CALLBACK, String(fallbackCase));
  }
  assert.equal(loginCallbackPath('/admin/stats?from=2026-11-01'), '/admin/stats?from=2026-11-01');
  assert.equal(loginCallbackPath('/admin/chat'), '/admin/chat');
  const chatThread = '/admin/chat/thread-1_A';
  assert.equal(loginCallbackPath(chatThread), chatThread);
  assert.equal(resolveLoginRedirectPath(chatThread, 'ADMIN'), chatThread);
  assert.equal(resolveLoginRedirectPath(chatThread, 'SALES'), chatThread);
  assert.equal(resolveLoginRedirectPath(chatThread, 'EDITOR'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath(chatThread + '/extra', 'ADMIN'), '/admin/stats');
  assert.equal(loginCallbackPath('/admin/inquiries?tab=open'), '/admin/inquiries?tab=open');

  // R2: safe-callback reuses shared AccountRole and DELIVERED_ADMIN_ROUTE_ROLES only contains delivered pages aligned with layout-gate
  const safeCallbackSrc = readFileSync('src/lib/admin/safe-callback.ts', 'utf8');
  assert.match(safeCallbackSrc, /import type \{ AccountRole \} from '@\/lib\/contracts\/account'/);
  assert.doesNotMatch(safeCallbackSrc, /\bLoginRole\b|\bLOGIN_ROUTE_ROLES\b/);
  for (const [route, roles] of Object.entries(DELIVERED_ADMIN_ROUTE_ROLES)) {
    const segment = route.replace(/^\/admin\//, '');
    assert.equal(existsSync(`src/app/admin/${segment}/page.tsx`), true, `delivered route missing page: ${route}`);
    assert.equal(route in ADMIN_ROUTE_ROLES, true, `delivered route missing in ADMIN_ROUTE_ROLES: ${route}`);
    assert.deepEqual([...roles].sort(), [...rolesForAdminPath(route)].sort(), route);
  }

  // R2: undelivered routes and unauthorized roles fall back to /admin/stats while authorized deep links stay reachable
  for (const role of ['ADMIN', 'EDITOR', 'SALES']) {
    assert.equal(resolveLoginRedirectPath('/admin/account', role), '/admin/account');
    assert.equal(resolveLoginRedirectPath('/admin/account?tab=security', role), '/admin/account?tab=security');
  }
  assert.deepEqual(rolesForAdminPath('/admin/account/unpublished'), ['ADMIN']);
  assert.equal(resolveLoginRedirectPath('/admin/chat', 'SALES'), '/admin/chat');
  assert.equal(resolveLoginRedirectPath('/admin/chat', 'ADMIN'), '/admin/chat');
  assert.equal(resolveLoginRedirectPath('/admin/chat', 'EDITOR'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/inquiries', 'EDITOR'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/users', 'EDITOR'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/settings', 'EDITOR'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/specs/corrugated-boxes', 'EDITOR'), '/admin/specs/corrugated-boxes');
  assert.equal(resolveLoginRedirectPath('/admin/models/new', 'EDITOR'), '/admin/models/new');
  const detail = '/admin/inquiries/c123456789012345678901234';
  assert.equal(resolveLoginRedirectPath(detail, 'SALES'), detail);
  assert.equal(resolveLoginRedirectPath(detail, 'EDITOR'), '/admin/stats');

  assert.equal(resolveLoginRedirectPath('/admin/settings', 'SALES'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/users', 'SALES'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/models/new', 'SALES'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/inquiries?tab=open', 'SALES'), '/admin/inquiries?tab=open');

  assert.equal(resolveLoginRedirectPath('/admin/settings?section=org', 'ADMIN'), '/admin/settings?section=org');
  assert.equal(resolveLoginRedirectPath('/admin/users', 'ADMIN'), '/admin/users');
  assert.equal(resolveLoginRedirectPath('/admin', 'ADMIN'), '/admin/stats');
  assert.equal(resolveLoginRedirectPath('/admin/unknown-route', 'ADMIN'), '/admin/stats');

  // Auth.js callbacks.redirect helper
  const base = 'http://localhost:3100';
  assert.equal(
    authRedirectUrl(`${base}/admin-login?error=CredentialsSignin&code=credentials`, base),
    `${base}/admin-login?error=CredentialsSignin&code=credentials`,
  );
  assert.equal(authRedirectUrl('/admin-login', base), `${base}/admin-login`);
  assert.equal(authRedirectUrl(`${base}/admin-enroll`, base), `${base}/admin-enroll`);
  assert.equal(authRedirectUrl(`${base}/admin-recovery`, base), `${base}/admin/stats`);
  assert.equal(authRedirectUrl(`${base}/admin/account`, base), `${base}/admin/account`);
  assert.equal(authRedirectUrl(`${base}/admin/chat`, base), `${base}/admin/chat`);
  assert.equal(authRedirectUrl(`${base}${chatThread}`, base), `${base}${chatThread}`);
  assert.equal(authRedirectUrl(`${base}/admin/chat/unrelated/../thread-1`, base), `${base}/admin/stats`);
  assert.equal(authRedirectUrl(`${base}/admin`, base), `${base}/admin/stats`);
  assert.equal(authRedirectUrl('https://evil.example/phish', base), `${base}/admin/stats`);
  assert.equal(authRedirectUrl(`${base}/en/products`, base), `${base}/admin/stats`);
  assert.equal(authRedirectUrl(`${base}/admin/models?x=1`, base), `${base}/admin/models?x=1`);
});

test('same-origin absolute callbacks reduce to the admin path and everything else falls back', () => {
  const prevApp = process.env.APP_ORIGIN;
  const prevAuth = process.env.AUTH_URL;
  function useEnv(app: string | null, auth: string | null) {
    if (app === null) delete process.env.APP_ORIGIN;
    else process.env.APP_ORIGIN = app;
    if (auth === null) delete process.env.AUTH_URL;
    else process.env.AUTH_URL = auth;
  }
  try {
    useEnv('https://app.example', 'https://other.example');
    assert.equal(adminCallbackPath('https://app.example/admin/models?x=1#gone'), '/admin/models?x=1');
    assert.equal(loginCallbackPath('https://app.example/admin/models?x=1#gone'), '/admin/models?x=1');
    assert.equal(loginCallbackPath('https://app.example/admin'), '/admin/stats');
    assert.equal(loginCallbackPath('https://other.example/admin/models'), '/admin/stats');
    assert.equal(adminCallbackPath('https://app.example@evil.com/admin'), '/admin/inquiries');
    assert.equal(loginCallbackPath('https://app.example@evil.com/admin'), '/admin/stats');
    useEnv('http://localhost:3100', null);
    assert.equal(loginCallbackPath('http://localhost.evil.com/admin/settings'), '/admin/stats');
    assert.equal(loginCallbackPath('http://localhost:3100/admin/settings?section=org#x'), '/admin/settings?section=org');
    useEnv(null, null);
    assert.equal(loginCallbackPath('https://app.example/admin/models?x=1'), '/admin/stats');
    assert.equal(loginCallbackPath('/admin/models?x=1'), '/admin/models?x=1');
  } finally {
    if (prevApp === undefined) delete process.env.APP_ORIGIN;
    else process.env.APP_ORIGIN = prevApp;
    if (prevAuth === undefined) delete process.env.AUTH_URL;
    else process.env.AUTH_URL = prevAuth;
  }
});
