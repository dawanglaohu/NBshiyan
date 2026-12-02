'use client';

import NextLink from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { signIn } from 'next-auth/react';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { commitAndReveal } from '@/components/admin/reveal-error';
import { Button, Input } from '@/components/ui';
import { getAccount } from '@/lib/client/account';
import { LoginModeSchema, type LoginMode } from '@/lib/contracts/account';
import {
  LOGIN_DEFAULT_CALLBACK,
  loginCallbackPath,
  resolveLoginRedirectPath,
  type AdminLoginLocale,
} from '@/lib/admin/safe-callback';
import { AUTH_ROUTES } from '@/lib/navigation/routes';

export type AdminLoginCopy = typeof enMessages.AdminLogin;

const COPY_BY_LOCALE: Record<AdminLoginLocale, AdminLoginCopy> = {
  en: enMessages.AdminLogin,
  ru: ruMessages.AdminLogin,
};

export function adminLoginCopy(lang: AdminLoginLocale = 'en'): AdminLoginCopy {
  return COPY_BY_LOCALE[lang] ?? COPY_BY_LOCALE.en;
}

export type LoginCredentialsPayload =
  | { email: string; totp: string; mode: 'totp'; rememberDevice: 'true' | 'false' }
  | { email: string; password: string; totp: string; mode: 'password'; rememberDevice: 'true' | 'false' };

/**
 * 归一化 6 位验证器码输入：移除空格与连字符以便完整粘贴，保留前导零且不做数字转换。
 */
export function normalizeTotpInput(raw: string): string {
  return raw.replace(/[\s-]+/g, '');
}

/**
 * 构造提交给 Auth.js Credentials 的表单字段：
 * - totp 模式只提交 email、totp、mode='totp'、rememberDevice（不含 password）；
 * - password 模式提交 email、password、totp、mode='password'、rememberDevice；
 * - 日常登录绝不携带 recoveryCode（E-96）；rememberDevice 显式传字面 'true' 或 'false'（E-95）。
 */
export function buildLoginCredentials(input: {
  mode: LoginMode;
  email: string;
  password: string;
  totp: string;
  rememberDevice: boolean;
}): LoginCredentialsPayload {
  const checkedMode = LoginModeSchema.parse(input.mode);
  const email = input.email.trim();
  const totp = normalizeTotpInput(input.totp);
  const rememberDevice = input.rememberDevice ? 'true' : 'false';
  if (checkedMode === 'totp') {
    return { email, totp, mode: 'totp', rememberDevice };
  }
  return { email, password: input.password, totp, mode: 'password', rememberDevice };
}

export type LoginAlertKind = '' | 'failed' | 'rate' | 'setup';

export function classifySignInFailure(
  result: { error?: string | null; code?: string | null } | undefined,
  mode: LoginMode,
): LoginAlertKind {
  if (result && !result.error) return '';
  if (result?.error === 'CredentialsSignin' && result.code === 'rate_limited') return 'rate';
  if (result?.error === 'CredentialsSignin' && mode === 'password' && result.code === 'totp_setup_required') {
    return 'setup';
  }
  return 'failed';
}

function PasswordEye({ off }: { off: boolean }) {
  return (
    <svg
      aria-hidden="true"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="square"
      strokeLinejoin="miter"
    >
      {off ? (
        <>
          <path d="M3 3l18 18" />
          <path d="M10.58 10.58a2 2 0 0 0 2.83 2.83" />
          <path d="M9.88 5.09A10.94 10.94 0 0 1 12 5c5 0 9.27 3.11 10.5 7a11.6 11.6 0 0 1-2.16 3.19" />
          <path d="M6.61 6.61A11.8 11.8 0 0 0 1.5 12c.55 1.74 1.64 3.32 3.08 4.61" />
        </>
      ) : (
        <>
          <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
          <circle cx="12" cy="12" r="3" />
        </>
      )}
    </svg>
  );
}

type FieldErrors = {
  email?: string;
  password?: string;
  totp?: string;
};

export default function LoginForm({
  callbackUrl,
  urlError = false,
  initialMode = 'totp',
  initialEmail = '',
  initialLang = 'en',
  signInFn = signIn,
  loadAccount = getAccount,
  navigate,
}: {
  callbackUrl: string;
  urlError?: boolean;
  initialMode?: LoginMode;
  initialEmail?: string;
  initialLang?: AdminLoginLocale;
  signInFn?: typeof signIn;
  loadAccount?: typeof getAccount;
  navigate?: (to: string) => void;
}) {
  const safeCallback = loginCallbackPath(callbackUrl);
  const t = adminLoginCopy(initialLang);

  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<LoginMode>(initialMode);
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [totp, setTotp] = useState('');
  const [rememberDevice, setRememberDevice] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [alertKind, setAlertKind] = useState<LoginAlertKind>(urlError ? 'failed' : '');
  const [busy, setBusy] = useState(false);

  const alertRef = useRef<HTMLDivElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const totpRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setReady(true);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.has('error') || params.has('code')) {
      params.delete('error');
      params.delete('code');
      const next = `${window.location.pathname}${params.toString() ? `?${params}` : ''}`;
      window.history.replaceState(window.history.state, '', next);
    }
    const clearSecrets = () => {
      setPassword('');
      setShowPassword(false);
      setTotp('');
    };
    window.addEventListener('pagehide', clearSecrets);
    return () => {
      window.removeEventListener('pagehide', clearSecrets);
      clearSecrets();
    };
  }, []);

  function switchMode(nextMode: LoginMode) {
    if (busy || nextMode === mode) return;
    setMode(nextMode);
    setPassword('');
    setShowPassword(false);
    setTotp('');
    setFieldErrors({});
    setAlertKind('');
  }

  function validateFields(): { ok: true } | { ok: false; errors: FieldErrors; first: 'email' | 'password' | 'totp' } {
    const errors: FieldErrors = {};
    let first: 'email' | 'password' | 'totp' | null = null;
    if (!email.trim()) {
      errors.email = t.emailRequired;
      first ??= 'email';
    }
    if (mode === 'password' && !password) {
      errors.password = t.passwordRequired;
      first ??= 'password';
    }
    const code = normalizeTotpInput(totp);
    if (!/^[0-9]{6}$/.test(code)) {
      errors.totp = t.totpInvalid;
      first ??= 'totp';
    }
    if (first) return { ok: false, errors, first };
    return { ok: true };
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ready || busy) return;

    const checked = validateFields();
    if (!checked.ok) {
      setAlertKind('');
      setFieldErrors(checked.errors);
      const targetRef = checked.first === 'email' ? emailRef : checked.first === 'password' ? passwordRef : totpRef;
      targetRef.current?.focus();
      return;
    }

    const credentials = buildLoginCredentials({
      mode,
      email,
      password,
      totp,
      rememberDevice,
    });

    setFieldErrors({});
    setAlertKind('');
    setPassword('');
    setShowPassword(false);
    setTotp('');
    setBusy(true);

    try {
      const result = await signInFn('credentials', {
        ...credentials,
        redirect: false,
        redirectTo: safeCallback,
      });
      const failure = classifySignInFailure(result, mode);
      if (failure) {
        commitAndReveal(alertRef, () => {
          setBusy(false);
          setAlertKind(failure);
        });
        return;
      }

      const accountResult = await loadAccount();
      if (!accountResult.ok) {
        if (accountResult.status === 401 || accountResult.action === 'login') {
          commitAndReveal(alertRef, () => {
            setBusy(false);
            setAlertKind('failed');
          });
          return;
        }
        const fallback = LOGIN_DEFAULT_CALLBACK;
        if (navigate) navigate(fallback);
        else window.location.assign(fallback);
        setBusy(false);
        return;
      }

      const destination = resolveLoginRedirectPath(safeCallback, accountResult.data.role);
      if (navigate) navigate(destination);
      else window.location.assign(destination);
      setBusy(false);
    } catch {
      commitAndReveal(alertRef, () => {
        setBusy(false);
        setAlertKind('failed');
      });
    }
  }

  const alertText = alertKind === 'rate'
    ? t.rateLimited
    : alertKind === 'setup'
      ? t.setupRequired
      : alertKind === 'failed'
        ? t.signInFailed
        : '';

  const passwordErrorId = 'admin-login-password-error';

  return (
    <main className="lg-wrap">
      <form
        className="lg-card"
        method="post"
        data-testid="login-card"
        data-callback={safeCallback}
        data-mode={mode}
        onSubmit={onSubmit}
        noValidate
      >
        <div className="lg-head">
          <p className="lg-brand">
            Pack<i>Joy</i>U<span>{t.brand}</span>
          </p>
          <h1 className="lg-title">{t.title}</h1>
        </div>

        <div className="lg-modes" role="group" aria-label={t.modeGroupLabel}>
          {(['totp', 'password'] as const).map((choice) => {
            const props = {
              id: `admin-login-mode-${choice}`,
              'data-testid': `login-mode-${choice}`,
              className: 'lg-mode-btn',
            };
            const label = <>
              <span className="lg-mode-indicator" aria-hidden="true" />
              <span>{choice === 'totp' ? t.modeTotp : t.modePassword}</span>
            </>;
            if (!ready) {
              const query = new URLSearchParams({ mode: choice, callbackUrl: safeCallback });
              return <a key={choice} {...props} href={`${AUTH_ROUTES.login.path}?${query}`} aria-current={mode === choice ? 'page' : undefined}>{label}</a>;
            }
            return (
              <button key={choice} {...props} type="button" aria-pressed={mode === choice}
                disabled={busy} onClick={() => switchMode(choice)}>
                {label}
              </button>
            );
          })}
        </div>

        <p id="admin-login-e09-note" data-testid="login-e09-note" className="lg-e09">
          <strong className="lg-e09-prefix">{t.securityNotePrefix}</strong> {t.securityNote}
        </p>

        {alertText ? (
          <div
            id="admin-login-alert"
            data-testid="login-alert"
            className="lg-alert"
            role="alert"
            tabIndex={-1}
            ref={alertRef}
          >
            <span className="lg-alert-prefix">{t.errorPrefix}</span> {alertText}
          </div>
        ) : null}

        <div className="lg-fields">
          <Input
            ref={emailRef}
            id="admin-login-email"
            data-testid="login-email"
            name="email"
            type="email"
            label={t.emailLabel}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            value={email}
            error={fieldErrors.email}
            onChange={(event) => {
              setEmail(event.target.value);
              if (fieldErrors.email) setFieldErrors((prev) => ({ ...prev, email: undefined }));
            }}
            required
          />

          {mode === 'password' ? (
            <div className="pj-field" data-context="admin">
              <label className="pj-label" htmlFor="admin-login-password">
                {t.passwordLabel}
              </label>
              <div className="lg-pw-row">
                <input
                  ref={passwordRef}
                  id="admin-login-password"
                  data-testid="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  className="pj-input"
                  data-context="admin"
                  autoComplete="current-password"
                  aria-invalid={fieldErrors.password ? true : undefined}
                  aria-describedby={fieldErrors.password ? passwordErrorId : undefined}
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    if (fieldErrors.password) setFieldErrors((prev) => ({ ...prev, password: undefined }));
                  }}
                  required
                />
                <Button
                  type="button"
                  variant="secondary"
                  context="admin"
                  className="lg-pw-toggle"
                  data-testid="login-password-toggle"
                  aria-label={showPassword ? t.hidePassword : t.showPassword}
                  onClick={() => setShowPassword((prev) => !prev)}
                >
                  <PasswordEye off={showPassword} />
                </Button>
              </div>
              <div className="pj-feedback">
                {fieldErrors.password ? (
                  <span id={passwordErrorId} className="pj-field-error">
                    {fieldErrors.password}
                  </span>
                ) : null}
              </div>
            </div>
          ) : null}

          <Input
            ref={totpRef}
            id="admin-login-totp"
            data-testid="login-totp"
            name="totp"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            spellCheck={false}
            label={t.totpLabel}
            description={t.totpHint}
            error={fieldErrors.totp}
            value={totp}
            onChange={(event) => {
              setTotp(normalizeTotpInput(event.target.value));
              if (fieldErrors.totp) setFieldErrors((prev) => ({ ...prev, totp: undefined }));
            }}
            required
          />

          <div className="lg-remember">
            <label className="lg-remember-label" htmlFor="admin-login-remember" data-testid="login-remember-label">
              <input
                id="admin-login-remember"
                data-testid="login-remember-device"
                name="rememberDevice"
                type="checkbox"
                className="lg-checkbox"
                aria-describedby="admin-login-remember-hint"
                checked={rememberDevice}
                onChange={(event) => setRememberDevice(event.target.checked)}
              />
              <span>{t.rememberDevice}</span>
            </label>
            <p id="admin-login-remember-hint" className="lg-remember-hint">
              {t.rememberDeviceHint}
            </p>
          </div>
        </div>

        <div className="lg-actions">
          <Button
            id="admin-login-submit"
            data-testid="login-submit"
            data-pj-inverse=""
            type="submit"
            variant="primary"
            context="admin"
            className="lg-submit"
            disabled={!ready}
            busy={busy}
            busyLabel={t.submitting}
          >
            {t.submit}
          </Button>
        </div>

        <div className="lg-links">
          <NextLink
            id={AUTH_ROUTES.enroll.entryId}
            data-testid={AUTH_ROUTES.enroll.entryId}
            href={AUTH_ROUTES.enroll.path}
            prefetch={false}
            className="lg-link"
          >
            {t.enrollLink}
          </NextLink>
          <a
            className="lg-link"
            data-testid={AUTH_ROUTES.recovery.entryId}
            href={AUTH_ROUTES.recovery.path}
            aria-describedby="admin-login-recovery-note"
          >
            {t.recoveryNotePrefix}
          </a>
          <p id="admin-login-recovery-note" data-testid="login-recovery-note" className="lg-recovery-note">
            {t.recoveryNote}
          </p>
        </div>
      </form>
    </main>
  );
}
