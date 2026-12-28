import type { Metadata } from 'next';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import { ListPage, listMetadata } from '@/components/cms/cmsPages';
import { LocalArticlesListView } from '@/components/articles/LocalArticleView';
import { alternatesFor } from '@/i18n/alternates';
import { DEFAULT_PUBLISHED_LOCALE, PUBLISHED_LOCALES } from '@/i18n/published-locales';
import { listLocalArticles, type LocalArticleLocale } from '@/lib/content/localArticles';
import { articleShareMeta } from '@/lib/seo/articleOg';
import { listLanguages } from '@/lib/seo/hreflang';
import { getDocs } from '@/lib/server/sanity';

export const revalidate = 3600; // ISR；Sanity webhook 按 tag 提前刷新

const sanityListMetadata = listMetadata('article', '/articles');
const SanityListPage = ListPage('article', '/articles');

const toLocale = (raw: string): LocalArticleLocale => (raw === 'ru' ? 'ru' : 'en');

const LOCAL_LIST_META: Record<LocalArticleLocale, { title: string; description: string }> = {
  en: {
    title: 'Packaging & Printing Articles and Guides | PackJoyU',
    description:
      'Practical B2B guides on custom mailer boxes, folding cartons, corporate gift packaging, paper cup sizes, holiday timelines, and CMYK vs Pantone printing.',
  },
  ru: {
    title: 'Статьи об упаковке и печати | PackJoyU',
    description:
      'Практические руководства по упаковке на заказ: почтовые и картонные коробки, корпоративные подарки, объёмы бумажных стаканов, сроки к Новому году и выбор между CMYK и Pantone.',
  },
};

type Props = { params: Promise<{ locale: string }> };

export function generateStaticParams() {
  return PUBLISHED_LOCALES.map((locale) => ({ locale }));
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { locale } = await props.params;
  const l = toLocale(locale);
  const sanityDocs = await getDocs('article', l);
  if (sanityDocs && sanityDocs.length > 0) {
    return sanityListMetadata(props);
  }

  const indexable = PUBLISHED_LOCALES.filter((loc) => listLocalArticles(loc).length > 0);
  const languages = listLanguages({
    current: l,
    locales: PUBLISHED_LOCALES,
    indexable,
    defaultLocale: DEFAULT_PUBLISHED_LOCALE,
    href: (loc) => `/${loc}/articles`,
  });
  const alternates = {
    canonical: alternatesFor(l, '/articles').canonical,
    ...(Object.keys(languages).length ? { languages } : {}),
  };
  const t = await getTranslations({ locale: l, namespace: 'Meta' });
  const meta = LOCAL_LIST_META[l];
  return {
    title: meta.title,
    description: meta.description,
    alternates,
    ...(indexable.includes(l) ? {} : { robots: { index: false, follow: true } }),
    ...articleShareMeta(l, t('ogImageAlt')),
  };
}

export default async function ArticlesPage(props: Props) {
  const { locale } = await props.params;
  const l = toLocale(locale);
  const sanityDocs = await getDocs('article', l);
  if (sanityDocs && sanityDocs.length > 0) {
    return SanityListPage(props);
  }
  setRequestLocale(l);
  const articles = listLocalArticles(l);
  return <LocalArticlesListView locale={l} articles={articles} />;
}
