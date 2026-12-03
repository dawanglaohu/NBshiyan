import { cookies, headers } from 'next/headers';
import DevicesContainer from '@/components/admin/account/DevicesContainer';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';

export default async function DevicesPage() {
  const { roles, path } = ADMIN_ROUTES.devices;
  const gate = await enforceAdminPage(roles, path);
  if (!gate.ok) return gate.notice;
  const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
  const locale = resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  return <DevicesContainer locale={locale} />;
}
