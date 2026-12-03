import { useId } from 'react';
import enMessages from '../../../../messages/en.json';
import { Button } from '@/components/ui';
import type { DeviceDTO } from '@/lib/contracts/account';
import styles from '@/app/admin/account/devices/devices.module.css';

export default function DeviceRow({ device, copy, formatDate, busy, onRevoke }: {
  device: DeviceDTO;
  copy: typeof enMessages.AdminDevices;
  formatDate: Intl.DateTimeFormat;
  busy: boolean;
  onRevoke: (device: DeviceDTO) => void;
}) {
  const heading = useId();
  const label = device.deviceLabel ?? copy.unknownDevice;

  return (
    <li className={styles.row} data-testid={`device-row-${device.id}`}>
      <div className={styles.details}>
        <div>
          <h2 id={heading}>{label}</h2>
          {device.current && <p><strong>{copy.currentDevice}</strong></p>}
        </div>
        <dl className={styles.details}>
          <div>
            <dt>{copy.expiresAt}</dt>
            <dd><time dateTime={device.effectiveExpiresAt}>{formatDate.format(new Date(device.effectiveExpiresAt))}</time></dd>
          </div>
          {device.revokedAt && (
            <div>
              <dt>{copy.revokedAt}</dt>
              <dd><time dateTime={device.revokedAt}>{formatDate.format(new Date(device.revokedAt))}</time></dd>
            </div>
          )}
        </dl>
      </div>
      {!device.revokedAt && (
        <Button id={heading + '-revoke'} variant="secondary" disabled={busy}
          aria-labelledby={`${heading}-revoke ${heading}`} data-testid={`device-revoke-${device.id}`}
          onClick={() => onRevoke(device)}>{copy.revoke}</Button>
      )}
    </li>
  );
}
