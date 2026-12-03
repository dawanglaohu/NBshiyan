'use client';

import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { Button, Dialog, Input } from '@/components/ui';
import { getAccount, postReauth } from '@/lib/client/account';
import type { ClientApiFailure, ClientLocale } from '@/lib/client/api-errors';
import { ReauthRequestSchema, type ActionGrantDTO, type ActionPurpose, type AccountDTO } from '@/lib/contracts/account';
import { AUTH_ROUTES } from '@/lib/navigation/routes';
import styles from '@/app/admin/account/account.module.css';

export type ReauthRateLimit = { retryAt: number; message: string };

type Props = {
  locale: ClientLocale;
  purpose: ActionPurpose;
  targetId?: string;
  description: string;
  fields?: ReactNode;
  onClose: () => void;
  onSessionLost: () => void;
  rateLimit: ReauthRateLimit | null;
  onRateLimitChange: (limit: ReauthRateLimit | null) => void;
  onAccountRead?: (account: AccountDTO | undefined) => void;
  onConfirm: (actionGrant: string, signal: AbortSignal, form: FormData) => Promise<ClientApiFailure | undefined>;
};

type Step = 'verify' | 'confirm' | 'check-verification' | 'check-change' | 'checked' | 'signed-out';

export function outcomeUnknown(failure: ClientApiFailure): boolean {
  const status = failure.status;
  return failure.action === 'unconfirmed' || status === 408
    || (status !== undefined && (status >= 500 || (status >= 200 && status < 300)));
}

/** Each opening owns one immutable purpose and target. Mount a new dialog for a new action. */
export default function ReauthDialog({
  locale, purpose, targetId, description, fields, onClose, onSessionLost, rateLimit, onRateLimitChange, onAccountRead, onConfirm,
}: Props) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminAccount;
  const [step, setStep] = useState<Step>(rateLimit ? 'check-verification' : 'verify');
  const [error, setError] = useState(rateLimit?.message ?? '');
  const [codeUsed, setCodeUsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retryAt, setRetryAt] = useState(rateLimit?.retryAt ?? 0);
  const formRef = useRef<HTMLFormElement>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const active = useRef<AbortController | null>(null);
  const grant = useRef<ActionGrantDTO | null>(null);
  const closeRef = useRef(onClose);

  function discard() {
    formRef.current?.reset();
    grant.current = null;
    active.current?.abort();
    active.current = null;
  }

  useEffect(() => { closeRef.current = onClose; }, [onClose]);

  useEffect(() => {
    function onPageHide() {
      discard();
      flushSync(() => closeRef.current());
    }
    window.addEventListener('pagehide', onPageHide);
    return () => {
      window.removeEventListener('pagehide', onPageHide);
      discard();
    };
  }, []);

  useEffect(() => {
    if (error) errorRef.current?.focus();
    else if (step === 'confirm') {
      (formRef.current?.querySelector('input') ?? confirmRef.current)?.focus();
    }
  }, [error, step]);

  useEffect(() => {
    if (retryAt === 0) return;
    const timer = window.setTimeout(() => setRetryAt(0), Math.max(0, retryAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [retryAt]);

  const expireGrant = useCallback(() => {
    grant.current = null;
    formRef.current?.reset();
    setStep('verify');
    setError(copy.verifyAgain);
  }, [copy.verifyAgain]);

  useEffect(() => {
    if (step !== 'confirm' || !grant.current) return;
    const timer = window.setTimeout(() => {
      if (grant.current) expireGrant();
    }, Math.max(0, Date.parse(grant.current.expiresAt) - Date.now()));
    return () => window.clearTimeout(timer);
  }, [step, expireGrant]);

  function close() {
    if (active.current && step === 'confirm') return;
    discard();
    if (step === 'signed-out') onSessionLost();
    else onClose();
  }

  async function run(work: (signal: AbortSignal) => Promise<void>) {
    if (active.current || retryAt) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    setCodeUsed(false);
    try {
      await work(controller.signal);
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  function showFailure(failure: ClientApiFailure, unknown: 'check-verification' | 'check-change') {
    if (failure.action === 'login') {
      onSessionLost();
    } else if (outcomeUnknown(failure)) {
      setStep(unknown);
      setError(unknown === 'check-change' ? copy.changeUnconfirmed : copy.verificationUnconfirmed);
    } else {
      setStep('verify');
      const used = failure.code === 'bad_credentials'
        && failure.fieldErrors?.totp === 'Wait for the next authenticator code.';
      setCodeUsed(used);
      setError(used ? copy.nextCode : failure.code === 'action_grant_invalid' ? copy.verifyAgain : failure.text);
      if (failure.action === 'wait' && failure.retryAfterMs) setRetryAt(Date.now() + failure.retryAfterMs);
    }
  }

  function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || retryAt) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const request = ReauthRequestSchema.safeParse({
      purpose, ...(targetId === undefined ? {} : { targetId }),
      password: values.get('password'), totp: values.get('totp'),
    });
    form.reset();
    if (!request.success) {
      setError(copy.requiredFactors);
      return;
    }
    void run(async (signal) => {
      const result = await postReauth(request.data, { locale, signal });
      if (signal.aborted) return;
      if (!result.ok) {
        if (result.status === 429) {
          const limit = { retryAt: Date.now() + (result.retryAfterMs ?? 0), message: result.text };
          onRateLimitChange(limit);
          setRetryAt(limit.retryAt);
          setStep('check-verification');
          setError(limit.message);
        } else {
          showFailure(result, 'check-verification');
        }
        return;
      }
      if (result.data.purpose !== purpose || Date.parse(result.data.expiresAt) <= Date.now()) {
        expireGrant();
        return;
      }
      grant.current = result.data;
      setStep('confirm');
    });
  }

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || retryAt) return;
    const form = event.currentTarget;
    const authorization = grant.current;
    if (!authorization || authorization.purpose !== purpose || Date.parse(authorization.expiresAt) <= Date.now()) {
      expireGrant();
      return;
    }
    const values = new FormData(form);
    form.reset();
    grant.current = null;
    void run(async (signal) => {
      const failure = await onConfirm(authorization.token, signal, values);
      if (!signal.aborted && failure) showFailure(failure, 'check-change');
    });
  }

  function checkAccount() {
    void run(async (signal) => {
      const result = await getAccount({ locale, signal });
      if (signal.aborted) return;
      if (result.ok) {
        onAccountRead?.(result.data);
        if (rateLimit) onRateLimitChange(null);
        const checkingVerification = step === 'check-verification';
        setStep(checkingVerification ? 'verify' : 'checked');
        setError(checkingVerification ? copy.nextCode : copy.checked);
      } else if (result.action === 'login' || result.status === 401) {
        if (rateLimit) {
          onSessionLost();
          return;
        }
        onAccountRead?.(undefined);
        setStep('signed-out');
        setError(copy.checkedSignedOut);
      } else {
        setError(result.text);
      }
    });
  }

  return (
    <Dialog open title={copy.verifyTitle} description={description} closeLabel={copy.close}
      onClose={close} className={styles.dialog} data-testid="reauth-dialog" aria-busy={busy || undefined}>
      {error && <p ref={errorRef} className={styles.feedback} role="alert" tabIndex={-1}>{error}</p>}
      {step === 'verify' && (
        <form key="verify" ref={formRef} onSubmit={verify} className={styles.stack}>
          <Input name="password" label={copy.currentPassword} type="password" autoComplete="current-password"
            maxLength={200} required disabled={busy} data-testid="reauth-password" />
          <Input name="totp" label={copy.totp} inputMode="numeric" autoComplete="one-time-code"
            pattern="[0-9]{6}" maxLength={6} required disabled={busy} error={codeUsed ? copy.nextCode : undefined}
            data-testid="reauth-totp" />
          <Button type="submit" busy={busy} busyLabel={copy.verifying} disabled={retryAt > 0} data-testid="reauth-submit">
            {copy.verify}
          </Button>
          <a className={styles.link} href={AUTH_ROUTES.recovery.path}>{copy.forgotPassword}</a>
        </form>
      )}
      {step === 'confirm' && (
        <form key="confirm" ref={formRef} onSubmit={confirm} className={styles.stack}>
          <fieldset disabled={busy} className={styles.stack}>
            {fields}
            <Button ref={confirmRef} type="submit" busy={busy} busyLabel={copy.saving} data-testid="reauth-confirm">
              {copy.confirm}
            </Button>
          </fieldset>
        </form>
      )}
      {(step === 'check-verification' || step === 'check-change') && (
        <Button busy={busy} busyLabel={copy.loading} disabled={retryAt > 0}
          onClick={checkAccount} data-testid="account-check-result">
          {copy.checkSettings}
        </Button>
      )}
      {step === 'signed-out' && <a className={styles.link} href={AUTH_ROUTES.login.path}>{copy.signIn}</a>}
    </Dialog>
  );
}
