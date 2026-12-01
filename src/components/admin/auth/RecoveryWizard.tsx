'use client';

import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { flushSync } from 'react-dom';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { Button, Input, Select, Status } from '@/components/ui';
import { qrSvgDataUrl } from '@/lib/admin/enroll-qr';
import type { ClientApiFailure, ClientLocale } from '@/lib/client/api-errors';
import { confirmRecovery, enrollRecovery, startRecovery } from '@/lib/client/recovery';
import {
  RecoveryConfirmRequestSchema,
  RecoveryStartRequestSchema,
  type RecoveryCompleteDTO,
  type RecoveryEnrollDTO,
  type RecoveryStateDTO,
} from '@/lib/contracts';
import { AUTH_ROUTES } from '@/lib/navigation/routes';

type Step =
  | { kind: 'entry' }
  | { kind: 'resume'; expiresAt?: RecoveryStateDTO['expiresAt'] }
  | { kind: 'setup'; data: RecoveryEnrollDTO }
  | { kind: 'expired' }
  | { kind: 'unconfirmed' }
  | { kind: 'complete'; data: RecoveryCompleteDTO };

type CredentialChoice = 'RECOVERY_CODE' | 'PERMIT' | 'NONE';
type Operation = 'start' | 'enroll' | 'confirm';

function outcomeUnknown(failure: ClientApiFailure) {
  const status = failure.status;
  return failure.action === 'unconfirmed'
    || status === 408
    || (status !== undefined && (status >= 500 || (status >= 200 && status < 300)));
}

export default function RecoveryWizard({ locale }: { locale: ClientLocale }) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminRecovery;
  const [step, setStep] = useState<Step>({ kind: 'entry' });
  const [choice, setChoice] = useState<CredentialChoice>('RECOVERY_CODE');
  const [email, setEmail] = useState('');
  const [credential, setCredential] = useState('');
  const [totp, setTotp] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<Operation | null>(null);
  const [retryAt, setRetryAt] = useState(0);
  const active = useRef<AbortController | null>(null);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const expiresAt = step.kind === 'setup' ? step.data.expiresAt : step.kind === 'resume' ? step.expiresAt : undefined;
  const waiting = retryAt > 0;
  const uri = step.kind === 'setup' ? step.data.otpauthUri : undefined;
  const qr = useMemo(() => uri && qrSvgDataUrl(uri), [uri]);

  function clearSecrets() {
    active.current?.abort();
    active.current = null;
    setStep({ kind: 'entry' });
    setChoice('RECOVERY_CODE');
    setEmail('');
    setCredential('');
    setTotp('');
    setError('');
    setBusy(null);
    setRetryAt(0);
  }

  useEffect(() => {
    const hide = () => flushSync(clearSecrets);
    window.addEventListener('pagehide', hide);
    return () => {
      window.removeEventListener('pagehide', hide);
      active.current?.abort();
      active.current = null;
    };
  }, []);

  useEffect(() => {
    stepHeading.current?.focus();
  }, [step.kind]);

  useEffect(() => {
    if (retryAt === 0) return;
    const timer = window.setTimeout(() => setRetryAt(0), Math.max(0, retryAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [retryAt]);

  useEffect(() => {
    if (!expiresAt || busy) return;
    const timer = window.setTimeout(() => {
      setTotp('');
      setError('');
      setStep({ kind: 'expired' });
    }, Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => window.clearTimeout(timer);
  }, [expiresAt, busy]);

  async function run(operation: Operation, perform: (signal: AbortSignal) => Promise<void>) {
    if (active.current || waiting) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(operation);
    setError('');
    try {
      await perform(controller.signal);
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(null);
      }
    }
  }

  function showFailure(failure: ClientApiFailure, operation: Operation) {
    if (failure.status === 429 && failure.retryAfterMs) {
      setRetryAt(Date.now() + failure.retryAfterMs);
    }
    if (operation !== 'start' && failure.code === 'recovery_expired') {
      setStep({ kind: 'expired' });
      return;
    }
    if (operation === 'enroll' && failure.status === 401) {
      if (step.kind === 'entry') setError(copy.noSession);
      else setStep({ kind: 'expired' });
      return;
    }
    if (operation === 'start' && outcomeUnknown(failure)) {
      setStep({ kind: 'resume' });
      setEmail('');
      setError(copy.startUnconfirmed);
      return;
    }
    if (operation === 'confirm' && outcomeUnknown(failure)) {
      setStep({ kind: 'unconfirmed' });
      return;
    }
    if (failure.code === 'bad_credentials' || (operation === 'start' && failure.status === 401)) {
      setError(operation === 'start' ? copy.startRejected : copy.totpRejected);
      return;
    }
    setError(failure.text);
  }

  function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || waiting || choice === 'NONE') return;
    const input = RecoveryStartRequestSchema.safeParse({
      email: email.trim(),
      credentialKind: choice,
      credential: credential.trim(),
    });
    if (!input.success) {
      setError(copy.invalidCredential);
      return;
    }
    setCredential('');
    void run('start', async (signal) => {
      const result = await startRecovery(input.data, { signal, locale });
      if (signal.aborted) return;
      if (result.ok) {
        setStep({ kind: 'resume', expiresAt: result.data.expiresAt });
        setEmail('');
      } else {
        showFailure(result, 'start');
      }
    });
  }

  function enroll() {
    void run('enroll', async (signal) => {
      const result = await enrollRecovery({ signal, locale });
      if (signal.aborted) return;
      if (result.ok) {
        setEmail('');
        setCredential('');
        setStep({ kind: 'setup', data: result.data });
      } else {
        showFailure(result, 'enroll');
      }
    });
  }

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || waiting || step.kind !== 'setup') return;
    const input = RecoveryConfirmRequestSchema.safeParse({ totp });
    if (!input.success) {
      setError(copy.invalidTotp);
      return;
    }
    setTotp('');
    void run('confirm', async (signal) => {
      const result = await confirmRecovery(input.data, { signal, locale });
      if (signal.aborted) return;
      if (result.ok) setStep({ kind: 'complete', data: result.data });
      else showFailure(result, 'confirm');
    });
  }

  const continueButton = (
    <Button
      variant={step.kind === 'entry' ? 'secondary' : 'primary'}
      data-testid="recovery-continue"
      onClick={enroll}
      busy={busy === 'enroll'}
      busyLabel={copy.loading}
      disabled={busy !== null || waiting}
    >
      {copy.continueSetup}
    </Button>
  );

  return (
    <main className="lg-wrap">
      <article className="lg-card recovery-card" aria-labelledby="recovery-title">
        <header className="lg-head">
          <p className="lg-brand">PackJoy<i>U</i></p>
          <h1 id="recovery-title" className="lg-title">{copy.title}</h1>
        </header>

        {expiresAt && (
          <p>
            {copy.restricted}{' '}
            <time dateTime={expiresAt} data-testid="recovery-expiry">
              {new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'long' }).format(new Date(expiresAt))}
            </time>
          </p>
        )}

        {error && <Status tone="error" prefix={copy.notice} urgent>{error}</Status>}
        {waiting && <p role="status">{copy.wait}</p>}

        {step.kind === 'entry' && (
          <section className="recovery-step">
            <p>{copy.choose}</p>
            <form className="recovery-form" onSubmit={start} autoComplete="off">
              <Select
                label={copy.method}
                value={choice}
                disabled={busy !== null}
                onChange={(event) => {
                  const value = event.target.value;
                  if (value !== 'RECOVERY_CODE' && value !== 'PERMIT' && value !== 'NONE') return;
                  setChoice(value);
                  setCredential('');
                  setError('');
                }}
              >
                <option value="RECOVERY_CODE">{copy.recoveryCode}</option>
                <option value="PERMIT">{copy.permit}</option>
                <option value="NONE">{copy.noMaterials}</option>
              </Select>
              {choice === 'NONE' ? (
                <p role="status">{copy.ownerHelp}</p>
              ) : (
                <>
                  <Input label={copy.email} type="email" maxLength={254} required value={email} onChange={(event) => setEmail(event.target.value)} disabled={busy !== null} />
                  <Input
                    label={choice === 'RECOVERY_CODE' ? copy.recoveryCode : copy.permit}
                    value={credential}
                    onChange={(event) => setCredential(event.target.value)}
                    maxLength={43}
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    disabled={busy !== null}
                  />
                  <Button type="submit" data-testid="recovery-start" busy={busy === 'start'} busyLabel={copy.loading} disabled={busy !== null || waiting}>
                    {copy.start}
                  </Button>
                </>
              )}
            </form>
            {choice !== 'NONE' && continueButton}
          </section>
        )}

        {step.kind === 'resume' && (
          <section className="recovery-step">
            <h2 tabIndex={-1} ref={stepHeading}>{copy.resumeTitle}</h2>
            {continueButton}
          </section>
        )}

        {step.kind === 'setup' && (
          <section className="recovery-step">
            <h2 tabIndex={-1} ref={stepHeading}>{copy.setupTitle}</h2>
            <p>{copy.scan}</p>
            {/* Generated in memory from the server URI. The image makes no remote request. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img className="recovery-qr" src={qr} width={176} height={176} alt={copy.qr} />
            <details className="recovery-manual">
              <summary>{copy.manual}</summary>
              <code className="recovery-uri" data-testid="recovery-uri">{step.data.otpauthUri}</code>
            </details>
            <form className="recovery-form" onSubmit={confirm} autoComplete="off">
              <Input
                label={copy.totp}
                value={totp}
                onChange={(event) => setTotp(event.target.value.replace(/[^0-9]/g, '').slice(0, 6))}
                inputMode="numeric"
                autoComplete="off"
                required
                disabled={busy !== null}
              />
              <Button type="submit" data-testid="recovery-confirm" busy={busy === 'confirm'} busyLabel={copy.loading} disabled={busy !== null || waiting}>
                {copy.confirm}
              </Button>
            </form>
          </section>
        )}

        {step.kind === 'expired' && (
          <section className="recovery-step">
            <h2 tabIndex={-1} ref={stepHeading}>{copy.expired}</h2>
            <p>{copy.expiredHelp}</p>
            <Button variant="secondary" data-testid="recovery-renew" onClick={() => {
              setEmail('');
              setChoice('RECOVERY_CODE');
              setError('');
              setStep({ kind: 'entry' });
            }}>
              {copy.renew}
            </Button>
          </section>
        )}

        {step.kind === 'unconfirmed' && (
          <section className="recovery-step">
            <h2 tabIndex={-1} ref={stepHeading}>{copy.confirmUnconfirmed}</h2>
            <p>{copy.verifyByLogin}</p>
          </section>
        )}

        {step.kind === 'complete' && (
          <section className="recovery-step" data-testid="recovery-result">
            <h2 tabIndex={-1} ref={stepHeading}>{copy.done}</h2>
            <p>{copy.saveCodes}</p>
            <ul className="recovery-codes" aria-label={copy.codesLabel} role="list">
              {step.data.recoveryCodes.map((code) => <li key={code}><code>{code}</code></li>)}
            </ul>
            <p>{copy.nextCode}</p>
          </section>
        )}

        <a className="lg-link recovery-return" data-testid="recovery-login" href={AUTH_ROUTES.login.path} onClick={clearSecrets}>
          {copy.returnToLogin}
        </a>
      </article>
    </main>
  );
}
