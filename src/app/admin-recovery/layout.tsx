import type { Metadata } from 'next';
import { Manrope } from 'next/font/google';
import { cookies, headers } from 'next/headers';
import enMessages from '../../../messages/en.json';
import ruMessages from '../../../messages/ru.json';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import '../admin-login/login.css';
import './recovery.css';

export const dynamic = 'force-dynamic';

const manrope = Manrope({ subsets: ['latin', 'cyrillic'], display: 'swap', variable: '--font-sans' });

async function currentLocale() {
  const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
  return resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
}

export async function generateMetadata(): Promise<Metadata> {
  const locale = await currentLocale();
  const copy = locale === 'ru' ? ruMessages.AdminRecovery : enMessages.AdminRecovery;
  return {
    title: copy.metaTitle,
    robots: { index: false, follow: false },
    referrer: 'no-referrer',
  };
}

export default async function AdminRecoveryLayout({ children }: { children: React.ReactNode }) {
  const locale = await currentLocale();
  return (
    <html lang={locale} className={manrope.variable}>
      <body style={{ margin: 0 }}>{children}</body>
    </html>
  );
}
