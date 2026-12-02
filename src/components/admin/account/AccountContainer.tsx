'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { Button, Input, Status } from '@/components/ui';
import { changeAccountLoginMode, changeAccountPassword, getAccount, resetAccountTotp } from '@/lib/client/account';
import { adaptApiError, type ClientLocale } from '@/lib/client/api-errors';
import type { AccountDTO } from '@/lib/contracts/account';
import { AUTH_ROUTES } from '@/lib/navigation/routes';
import styles from '@/app/admin/account/account.module.css';
import ReauthDialog, { type ReauthRateLimit } from './ReauthDialog';

type Intent =
  | { purpose: 'LOGIN_MODE'; passwordlessEnabled: boolean }
  | { purpose: 'PASSWORD' }
  | { purpose: 'TOTP_RESET' };

function recoveryPath(enrollLink: string): string | undefined {
  try {
    const url = new URL(enrollLink, window.location.origin);
    if (url.pathname === AUTH_ROUTES.recovery.path && !url.search && !url.hash) return url.pathname;
  } catch {
    return undefined;
  }
}

export default function AccountContainer({ locale }: { locale: ClientLocale }) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminAccount;
  const [account, setAccount] = useState<AccountDTO>();
  const [intent, setIntent] = useState<Intent>();
  const [reauthRateLimit, setReauthRateLimit] = useState<ReauthRateLimit | null>(null);
  const [error, setError] = useState('');
  const [recovery, setRecovery] = useState<string>();
  const [readVersion, setReadVersion] = useState(0);
  const continueLink = useRef<HTMLAnchorElement>(null);
  const closeDialog = useCallback(() => setIntent(undefined), []);
  const goToLogin = useCallback(() => {
    setIntent(undefined);
    setAccount(undefined);
    window.location.replace(AUTH_ROUTES.login.path);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void getAccount({ locale, signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (result.ok) setAccount(result.data);
      else if (result.action === 'login') goToLogin();
      else setError(result.text);
    });
    return () => controller.abort();
  }, [goToLogin, locale, readVersion]);

  useEffect(() => {
    if (recovery) continueLink.current?.focus();
  }, [recovery]);

  async function confirm(action: Intent, actionGrant: string, signal: AbortSignal, form: FormData) {
    const options = { signal, locale };
    if (action.purpose === 'LOGIN_MODE') {
      const { passwordlessEnabled } = action;
      const result = await changeAccountLoginMode({ passwordlessEnabled, actionGrant }, options);
      if (signal.aborted) return;
      if (!result.ok) return result.status === 409 ? { ...result, text: copy.modeConflict } : result;
      if (result.data.passwordlessEnabled !== passwordlessEnabled) {
        return adaptApiError({ kind: 'http', status: 200, locale });
      }
      goToLogin();
    } else if (action.purpose === 'PASSWORD') {
      const result = await changeAccountPassword({ newPassword: String(form.get('newPassword') ?? ''), actionGrant }, options);
      if (signal.aborted) return;
      if (!result.ok) return result;
      goToLogin();
    } else {
      const result = await resetAccountTotp({ actionGrant }, options);
      if (signal.aborted) return;
      if (!result.ok) return result;
      const path = recoveryPath(result.data.enrollLink);
      if (!path) return adaptApiError({ kind: 'http', status: 200, locale });
      setAccount(undefined);
      setRecovery(path);
      closeDialog();
    }
  }

  const description = intent?.purpose === 'LOGIN_MODE'
    ? intent.passwordlessEnabled ? copy.enableDescription : copy.disableDescription
    : intent?.purpose === 'PASSWORD' ? copy.passwordDescription : copy.resetDescription;

  return (
    <div className={styles.page} lang={locale} data-testid="account-page">
      <h1>{copy.title}</h1>
      {recovery ? (
        <section className={styles.panel}>
          <h2>{copy.continueTitle}</h2>
          <p>{copy.continueDescription}</p>
          <a ref={continueLink} className="pj-button" href={recovery} data-testid="account-continue-setup">{copy.continueSetup}</a>
        </section>
      ) : account ? (
        <div className={styles.columns}>
          <section aria-labelledby="account-security-heading" className={styles.panel}>
            <h2 id="account-security-heading">{copy.security}</h2>
            <div className={styles.stack}>
              <label className={styles.switch}>
                <input type="checkbox" role="switch" data-testid="login-mode-toggle" aria-describedby="account-mode-hint"
                  checked={account.passwordlessEnabled} disabled={!account.totpEnabled}
                  onChange={(event) => setIntent({ purpose: 'LOGIN_MODE', passwordlessEnabled: event.currentTarget.checked })} />
                {copy.passwordless}
              </label>
              <p id="account-mode-hint">{copy.modeHint}</p>
            </div>
            {account.totpEnabled ? (
              <div className={styles.actions}>
                <Button variant="secondary" data-testid="change-password"
                  onClick={() => setIntent({ purpose: 'PASSWORD' })}>{copy.changePassword}</Button>
                <Button variant="secondary" data-testid="change-authenticator"
                  onClick={() => setIntent({ purpose: 'TOTP_RESET' })}>{copy.changeAuthenticator}</Button>
              </div>
            ) : <a className={styles.link} href={AUTH_ROUTES.enroll.path}>{copy.setUpAuthenticator}</a>}
          </section>
          <aside className={styles.panel} aria-labelledby="account-summary-heading">
            <h2 id="account-summary-heading">{copy.summary}</h2>
            <dl className={styles.summary}>
              {account.name && <div><dt>{copy.name}</dt><dd data-testid="account-name">{account.name}</dd></div>}
              <div><dt>{copy.email}</dt><dd data-testid="account-email">{account.email}</dd></div>
              <div><dt>{copy.role}</dt><dd>{account.role}</dd></div>
              <div><dt>{copy.signInMode}</dt><dd>{account.passwordlessEnabled ? copy.authenticatorOnly : copy.passwordAndAuthenticator}</dd></div>
            </dl>
          </aside>
        </div>
      ) : (
        <section className={styles.panel}>
          <Status tone={error ? 'error' : 'loading'} prefix={error ? copy.loadError : copy.loadingTitle}>
            {error || copy.loading}
          </Status>
          {error && <Button variant="secondary" onClick={() => {
            setError('');
            setReadVersion((version) => version + 1);
          }}>{copy.tryAgain}</Button>}
        </section>
      )}
      {intent && (
        <ReauthDialog locale={locale} purpose={intent.purpose} description={description} onClose={closeDialog}
          onSessionLost={goToLogin} onAccountRead={setAccount}
          rateLimit={reauthRateLimit} onRateLimitChange={setReauthRateLimit}
          fields={intent.purpose === 'PASSWORD' && (
            <Input name="newPassword" label={copy.newPassword} description={copy.passwordHint} type="password"
              autoComplete="new-password" minLength={12} maxLength={200} required data-testid="account-new-password" />
          )}
          onConfirm={(grant, signal, form) => confirm(intent, grant, signal, form)} />
      )}
    </div>
  );
}
