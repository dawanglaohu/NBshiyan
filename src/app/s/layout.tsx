import type { Metadata } from 'next';
import { Manrope } from 'next/font/google';
import { headers } from 'next/headers';
import { localeFromAcceptLanguage } from '@/lib/shared-design/resolve';
import '../globals.css';

export const dynamic = 'force-dynamic';

const manrope = Manrope({ subsets: ['latin', 'cyrillic'], display: 'swap', variable: '--font-sans' });

export const metadata: Metadata = {
  title: 'Custom Packaging Design | PackJoyU',
  robots: { index: false, follow: false },
};

export default async function ShortlinkRootLayout({ children }: { children: React.ReactNode }) {
  let lang: 'en' | 'ru' = 'en';
  try {
    const h = await headers();
    lang = localeFromAcceptLanguage(h.get('accept-language'));
  } catch {
    lang = 'en';
  }
  return (
    <html lang={lang} className={manrope.variable}>
      <body>{children}</body>
    </html>
  );
}
