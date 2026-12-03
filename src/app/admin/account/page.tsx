import { cookies, headers } from 'next/headers';
import AccountContainer from '@/components/admin/account/AccountContainer';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import styles from './account.module.css';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';

export default async function AccountPage() {
  const { roles, path } = ADMIN_ROUTES.account;
  const gate = await enforceAdminPage(roles, path);
  if (!gate.ok) return gate.notice;
  const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
  const locale = resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  const { path: devicesPath, entryId } = ADMIN_ROUTES.devices;
  const { title } = (locale === 'ru' ? ruMessages : enMessages).AdminDevices;
  return (
    <div className={styles.page} lang={locale}>
      <AccountContainer locale={locale} />
      <div>
        <a className="pj-button" data-variant="secondary" href={devicesPath} data-testid={entryId}>{title}</a>
      </div>
    </div>
  );
}
