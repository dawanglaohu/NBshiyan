import type { Metadata } from 'next';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import { Link } from '@/i18n/navigation';
import BoxCalculator from '@/components/tools/BoxCalculator';
import JsonLd from '@/components/seo/JsonLd';
import { PUBLISHED_LOCALES, type PublishedLocale } from '@/i18n/published-locales';
import { breadcrumbJsonLd } from '@/lib/seo/breadcrumbs';
import { categoryHref } from '@/lib/seo/categoryPages';
import { categoryPagesLive } from '@/lib/seo/mock';
import { pageMetadata } from '@/lib/seo/pageMeta';
import { SITE_URL } from '@/lib/site';

export const revalidate = 3600;

const SHOWCASE_SLUGS = ['corrugated-boxes', 'color-boxes', 'gift-boxes', 'wine-boxes'] as const;

type Props = { params: Promise<{ locale: string }> };

const toLocale = (raw: string): PublishedLocale => (raw === 'ru' ? 'ru' : 'en');

export function generateStaticParams() {
  return PUBLISHED_LOCALES.map((locale) => ({ locale }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const loc = toLocale(locale);
  const t = await getTranslations({ locale: loc, namespace: 'BoxCalculator' });
  return pageMetadata({
    locale: loc,
    path: '/tools/box-calculator',
    title: t('metaTitle'),
    description: t('metaDescription'),
    ogSlug: 'products',
    ogAlt: t('ogImageAlt'),
  });
}

export default async function BoxCalculatorPage({ params }: Props) {
  const { locale } = await params;
  const loc = toLocale(locale);
  setRequestLocale(loc);

  const t = await getTranslations('BoxCalculator');
  const nav = await getTranslations('Nav');
  const productCopy = await getTranslations('Products');
  const productNames = await getTranslations('Products.names');
  const productDesc = await getTranslations('Products.desc');
  const categoryLive = categoryPagesLive();

  const origin = new URL(SITE_URL).origin;
  const pageUrl = `${origin}/${loc}/tools/box-calculator`;

  const webAppJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'WebApplication',
    name: t('schemaName'),
    description: t('metaDescription'),
    url: pageUrl,
    applicationCategory: 'BusinessApplication',
    operatingSystem: 'Any',
    inLanguage: loc,
    isAccessibleForFree: true,
    offers: {
      '@type': 'Offer',
      price: '0',
      priceCurrency: 'USD',
    },
    publisher: {
      '@type': 'Organization',
      name: 'PackJoyU',
      url: origin,
    },
  };

  const breadcrumb = breadcrumbJsonLd(SITE_URL, loc, [
    { name: nav('home'), path: '/' },
    { name: t('breadcrumbTitle'), path: '/tools/box-calculator' },
  ]);

  return (
    <main className="container calc-page">
      <JsonLd data={webAppJsonLd} />
      <JsonLd data={breadcrumb} />

      <nav className="calc-crumb" aria-label={t('crumbLabel')}>
        <ol>
          <li>
            <Link href="/">{nav('home')}</Link>
          </li>
          <li aria-hidden="true">/</li>
          <li aria-current="page">{t('breadcrumbTitle')}</li>
        </ol>
      </nav>

      <header className="calc-hero">
        <p className="calc-eyebrow">{t('eyebrow')}</p>
        <h1>{t('title')}</h1>
        <p>{t('intro')}</p>
      </header>

      <BoxCalculator />

      <section className="calc-section-block" aria-labelledby="calc-guide-heading">
        <h2 id="calc-guide-heading">{t('guideTitle')}</h2>
        <div className="calc-guide-grid">
          {(['outer', 'volumetric', 'pallet'] as const).map((key) => (
            <article key={key} className="calc-guide-card">
              <h3>{t(`guideItems.${key}.title`)}</h3>
              <p>{t(`guideItems.${key}.body`)}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="calc-section-block" aria-labelledby="calc-showcase-heading">
        <h2 id="calc-showcase-heading">{t('showcaseTitle')}</h2>
        <p className="calc-section-lead">{t('showcaseLead')}</p>
        <div className="calc-showcase-grid">
          {SHOWCASE_SLUGS.map((slug) => (
            <article key={slug} className="calc-showcase-card">
              <div>
                <h3>{productNames(slug)}</h3>
                <p>{productDesc(slug)}</p>
              </div>
              <div className="calc-showcase-links">
                <Link href={`/products#${slug}`} className="btn ghost sm">
                  {t('showcaseView3d')}
                </Link>
                {categoryHref(loc, slug, categoryLive) !== `/products#${slug}` && (
                  <Link href={categoryHref(loc, slug, categoryLive)} className="more">
                    {productCopy('learnMore')} →
                  </Link>
                )}
              </div>
            </article>
          ))}
        </div>
        <div className="calc-guides-strip">
          <Link href="/articles">{t('showcaseGuidesLink')} →</Link>
        </div>
      </section>

      <section className="cta-band calc-section-block">
        <div style={{ maxWidth: 620 }}>
          <h2>{t('bottomCtaTitle')}</h2>
          <p style={{ margin: '8px 0 0' }}>{t('bottomCtaBody')}</p>
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
          <Link href="/contact" className="btn">
            {t('bottomCtaPrimary')}
          </Link>
          <Link href="/products" className="btn ghost">
            {t('bottomCtaSecondary')}
          </Link>
        </div>
      </section>
    </main>
  );
}
