'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import { Button, Status } from '@/components/ui';
import { getAccountDevices, revokeAccountDevice } from '@/lib/client/account';
import { adaptApiError, type ClientLocale } from '@/lib/client/api-errors';
import type { AccountDTO, DeviceDTO, DevicePageDTO } from '@/lib/contracts/account';
import { ADMIN_ROUTES, AUTH_ROUTES } from '@/lib/navigation/routes';
import accountStyles from '@/app/admin/account/account.module.css';
import styles from '@/app/admin/account/devices/devices.module.css';
import DeviceRow from './DeviceRow';
import ReauthDialog, { type ReauthRateLimit } from './ReauthDialog';
import SignOutAllDevices from './SignOutAllDevices';

export default function DevicesContainer({ locale }: { locale: ClientLocale }) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminDevices;
  const formatDate = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' });
  const [devices, setDevices] = useState<DevicePageDTO>();
  const [intent, setIntent] = useState<DeviceDTO>();
  const [rateLimit, setRateLimit] = useState<ReauthRateLimit | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ text: string; cursor?: string }>();
  const [revoked, setRevoked] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const pendingRead = useRef<AbortController | null>(null);
  const resultStatus = useRef<HTMLDivElement>(null);
  const closeDialog = useCallback(() => setIntent(undefined), []);

  const goToLogin = useCallback(() => {
    pendingRead.current?.abort();
    setIntent(undefined);
    setDevices(undefined);
    setSignedOut(true);
    window.location.replace(AUTH_ROUTES.login.path);
  }, []);

  const read = useCallback(async (cursor?: string) => {
    if (pendingRead.current) return;
    const controller = new AbortController();
    pendingRead.current = controller;
    setLoading(true);
    setError(undefined);
    const result = await getAccountDevices(cursor, { locale, signal: controller.signal });
    if (controller.signal.aborted) return;
    pendingRead.current = null;
    setLoading(false);
    if (!result.ok) {
      if (result.action === 'login' || result.code === 'account_disabled') goToLogin();
      else setError({ text: result.text, cursor });
      return;
    }
    setDevices((previous) => {
      if (!cursor || !previous) return result.data;
      const items = new Map(previous.items.map((item) => [item.id, item]));
      for (const item of result.data.items) items.set(item.id, item);
      return { ...result.data, items: [...items.values()] };
    });
  }, [goToLogin, locale]);

  useEffect(() => {
    void read();
    return () => {
      pendingRead.current?.abort();
      pendingRead.current = null;
    };
  }, [read]);

  useEffect(() => {
    if (revoked) resultStatus.current?.focus();
  }, [revoked]);

  function afterAccountRead(account: AccountDTO | undefined) {
    if (!account) goToLogin();
    else void read();
  }

  async function confirm(device: DeviceDTO, actionGrant: string, signal: AbortSignal) {
    const result = await revokeAccountDevice(device.id, { actionGrant }, { locale, signal });
    if (signal.aborted) return;
    if (!result.ok) {
      if (result.code === 'account_disabled') goToLogin();
      else return result;
      return;
    }
    const { id, revokedAt } = result.data;
    if (id !== device.id) return adaptApiError({ kind: 'http', status: 200, locale, audience: 'admin' });
    if (device.current) {
      goToLogin();
      return;
    }
    setDevices((previous) => previous && {
      ...previous,
      items: previous.items.map((item) => item.id === id ? { ...item, revokedAt } : item),
    });
    setRevoked(true);
    closeDialog();
  }

  if (signedOut) return null;

  return (
    <div className={`${accountStyles.page} ${styles.page}`} lang={locale} data-testid="devices-page">
      <div className={styles.header}>
        <h1>{copy.title}</h1>
        <a className="pj-button" data-variant="secondary" href={ADMIN_ROUTES.account.path}>{copy.back}</a>
      </div>
      <section className={styles.panel} aria-label={copy.title} data-testid="device-list-panel">
        <SignOutAllDevices locale={locale} disabled={loading || !devices || !!intent}
          onSessionLost={goToLogin} rateLimit={rateLimit} onRateLimitChange={setRateLimit} />
        {revoked && <div ref={resultStatus} tabIndex={-1}><Status tone="success" prefix={copy.revoked}>{copy.revokedNotice}</Status></div>}
        {loading && !devices && <Status tone="loading" prefix={copy.loading}>{copy.loadingDetail}</Status>}
        {error && <Status tone="error" prefix={copy.loadError} urgent>{error.text}</Status>}
        {devices?.items.length === 0 && <Status tone="empty" prefix={copy.empty}>{copy.emptyDetail}</Status>}
        {devices && devices.items.length > 0 && (
          <ul className={styles.list} role="list" aria-label={copy.title} data-testid="device-list">
            {devices.items.map((device) => (
              <DeviceRow key={device.id} device={device} copy={copy} formatDate={formatDate} busy={loading || !!intent}
                onRevoke={(target) => { setRevoked(false); setIntent(target); }} />
            ))}
          </ul>
        )}
        {(error || devices?.nextCursor) && (
          <Button className={styles.action} variant="secondary" busy={loading} busyLabel={copy.loading}
            disabled={!!intent} data-testid="device-load-more"
            onClick={() => { void read(error ? error.cursor : devices?.nextCursor ?? undefined); }}>{error ? copy.retry : copy.more}</Button>
        )}
      </section>
      {intent && (
        <ReauthDialog locale={locale} purpose="DEVICE_REVOKE" targetId={intent.id}
          description={intent.current ? copy.revokeCurrentDescription : copy.revokeOtherDescription}
          onClose={closeDialog} onSessionLost={goToLogin} onAccountRead={afterAccountRead}
          rateLimit={rateLimit} onRateLimitChange={setRateLimit}
          onConfirm={(grant, signal) => confirm(intent, grant, signal)} />
      )}
    </div>
  );
}
