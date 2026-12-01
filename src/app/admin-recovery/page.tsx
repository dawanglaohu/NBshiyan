import { cookies, headers } from 'next/headers';
import RecoveryWizard from '@/components/admin/auth/RecoveryWizard';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';

export default async function AdminRecoveryPage() {
  const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
  const locale = resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  return <RecoveryWizard locale={locale} />;
}
