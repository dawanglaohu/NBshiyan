import type { Metadata } from 'next';
import { Manrope } from 'next/font/google';
import { cookies, headers } from 'next/headers';
import enMessages from '../../../messages/en.json';
import ruMessages from '../../../messages/ru.json';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import './login.css';

// 自定义后台登录页。不放在 /admin 下，避免未登录时被后台 layout 再送去登录。
// 不收录、不缓存、不带 Referer：noindex + next.config 的 X-Robots-Tag / no-store / Referrer-Policy。
export const dynamic = 'force-dynamic';

const manrope = Manrope({ subsets: ['latin', 'cyrillic'], display: 'swap', variable: '--font-sans' });

async function currentLoginLocale() {
  try {
    const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
    return resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  } catch {
    return 'en' as const;
  }
}

export async function generateMetadata(): Promise<Metadata> {
  const lang = await currentLoginLocale();
  const copy = lang === 'ru' ? ruMessages.AdminLogin : enMessages.AdminLogin;
  return {
    title: copy.metaTitle,
    robots: { index: false, follow: false },
    referrer: 'no-referrer',
  };
}

export default async function AdminLoginLayout({ children }: { children: React.ReactNode }) {
  const lang = await currentLoginLocale();
  return (
    <html lang={lang} className={manrope.variable}>
      <body style={{ margin: 0 }}>{children}</body>
    </html>
  );
}
