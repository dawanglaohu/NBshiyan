import { cookies, headers } from 'next/headers';
import AccountContainer from '@/components/admin/account/AccountContainer';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';

export default async function AccountPage() {
  const { roles, path } = ADMIN_ROUTES.account;
  const access = await enforceAdminPage(roles, path);
  if (!access.ok) return access.notice;
  const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
  const locale = resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  return <AccountContainer locale={locale} />;
}
