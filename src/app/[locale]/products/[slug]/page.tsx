import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import JsonLd from '@/components/seo/JsonLd';
import CategoryArticle, { type CategorySpecDisplay } from '@/components/category/CategoryArticle';
import LocaleAlternates from '@/components/layout/LocaleAlternates';
import {
  categoryHref,
  categoryLocaleAlternates,
  categoryPagePath,
  categoryForRequest,
  categoryLanguageAlternates,
  isCategoryLocaleLive,
} from '@/lib/seo/categoryPages';
import { categoryMeta } from '@/lib/seo/categoryMeta';
import { loadCategoryArticle } from '@/lib/seo/categoryMarkdown';
import { getRelatedArticlesForCategory } from '@/lib/content/localArticles';
import { categoryPagesLive, connectWhenSeoMock } from '@/lib/seo/mock';
import { categoryOgImage } from '@/lib/seo/categoryOg';
import { categorySeo } from '@/lib/seo/templates';
import { categoryBreadcrumb } from '@/lib/seo/breadcrumbs';
import { buildProductJsonLd, type ProductRealData } from '@/lib/seo/jsonld/product';
import { loadSpecs } from '@/lib/server/specs-public';
import { hasPublicFields, publicView } from '@/lib/server/specs';
import { products } from '@/data/products';
import { catalogPosterAlt } from '@/lib/catalog/catalog';
import { PUBLISHED_LOCALES, DEFAULT_PUBLISHED_LOCALE } from '@/i18n/published-locales';
import { localeMeta } from '@/i18n/locale-meta';
import { SITE_URL } from '@/lib/site';
import './category-page.css';

// 品类落地页：静态预渲染 + 1 小时 ISR（后台改规格时通过 SPECS_TAG 立即失效），消除动态 no-store 穿透。
// CATEGORY_PAGES_LIVE 为 false 时一律 404；本地 SEO 审计 mock 仍可打开。
export const revalidate = 3600;

type P = { params: Promise<{ locale: string; slug: string }> };
const loc = (l: string) => (l === 'ru' ? 'ru' : 'en') as 'en' | 'ru';

export function generateStaticParams() {
  if (!categoryPagesLive()) return [];
  return PUBLISHED_LOCALES.filter(isCategoryLocaleLive).flatMap((locale) =>
    categoryMeta.map((c) => ({ locale, slug: c[locale].slug })),
  );
}

async function loadCategorySpecSafe(categoryKey: string, locale: 'en' | 'ru'): Promise<CategorySpecDisplay | null> {
  try {
    const rows = await loadSpecs();
    const row = rows.find((r) => r.category === categoryKey) ?? null;
    if (!row) return null;
    const view = publicView(categoryKey, row, locale);
    return hasPublicFields(view) ? (view as CategorySpecDisplay) : null;
  } catch {
    return null;
  }
}

export async function generateMetadata({ params }: P): Promise<Metadata> {
  await connectWhenSeoMock();
  const { locale: raw, slug } = await params;
  const locale = loc(raw);
  setRequestLocale(locale);
  const c = categoryForRequest(locale, slug, categoryPagesLive());
  if (!c) return {};
  const names = await getTranslations({ locale, namespace: 'Products.names' });
  const { title, description } = categorySeo({ locale, name: names(c.key), meta: c[locale] });
  const languages = categoryLanguageAlternates(c.key, true, PUBLISHED_LOCALES, DEFAULT_PUBLISHED_LOCALE);
  if (!languages) return {};
  const canonical = categoryPagePath(locale, c.key, true)!;
  const url = new URL(canonical, SITE_URL).toString();
  const image = categoryOgImage(locale, c[locale].slug);
  const ogLocale = localeMeta(locale).ogLocale;
  const alternateLocale = PUBLISHED_LOCALES
    .filter((l) => l !== locale && isCategoryLocaleLive(l))
    .map((l) => localeMeta(l).ogLocale);
  return {
    title,
    ...(description ? { description } : {}),
    alternates: { canonical, languages },
    openGraph: {
      type: 'website',
      siteName: 'PackJoyU',
      url,
      title,
      ...(description ? { description } : {}),
      locale: ogLocale,
      ...(alternateLocale.length ? { alternateLocale } : {}),
      ...(image ? { images: [image] } : {}),
    },
    twitter: {
      card: 'summary_large_image',
      title,
      ...(description ? { description } : {}),
      ...(image ? { images: [image] } : {}),
    },
  };
}

export default async function CategoryPage({ params }: P) {
  await connectWhenSeoMock();
  const { locale: raw, slug } = await params;
  const locale = loc(raw);
  setRequestLocale(locale);
  const live = categoryPagesLive();
  const c = categoryForRequest(locale, slug, live);
  if (!c) notFound();
  const article = loadCategoryArticle(c.key, locale);
  if (!article) notFound();
  const prodT = await getTranslations('Products');
  const categoryName = prodT.has(`names.${c.key}`) ? prodT(`names.${c.key}`) : article.h1;
  const product = products.find((p) => p.slug === c.key);
  const poster = product?.poster
    ? {
      src: product.poster,
      alt: catalogPosterAlt({
        slug: c.key,
        poster: product.poster,
        local: product,
        locale,
        categoryName,
        fallbackAlt: prodT('alt', { name: categoryName }),
      }),
    }
    : undefined;
  const spec = await loadCategorySpecSafe(c.key, locale);
  const productData: ProductRealData = {
    ...(poster ? { images: [poster.src] } : {}),
    ...(spec && (spec.moq || spec.size || spec.material)
      ? {
        specs: {
          ...(spec.moq ? { moq: spec.moq } : {}),
          ...(spec.size ? { size: spec.size } : {}),
          ...(spec.material ? { material: spec.material } : {}),
        },
      }
      : {}),
    ...(spec?.certifications?.length ? { certifications: spec.certifications } : {}),
  };
  const productJsonLd = buildProductJsonLd(c.key, locale, productData);
  // fix1 口径：只有已上线语言给品类页路径，未上线语言回退到该语言的 3D 目录，不指向将来 404。
  const alts = categoryLocaleAlternates(c.key, live);
  const relatedArticles = getRelatedArticlesForCategory(c.key, locale);
  const calculatorHref = `/tools/box-calculator?product=${encodeURIComponent(c.key)}`;
  return (
    <main className="container category-prose">
      {alts && <LocaleAlternates pathname={`/products/${c[locale].slug}`} value={alts} />}
      <JsonLd data={categoryBreadcrumb(SITE_URL, locale, c.key, article.h1, live)} />
      <JsonLd data={productJsonLd} />
      <CategoryArticle
        article={article}
        catalogHref={categoryHref(locale, c.key, false)}
        catalogLabel={locale === 'ru' ? 'Смотреть в 3D-каталоге' : 'Preview in 3D catalog'}
        productKey={c.key}
        poster={poster}
        locale={locale}
        spec={spec}
        relatedArticles={relatedArticles}
        calculatorHref={calculatorHref}
      />
    </main>
  );
}
