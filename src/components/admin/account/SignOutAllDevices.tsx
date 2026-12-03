'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { Button, Dialog, Status } from '@/components/ui';
import { getAccount, logoutAllDevices } from '@/lib/client/account';
import type { ClientApiFailure, ClientLocale } from '@/lib/client/api-errors';
import type { AccountDTO } from '@/lib/contracts/account';
import styles from '@/app/admin/account/account.module.css';
import ReauthDialog, { type ReauthRateLimit } from './ReauthDialog';

type Props = {
  locale: ClientLocale;
  disabled: boolean;
  onSessionLost: () => void;
  rateLimit: ReauthRateLimit | null;
  onRateLimitChange: (limit: ReauthRateLimit | null) => void;
};

function hasUnknownOutcome(failure: ClientApiFailure) {
  const { status } = failure;
  return failure.action === 'unconfirmed' || status === 408
    || (status !== undefined && (status >= 500 || (status >= 200 && status < 300)));
}

export default function SignOutAllDevices({ locale, disabled, onSessionLost, rateLimit, onRateLimitChange }: Props) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminDevices;
  const [step, setStep] = useState<'impact' | 'reauth' | null>(null);
  const [unconfirmed, setUnconfirmed] = useState(false);
  const statusRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setStep(null), []);

  useEffect(() => {
    if (unconfirmed && !step) statusRef.current?.focus();
  }, [unconfirmed, step]);

  function afterAccountRead(account: AccountDTO | undefined) {
    if (!account) onSessionLost();
    else if (unconfirmed) close();
  }

  async function confirm(actionGrant: string, signal: AbortSignal) {
    const result = await logoutAllDevices({ actionGrant }, { locale, signal });
    if (signal.aborted) return;
    if (result.ok || result.action === 'login' || result.code === 'account_disabled') {
      onSessionLost();
      return;
    }
    if (!hasUnknownOutcome(result)) return result;

    // The write may have committed even if the browser never received the cookie deletion.
    const account = await getAccount({ locale, signal });
    if (signal.aborted) return;
    if (!account.ok && (account.status === 401 || account.action === 'login' || account.code === 'account_disabled')) {
      onSessionLost();
      return;
    }
    setUnconfirmed(true);
    if (account.ok) {
      close();
      return;
    }
    // The shared dialog offers another safe account read when the first one failed.
    return result;
  }

  return (
    <>
      <div>
        <Button variant="secondary" disabled={disabled} data-testid="devices-signout-all"
          onClick={() => { setUnconfirmed(false); setStep('impact'); }}>
          {copy.signOutAll}
        </Button>
      </div>
      {unconfirmed && !step && (
        <div ref={statusRef} tabIndex={-1} data-testid="devices-signout-all-unconfirmed">
          <Status tone="warning" prefix={copy.signOutAllUnconfirmed}>{copy.signOutAllCheckDevices}</Status>
        </div>
      )}
      {step === 'impact' && (
        <Dialog open title={copy.signOutAll} description={copy.signOutAllDescription} closeLabel={copy.signOutAllCancel}
          onClose={close} className={styles.dialog} data-testid="devices-signout-all-impact">
          <Button data-testid="devices-signout-all-verify" onClick={() => setStep('reauth')}>{copy.signOutAllVerify}</Button>
        </Dialog>
      )}
      {step === 'reauth' && (
        <ReauthDialog locale={locale} purpose="LOGOUT_ALL" description={copy.signOutAllDescription}
          rateLimit={rateLimit} onRateLimitChange={onRateLimitChange}
          onClose={close} onSessionLost={onSessionLost} onAccountRead={afterAccountRead} onConfirm={confirm} />
      )}
    </>
  );
}
