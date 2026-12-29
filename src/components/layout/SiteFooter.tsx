import { ChatButton } from '@/components/chat/ContactChatEntry';
import NextLink from 'next/link';
import { getLocale, getTranslations } from 'next-intl/server';
import { Link } from '@/i18n/navigation';
import { categoryProducts as products } from '@/data/categories';
import { categoryHref } from '@/lib/seo/categoryPages';
import { categoryPagesLive } from '@/lib/seo/mock';
import { AUTH_ROUTES, PUBLIC_ROUTES } from '@/lib/navigation/routes';
import LangLinks from './LangLink';
import CookieSettingsLink from '@/components/consent/CookieSettingsLink';
import '@/components/consent/consent-flat.css';

// 站点页脚（#65）：公司、品类、联系、隐私政策、语言切换
// #350 aboutVisible：显示规则同导航（服务端 layout 传入）
export default async function SiteFooter({ aboutVisible = false }: { aboutVisible?: boolean }) {
  const t = await getTranslations('Footer');
  const nav = await getTranslations('Nav');
  const names = await getTranslations('Products.names');
  const locale = (await getLocale()) === 'ru' ? 'ru' : 'en';
  const categoryLive = categoryPagesLive();
  return (
    <footer className="site-footer">
      <div className="container cols">
        <div>
          <span className="logo">Pack<i>Joy</i>U</span>
          <p>{t('about')}</p>
          <nav aria-label={t('resources')} style={{ marginTop: 16 }}>
            <h2>{t('resources')}</h2>
            <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
              <li style={{ padding: 0 }}>
                <Link href={PUBLIC_ROUTES.articles.path} data-testid="footer-guides-link" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44 }}>
                  {nav('guides')}
                </Link>
              </li>
              <li style={{ padding: 0 }}>
                <Link href={PUBLIC_ROUTES.boxCalculator.path} data-testid="footer-calculator-link" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44 }}>
                  {t('boxCalculator')}
                </Link>
              </li>
            </ul>
          </nav>
        </div>
        <nav aria-label={t('categories')}>
          <h2>{t('categories')}</h2>
          <ul className="cats">{products.map((p) => <li key={p.slug}><Link href={categoryHref(locale, p.slug, categoryLive)}>{names(p.slug)}</Link></li>)}</ul>
        </nav>
        <div>
          <h2>{t('contact')}</h2>
          <p>{t('contactText')}</p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12 }}>
            <ChatButton className="btn sm">{nav('quote')}</ChatButton>
            <Link className="btn sm ghost" href={PUBLIC_ROUTES.contact.path} data-testid="footer-email-quote">{nav('emailQuote')}</Link>
          </div>
        </div>
      </div>
      <div className="container bottom">
        <span>© {new Date().getFullYear()} PackJoyU</span>
        {aboutVisible && <Link href="/about">{nav('about')}</Link>}
        <Link id="footer-contact-link" href={PUBLIC_ROUTES.contact.path}>{nav('contact')}</Link>
        <Link id={PUBLIC_ROUTES.privacy.entryId} href={PUBLIC_ROUTES.privacy.path} data-testid={PUBLIC_ROUTES.privacy.entryId}>{t('privacy')}</Link>
        <NextLink id={AUTH_ROUTES.login.entryId} href={AUTH_ROUTES.login.path} data-testid={AUTH_ROUTES.login.entryId} prefetch={false}>{t('adminLogin')}</NextLink>
        <span id="analytics-preferences"><CookieSettingsLink label={t('cookieSettings')} /></span>
        <LangLinks />
      </div>
    </footer>
  );
}
