import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import { DetailPage, detailMetadata } from '@/components/cms/cmsPages';
import { LocalArticleDetailView } from '@/components/articles/LocalArticleView';
import LocaleAlternates from '@/components/layout/LocaleAlternates';
import JsonLd from '@/components/seo/JsonLd';
import { alternatesFor } from '@/i18n/alternates';
import { DEFAULT_PUBLISHED_LOCALE, PUBLISHED_LOCALES } from '@/i18n/published-locales';
import {
  buildArticleJsonLd,
  getAllLocalArticleParams,
  getLocalArticle,
  type LocalArticleLocale,
} from '@/lib/content/localArticles';
import { articleShareMeta } from '@/lib/seo/articleOg';
import { articleBreadcrumb } from '@/lib/seo/breadcrumbs';
import { withXDefault } from '@/lib/seo/hreflang';
import { articleSeo } from '@/lib/seo/templates';
import { getDocBySlug } from '@/lib/server/sanity';
import { SITE_URL } from '@/lib/site';

export const revalidate = 3600;
export const dynamicParams = true;

const sanityDetailMetadata = detailMetadata('article', '/articles');
const SanityDetailPage = DetailPage('article', '/articles');

const toLocale = (raw: string): LocalArticleLocale => (raw === 'ru' ? 'ru' : 'en');

type Props = { params: Promise<{ locale: string; slug: string }> };

export function generateStaticParams() {
  return getAllLocalArticleParams();
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { locale, slug } = await props.params;
  const l = toLocale(locale);
  setRequestLocale(l);
  const sanityDoc = await getDocBySlug('article', l, slug);
  if (sanityDoc) {
    return sanityDetailMetadata(props);
  }

  const local = getLocalArticle(l, slug);
  if (!local) return { robots: { index: false } };

  const seo = articleSeo({
    locale: l,
    title: local.title,
    excerpt: local.excerpt,
    seo: { title: local.seoTitle, description: local.metaDescription },
  });

  const canonical = alternatesFor(l, `/articles/${local.slug}`).canonical;
  const languages: Partial<Record<LocalArticleLocale, string>> = {};
  for (const loc of PUBLISHED_LOCALES) {
    const s = loc === l ? local.slug : local.alt[loc];
    if (s) languages[loc] = `/${loc}/articles/${s}`;
  }
  const t = await getTranslations({ locale: l, namespace: 'Meta' });

  return {
    title: seo.title,
    ...(seo.description ? { description: seo.description } : {}),
    alternates: {
      canonical,
      languages: withXDefault(languages, DEFAULT_PUBLISHED_LOCALE),
    },
    ...articleShareMeta(l, t('ogImageAlt')),
  };
}

export default async function ArticleDetailPage(props: Props) {
  const { locale, slug } = await props.params;
  const l = toLocale(locale);
  setRequestLocale(l);
  const sanityDoc = await getDocBySlug('article', l, slug);
  if (sanityDoc) {
    return SanityDetailPage(props);
  }

  const local = getLocalArticle(l, slug);
  if (!local) notFound();

  return (
    <>
      <JsonLd data={articleBreadcrumb(SITE_URL, l, local.slug, local.title)} />
      <JsonLd data={buildArticleJsonLd({ siteUrl: SITE_URL, locale: l, article: local })} />
      <LocaleAlternates
        pathname={`/articles/${local.slug}`}
        value={{
          en: local.alt.en ? `/articles/${local.alt.en}` : null,
          ru: local.alt.ru ? `/articles/${local.alt.ru}` : null,
        }}
      />
      <LocalArticleDetailView locale={l} article={local} />
    </>
  );
}
