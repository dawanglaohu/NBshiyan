'use client';

import { useEffect, useId, useRef } from 'react';
import { Button, Input } from '@/components/ui';
import type { ClientLocale } from '@/lib/client/api-errors';
import type { RecoveryPermitDTO } from '@/lib/contracts/recovery';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';

export type RecoveryResult =
  | { email: string; permit: RecoveryPermitDTO }
  | { email: string; expired: true }
  | { email: string; until: number };

export default function RecoveryPermitResult({ locale, result, onDismiss, onReadStatus }: {
  locale: ClientLocale;
  result: RecoveryResult;
  onDismiss: () => void;
  onReadStatus: () => Promise<void>;
}) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminTargetRecovery;
  const issued = 'permit' in result;
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const focus = document.activeElement;
    if ('expired' in result && focus !== document.body && !heading.current?.parentElement?.contains(focus)) return;
    heading.current?.focus();
  }, [result]);

  if ('expired' in result) {
    return (
      <section className="adm-recovery-result" aria-labelledby={headingId} lang={locale} data-testid="recovery-permit-result">
        <h2 id={headingId} ref={heading} tabIndex={-1}>{copy.expired}</h2>
        <p>{result.email}</p>
        <div className="adm-recovery-actions">
          <Button variant="secondary" onClick={onDismiss}>{copy.returnToAccount}</Button>
        </div>
      </section>
    );
  }
  const deadline = new Date(issued ? result.permit.expiresAt : result.until);
  const formatted = new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium', timeStyle: 'medium', timeZone: 'UTC',
  }).format(deadline);

  return (
    <section className="adm-recovery-result" aria-labelledby={headingId} lang={locale} data-testid="recovery-permit-result">
      <h2 id={headingId} ref={heading} tabIndex={-1}>{issued ? copy.issued : copy.unknownTitle}</h2>
      <p>{result.email}</p>
      <p>{issued ? copy.oneTime : copy.unknown}</p>
      {issued && (
        <Input readOnly autoComplete="off" label={copy.token} value={result.permit.token}
          onFocus={(event) => event.currentTarget.select()} data-testid="recovery-permit-token" />
      )}
      <p>{issued ? copy.expires : copy.retryAfter}{' '}
        <time dateTime={deadline.toISOString()} data-testid="recovery-permit-deadline">{formatted}</time>
      </p>
      <div className="adm-recovery-actions">
        {!issued && <Button variant="secondary" onClick={() => void onReadStatus()}>{copy.checkStatus}</Button>}
        <Button variant="secondary" onClick={onDismiss} data-testid="recovery-permit-dismiss">{copy.close}</Button>
      </div>
    </section>
  );
}
