import type { MetadataRoute } from 'next';
import { categoryMeta, type CategoryMeta } from './categoryMeta';
import { PRIVACY_PAGE_COMPLETE, PRIVACY_PATH } from '../legal/privacy';
import { listLanguages, withXDefault } from './hreflang';
export { CATEGORY_PAGES_LIVE } from './categoryPages';
import { isCategoryLocaleLive } from './categoryPages';
import { getLocalArticleSitemapEntries } from '@/lib/content/localArticles';
import type { PublishedLocale } from '@/i18n/published-locales';

type Locale = PublishedLocale;
type Freq = 'weekly' | 'monthly';
/** 一个页面在各语言下的路径（不含 /{locale} 前缀），例如 { en: '/products/custom-gift-boxes', ru: '/products/podarochnye-korobki' } */
/** paths 用 null 表示「该语言不输出此页」；空串是合法的根路径（首页）。 */
type Page = { paths: Record<Locale, string | null>; priority: number; changeFrequency: Freq };

/**
 * 只列可索引的公开页面。以下页面带 noindex 或仍是占位，故意不进 sitemap：
 * /privacy（PRIVACY_PAGE_COMPLETE=false 时，与 noindex 同一开关）、/s/*（分享短链）、/solutions、/factory、/cases（占位）、/admin、/api。
 * 新页面上线且去掉 noindex 后再加进来。
 */
export const STATIC_PAGES: Page[] = [
  { paths: { en: '', ru: '' }, priority: 1, changeFrequency: 'weekly' },
  { paths: { en: '/products', ru: '/products' }, priority: 0.9, changeFrequency: 'weekly' },
  { paths: { en: '/contact', ru: '/contact' }, priority: 0.7, changeFrequency: 'monthly' },
  ...(PRIVACY_PAGE_COMPLETE ? [{ paths: { en: PRIVACY_PATH, ru: PRIVACY_PATH }, priority: 0.3, changeFrequency: 'monthly' as Freq }] : [])
];

export function categoryPages(meta: CategoryMeta[] = categoryMeta): Page[] {
  // fix1 口径：品类页只上 en，ru 文案仍草稿，因此 sitemap 只输出 en 品类 URL。
  // 未上线语言给 null，buildSitemap 会跳过它，不会生成指向 404 的条目。
  return meta.map((c) => ({
    paths: { en: `/products/${c.en.slug}`, ru: isCategoryLocaleLive('ru') ? `/products/${c.ru.slug}` : null },
    priority: 0.8,
    changeFrequency: 'weekly'
  }));
}

export function buildSitemap(opts: {
  siteUrl: string;
  locales: readonly Locale[];
  defaultLocale: Locale;
  includeCategories?: boolean;
  lastModified?: Date;
}): MetadataRoute.Sitemap {
  const base = opts.siteUrl.replace(/\/$/, '');
  // 不再用请求时刻的 new Date() 伪造 lastmod；仅在调用方传入真实、稳定的 lastModified 时输出。
  const lastModified = opts.lastModified;
  const pages = [...STATIC_PAGES, ...(opts.includeCategories ? categoryPages() : [])];
  const url = (l: Locale, p: Page) => `${base}/${l}${p.paths[l]}`;
  return pages.flatMap((p) => {
    // 空串是合法的根路径（首页 /en、/ru），不是「未上线」；只有明确的 null 才表示该语言不输出。
    // 品类页 fix1 只上 en，因此 ru 的品类条目用 null 标记。
    const liveLocales = opts.locales.filter((l) => p.paths[l] !== null);
    if (liveLocales.length === 0) return [];
    const languages = {
      ...Object.fromEntries(liveLocales.map((l) => [l, url(l, p)])),
      // x-default 只在默认语言本身已输出时才有意义。
      ...(liveLocales.includes(opts.defaultLocale) ? { 'x-default': url(opts.defaultLocale, p) } : {})
    };
    return liveLocales.map((l) => ({
      url: url(l, p),
      ...(lastModified ? { lastModified } : {}),
      changeFrequency: p.changeFrequency,
      priority: p.priority,
      alternates: { languages }
    }));
  });
}

/** Sanity 文档在 sitemap 里需要的字段：各语言 slug、更新时间、noindex */
export type CmsDoc = { updatedAt?: string; noindex?: boolean | null; slug: Partial<Record<Locale, string | null>> };

/** 对应 #199 的 /[locale]/articles（列表页 + 详情页）。/solutions 自 #108 起由 src/lib/solutions.ts 静态列表驱动，不再从 Sanity 生成条目（否则未知 slug 会 404） */
export const CMS_SECTIONS = [
  { type: 'article', base: '/articles' }
] as const;

/**
 * 详情页：每种语言只在该语言 slug 存在时输出（否则详情页 404），alternates 只互指存在的语言，
 * x-default 只在 en 版本存在时输出（指向 en，规则见 ./hreflang，与页面 HTML 一致）；seo.noindex 的文档整篇跳过。lastModified 取文档的 _updatedAt。
 * 列表页：该语言至少有一篇可索引文档时才输出（与 #207 的 listQuery 一致：noindex 文档不计），否则不输出；alternates 只互指输出了的语言。
 */
export function buildCmsEntries(opts: {
  siteUrl: string;
  locales: readonly Locale[];
  defaultLocale: Locale;
  base: string;
  docs: CmsDoc[] | null;
  now?: Date;
}): MetadataRoute.Sitemap {
  if (!opts.docs) return [];
  const site = opts.siteUrl.replace(/\/$/, '');
  const out: MetadataRoute.Sitemap = [];
  const indexableSet = new Set<Locale>();
  const listLatest = new Map<Locale, Date>();
  for (const d of opts.docs) {
    const lm = d.updatedAt && !Number.isNaN(Date.parse(d.updatedAt)) ? new Date(d.updatedAt) : undefined;
    const have = opts.locales.filter((l) => d.slug[l]);
    // 与 #207 一致：noindex 文档既不输出详情页，也不计入列表页是否有内容
    if (d.noindex || have.length === 0) continue;
    for (const l of have) {
      indexableSet.add(l);
      if (lm && (!listLatest.get(l) || listLatest.get(l)! < lm)) listLatest.set(l, lm);
    }
    const url = (l: Locale) => `${site}/${l}${opts.base}/${d.slug[l]}`;
    const languages = withXDefault(Object.fromEntries(have.map((l) => [l, url(l)])), opts.defaultLocale);
    for (const l of have) out.push({ url: url(l), ...(lm ? { lastModified: lm } : {}), changeFrequency: 'monthly', priority: 0.6, alternates: { languages } });
  }
  // 列表页：只输出可索引的语言，alternates 也只互指这些语言（与 cmsPages 的 listMetadata 同一规则）
  const listUrl = (l: Locale) => `${site}/${l}${opts.base}`;
  const indexable = opts.locales.filter((l) => indexableSet.has(l));
  const lists: MetadataRoute.Sitemap = indexable.map((l) => {
    const lm = listLatest.get(l) ?? opts.now;
    return {
      url: listUrl(l),
      ...(lm ? { lastModified: lm } : {}),
      changeFrequency: 'weekly',
      priority: 0.7,
      alternates: { languages: listLanguages({ current: l, locales: opts.locales, indexable, defaultLocale: opts.defaultLocale, href: listUrl }) }
    };
  });
  return [...lists, ...out];
}

/**
 * 文章区（/articles）sitemap 条目（按每个已发布 locale 独立判断，与 ArticlesPage 的 per-locale 回退严格一致）：
 * - 某 locale 在外部 Sanity 存在可索引文章时，该 locale 使用 Sanity 列表与详情；
 * - 某 locale 在外部 Sanity 未配置、为空或全部 noindex 时，该 locale 回退本地 Markdown 文章引擎；
 * - 混合态下合并所有可索引列表页并重新计算列表页 hreflang / x-default，详情页各归其来源无死链。
 */
export function buildArticleSitemapEntries(opts: {
  siteUrl: string;
  locales: readonly Locale[];
  defaultLocale: Locale;
  base?: string;
  docs: CmsDoc[] | null;
  now?: Date;
}): MetadataRoute.Sitemap {
  const site = opts.siteUrl.replace(/\/$/, '');
  const base = opts.base ?? '/articles';
  const cmsEntries = buildCmsEntries({
    siteUrl: opts.siteUrl,
    locales: opts.locales,
    defaultLocale: opts.defaultLocale,
    base,
    docs: opts.docs,
    now: opts.now
  });

  const cmsLocales = new Set<Locale>();
  if (opts.docs) {
    for (const d of opts.docs) {
      if (d.noindex) continue;
      for (const l of opts.locales) {
        if (d.slug[l]) cmsLocales.add(l);
      }
    }
  }

  const fallbackLocales = opts.locales.filter((l) => !cmsLocales.has(l));
  if (cmsLocales.size === 0) {
    return getLocalArticleSitemapEntries({
      siteUrl: opts.siteUrl,
      locales: opts.locales,
      defaultLocale: opts.defaultLocale,
      base,
      ...(opts.now ? { lastModified: opts.now } : {})
    });
  }
  if (fallbackLocales.length === 0) return cmsEntries;

  const localEntries = getLocalArticleSitemapEntries({
    siteUrl: opts.siteUrl,
    locales: fallbackLocales,
    defaultLocale: opts.defaultLocale,
    base,
    ...(opts.now ? { lastModified: opts.now } : {})
  });
  const listUrl = (l: Locale) => `${site}/${l}${base}`;
  const listUrlToLocale = new Map<string, Locale>(opts.locales.map((l) => [listUrl(l), l]));
  const listEntriesByLocale = new Map<Locale, MetadataRoute.Sitemap[number]>();
  const detailEntries: MetadataRoute.Sitemap = [];

  for (const entry of [...cmsEntries, ...localEntries]) {
    const listLocale = listUrlToLocale.get(entry.url);
    if (listLocale) {
      if (!listEntriesByLocale.has(listLocale)) listEntriesByLocale.set(listLocale, entry);
    } else {
      detailEntries.push(entry);
    }
  }

  const indexable = opts.locales.filter((l) => listEntriesByLocale.has(l));
  const mergedLists: MetadataRoute.Sitemap = indexable.map((l) => {
    const original = listEntriesByLocale.get(l)!;
    return {
      ...original,
      alternates: {
        languages: listLanguages({
          current: l,
          locales: opts.locales,
          indexable,
          defaultLocale: opts.defaultLocale,
          href: listUrl
        })
      }
    };
  });

  return [...mergedLists, ...detailEntries];
}

/** 独立工具页（不改 STATIC_PAGES / buildSitemap 默认长度，由 sitemap.ts 单独并入） */
export const TOOL_PAGES: Page[] = [
  { paths: { en: '/tools/box-calculator', ru: '/tools/box-calculator' }, priority: 0.8, changeFrequency: 'monthly' }
];

export function buildToolSitemapEntries(opts: {
  siteUrl: string;
  locales: readonly Locale[];
  defaultLocale: Locale;
  lastModified?: Date;
}): MetadataRoute.Sitemap {
  const base = opts.siteUrl.replace(/\/$/, '');
  const lastModified = opts.lastModified;
  const url = (l: Locale, p: Page) => `${base}/${l}${p.paths[l]}`;
  return TOOL_PAGES.flatMap((p) => {
    const liveLocales = opts.locales.filter((l) => p.paths[l] !== null);
    if (liveLocales.length === 0) return [];
    const languages = withXDefault(Object.fromEntries(liveLocales.map((l) => [l, url(l, p)])), opts.defaultLocale);
    return liveLocales.map((l) => ({
      url: url(l, p),
      ...(lastModified ? { lastModified } : {}),
      changeFrequency: p.changeFrequency,
      priority: p.priority,
      alternates: { languages }
    }));
  });
}
