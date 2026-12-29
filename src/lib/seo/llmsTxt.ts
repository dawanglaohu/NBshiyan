import { categoryMeta, type CategoryMeta } from './categoryMeta';
import {
  hasPlaceholder,
  listLocalArticles,
  stripPlaceholderText,
  type LocalArticleSummary,
} from '@/lib/content/localArticles';
import { SITE_URL } from '@/lib/site';

export const LLMS_TXT_CACHE_CONTROL = 'public, s-maxage=3600, stale-while-revalidate=86400';

export type LlmsTxtOptions = {
  siteUrl?: string;
  categories?: readonly CategoryMeta[];
  enArticles?: readonly LocalArticleSummary[];
  ruArticles?: readonly LocalArticleSummary[];
};

const CORE_CAPABILITIES = [
  'Own factory for custom paper packaging manufacturing',
  'Integrated paper and printing supply chain',
  'Multi-category customization across 11 active paper packaging and printing categories',
  'Structural design, artwork proofing, and physical sampling support',
  'Quality control inspection across production runs',
] as const;

function normalizeSiteUrl(raw?: string): string {
  const candidate = (raw ?? process.env.NEXT_PUBLIC_SITE_URL ?? SITE_URL).trim();
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.origin;
    }
  } catch {
    // 回退到默认站点地址
  }
  return SITE_URL.replace(/\/$/, '');
}

function cleanLine(text: string): string {
  return stripPlaceholderText(text).replace(/\s+/g, ' ').trim();
}

function formatCategoryTitle(rawTitle: string): string {
  const cleaned = cleanLine(rawTitle);
  return cleaned.replace(/\s*\|\s*PackJoyU\s*$/i, '').trim() || cleaned;
}

function formatArticleEntry(site: string, locale: 'en' | 'ru', article: LocalArticleSummary): string | null {
  const title = cleanLine(article.title);
  if (!title || hasPlaceholder(title)) return null;
  const desc = cleanLine(article.metaDescription || article.excerpt);
  const url = `${site}/${locale}/articles/${encodeURIComponent(article.slug)}`;
  return desc ? `- [${title}](${url}): ${desc}` : `- [${title}](${url})`;
}

/**
 * 生成面向 AI 搜索引擎（ChatGPT / Perplexity / Claude / Gemini 等）的 /llms.txt 纯文本。
 * 严格遵循合规红线：不输出未确认商业数字/认证/承诺、不含占位符、不含未公开联系方式；
 * 双语文章列表动态读取自 localArticles，后续新增文章自动同步。
 */
export function buildLlmsTxt(opts: LlmsTxtOptions = {}): string {
  const site = normalizeSiteUrl(opts.siteUrl);
  const categories = opts.categories ?? categoryMeta;
  const enArticles = opts.enArticles ?? listLocalArticles('en');
  const ruArticles = opts.ruArticles ?? listLocalArticles('ru');

  const lines: string[] = [
    '# PackJoyU',
    '',
    '> PackJoyU is a custom paper packaging manufacturer and supplier offering corrugated boxes, folding cartons, rigid gift and wine boxes, molded pulp packaging, paper cups, party supplies, greeting cards, seasonal packaging, and custom printing for brands in English and Russian.',
    '',
    '## Core Capabilities',
    ...CORE_CAPABILITIES.map((item) => `- ${item}`),
    '',
    '## Key Pages (EN & RU)',
    `- [Home (EN)](${site}/en): Overview of PackJoyU custom paper packaging and 3D showroom`,
    `- [Home (RU)](${site}/ru): Обзор производства бумажной упаковки PackJoyU и 3D-каталога`,
    `- [3D Product Showroom (EN)](${site}/en/products): Interactive 3D catalog across packaging categories`,
    `- [3D Product Showroom (RU)](${site}/ru/products): Интерактивный 3D-каталог бумажной упаковки`,
    `- [Packaging Guides (EN)](${site}/en/articles): Practical buying and production guides for custom packaging`,
    `- [Packaging Guides (RU)](${site}/ru/articles): Практические руководства по заказу и печати упаковки`,
    `- [Contact & Quote Request (EN)](${site}/en/contact): Project inquiry form and live chat entry`,
    `- [Contact & Quote Request (RU)](${site}/ru/contact): Форма запроса расчёта и онлайн-чат`,
    `- [XML Sitemap](${site}/sitemap.xml): Machine-readable index of indexable pages`,
    '',
    '## Active Product Categories (EN)',
  ];

  for (const category of categories) {
    const title = formatCategoryTitle(category.en.title);
    const desc = cleanLine(category.en.description);
    if (!title || hasPlaceholder(title)) continue;
    const url = `${site}/en/products/${encodeURIComponent(category.en.slug)}`;
    lines.push(desc ? `- [${title}](${url}): ${desc}` : `- [${title}](${url})`);
  }

  lines.push(
    '',
    '## Free Packaging Tool',
    `- [Box Size & CBM Calculator (EN)](${site}/en/tools/box-calculator): Online calculator for box dimensions, carton volume (CBM), and packing estimates`,
    `- [Калькулятор объёма и размеров коробок (RU)](${site}/ru/tools/box-calculator): Онлайн-калькулятор для расчёта размеров и объёма коробок`,
    '',
    '## Packaging Guides (EN)',
  );

  for (const article of enArticles) {
    const entry = formatArticleEntry(site, 'en', article);
    if (entry) lines.push(entry);
  }

  lines.push('', '## Packaging Guides (RU)');

  for (const article of ruArticles) {
    const entry = formatArticleEntry(site, 'ru', article);
    if (entry) lines.push(entry);
  }

  lines.push(
    '',
    '## How to Request a Quote',
    `- Submit your packaging inquiry online in English at ${site}/en/contact or in Russian at ${site}/ru/contact, or start a conversation through the live chat widget on the website.`,
    '- Helpful details to share: product category or box style, dimensions (L × W × H), estimated order quantity, material and printing preferences, artwork or reference photos, and destination region.',
    '- Project-specific minimum order quantities, sampling arrangements, production schedules, material documentation, and shipping options are confirmed in the formal quote.',
    '',
  );

  return lines.join('\n');
}
