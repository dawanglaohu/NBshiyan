import { existsSync, readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import type { MetadataRoute } from 'next';
import {
  inlinePlain,
  parseInline,
  sanitizeHref,
  type Block,
  type Inline,
} from '@/lib/seo/categoryMarkdown';
import { categoryMeta } from '@/lib/seo/categoryMeta';
import { findCategoryBySlug } from '@/lib/seo/categoryPages';
import { ogImageUrl } from '@/lib/seo/pageMeta';
import { buildCmsEntries, type CmsDoc } from '@/lib/seo/sitemapEntries';
import {
  DEFAULT_PUBLISHED_LOCALE,
  PUBLISHED_LOCALES,
  type PublishedLocale,
} from '@/i18n/published-locales';
import { SITE_URL } from '@/lib/site';
import { LOCAL_ARTICLE_BODIES, LOCAL_ARTICLE_FILES } from './localArticleBodies';

export type LocalArticleLocale = 'en' | 'ru';

export type LocalArticleSection = {
  heading: string;
  blocks: Block[];
};

export type LocalArticleAlternates = {
  en?: string;
  ru?: string;
};

export type LocalArticle = {
  slug: string;
  locale: LocalArticleLocale;
  title: string;
  seoTitle?: string;
  metaDescription: string;
  excerpt: string;
  targetKeyword?: string;
  secondaryKeywords: string[];
  landingPage?: string;
  categoryKey?: string;
  relatedCategoryKeys: string[];
  enVersion?: string;
  alt: LocalArticleAlternates;
  lead: Block[];
  sections: LocalArticleSection[];
  wordCount: number;
  readingMinutes: number;
};

export type LocalArticleSummary = Pick<
  LocalArticle,
  | 'slug'
  | 'locale'
  | 'title'
  | 'seoTitle'
  | 'metaDescription'
  | 'excerpt'
  | 'categoryKey'
  | 'relatedCategoryKeys'
  | 'alt'
  | 'wordCount'
  | 'readingMinutes'
>;

const ARTICLES_DIR = path.join(process.cwd(), 'docs', 'content', 'articles');
const SLUG_RE = /^[a-z0-9-]{1,96}$/;
const PLACEHOLDER_RE = /\{\{|待\s*Ryan\s*确认|待确认|\bTBD\b|<script/i;
const TRAILING_PLACEHOLDER_PAREN = /^\s*\([^)]*(?:\{\{|待\s*Ryan\s*确认|待确认|\bTBD\b)[^)]*\)[.!?。！？]?/i;

export function hasPlaceholder(text: string): boolean {
  return PLACEHOLDER_RE.test(text);
}

function scrub(src: string): string {
  return src
    .replace(/^\uFEFF/, '')
    .replace(/\r\n?/g, '\n')
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '');
}

/**
 * 将一段文本切分为句子单元。
 * 若句末标点后紧跟含占位符的括号注（如「Which proof? ({{待Ryan确认}})」或「... ? (TBD)」），
 * 将其与前一句并为一个单元，保证含占位符的整句（含括号）一起被安全剥离。
 */
function splitSentences(text: string): string[] {
  const flat = text.replace(/\s+/g, ' ').trim();
  if (!flat) return [];
  const sentences: string[] = [];
  let start = 0;
  for (let i = 0; i < flat.length; i += 1) {
    const ch = flat[i];
    if (ch !== '.' && ch !== '!' && ch !== '?' && ch !== '。' && ch !== '！' && ch !== '？') continue;
    let end = i + 1;
    // 跳过紧随句末标点的闭合强调或引号（如 **control.** 或 "..."）
    while (end < flat.length && (flat[end] === '*' || flat[end] === '"' || flat[end] === '”' || flat[end] === '»' || flat[end] === ')' || flat[end] === '\'')) {
      end += 1;
    }
    if (end < flat.length && !/\s/.test(flat[end])) continue;
    const rest = flat.slice(end);
    const trailing = TRAILING_PLACEHOLDER_PAREN.exec(rest);
    if (trailing) {
      end += trailing[0].length;
    }
    const piece = flat.slice(start, end).trim();
    if (piece) sentences.push(piece);
    while (end < flat.length && /\s/.test(flat[end])) end += 1;
    start = end;
    i = end - 1;
  }
  if (start < flat.length) {
    const tail = flat.slice(start).trim();
    if (tail) sentences.push(tail);
  }
  return sentences;
}

/**
 * 严格事实守卫：按句剥离所有含 `{{`、`待Ryan确认`、`TBD` 等占位符的内容。
 * 剩余文本为空、只剩标点/残缺前缀或仍检测到占位符时返回空串（整块丢弃）。
 */
export function stripPlaceholderText(raw: string): string {
  const normalized = raw.replace(/\s+/g, ' ').trim();
  if (!normalized) return '';
  if (!hasPlaceholder(normalized)) return normalized;
  const kept = splitSentences(normalized).filter((sentence) => !hasPlaceholder(sentence));
  const joined = kept.join(' ').replace(/\s+/g, ' ').trim();
  if (!joined || hasPlaceholder(joined)) return '';
  const plain = inlinePlain(parseInline(joined)).trim();
  // 去掉占位符后若只剩孤立标题前缀（如 "Limits:" / "Options —"）则整条丢弃
  if (!plain || /[:—–-]$/.test(plain)) return '';
  return joined;
}

type Frontmatter = {
  title?: string;
  seo_title?: string;
  slug?: string;
  locale?: string;
  en_version?: string;
  target_keyword?: string;
  secondary_keywords: string[];
  landing_page?: string;
  meta_description?: string;
};

function unquote(v: string): string {
  const t = v.trim();
  if ((t.startsWith('"') && t.endsWith('"')) || (t.startsWith('\'') && t.endsWith('\''))) {
    return t.slice(1, -1).trim();
  }
  return t;
}

function parseFrontmatter(src: string): { meta: Frontmatter; body: string } {
  const m = /^---\n([\s\S]*?)\n---\n?([\s\S]*)$/.exec(src);
  const meta: Frontmatter = { secondary_keywords: [] };
  if (!m) return { meta, body: src };
  for (const rawLine of m[1].split('\n')) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const colon = line.indexOf(':');
    if (colon <= 0) continue;
    const key = line.slice(0, colon).trim();
    const rawVal = line.slice(colon + 1).trim();
    if (key === 'secondary_keywords') {
      const inner = rawVal.replace(/^\[/, '').replace(/\]$/, '');
      meta.secondary_keywords = inner
        .split(',')
        .map((item) => unquote(item))
        .filter((item) => item && !hasPlaceholder(item));
      continue;
    }
    const val = unquote(rawVal);
    if (!val) continue;
    if (key === 'title') meta.title = val;
    else if (key === 'seo_title') meta.seo_title = val;
    else if (key === 'slug') meta.slug = val;
    else if (key === 'locale') meta.locale = val;
    else if (key === 'en_version') meta.en_version = val;
    else if (key === 'target_keyword') meta.target_keyword = val;
    else if (key === 'landing_page') meta.landing_page = val;
    else if (key === 'meta_description') meta.meta_description = val;
  }
  return { meta, body: m[2] };
}

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split('|').map((cell) => cell.trim());
}

function isTableSep(line: string): boolean {
  const cells = splitRow(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
}

function parseTable(lines: string[]): Block | null {
  let header: string[] | null = null;
  const body: string[][] = [];
  for (const line of lines) {
    if (isTableSep(line)) {
      if (!header && body.length) header = body.pop() ?? null;
      continue;
    }
    if (hasPlaceholder(line)) continue;
    body.push(splitRow(line));
  }
  if (header && hasPlaceholder(header.join('|'))) header = null;
  const toCells = (row: string[]) => row.map((cell) => parseInline(cell));
  const rows = body.filter((row) => row.some((cell) => cell.trim())).map(toCells);
  const head = header && header.some((cell) => cell.trim()) ? toCells(header) : null;
  if (!head && !rows.length) return null;
  return { type: 'table', header: head, rows };
}

type Draft =
  | { kind: 'p'; lines: string[] }
  | { kind: 'ul' | 'ol'; items: string[] }
  | { kind: 'table'; lines: string[] };

function draftBlock(draft: Draft): Block | null {
  if (draft.kind === 'p') {
    const cleaned = stripPlaceholderText(draft.lines.join(' '));
    if (!cleaned) return null;
    const nodes = parseInline(cleaned);
    return inlinePlain(nodes).trim() ? { type: 'p', children: nodes } : null;
  }
  if (draft.kind === 'table') return parseTable(draft.lines);
  const items = draft.items
    .map((item) => stripPlaceholderText(item))
    .filter(Boolean)
    .map((item) => parseInline(item))
    .filter((nodes) => inlinePlain(nodes).trim());
  return items.length ? { type: draft.kind, items } : null;
}

function headingText(raw: string): string {
  return inlinePlain(parseInline(raw)).replace(/\s+/g, ' ').trim();
}

function blockPlain(block: Block): string {
  if (block.type === 'h3') return block.text;
  if (block.type === 'p') return inlinePlain(block.children);
  if (block.type === 'ul' || block.type === 'ol') {
    return block.items.map((item) => inlinePlain(item)).join('\n');
  }
  const rows = [...(block.header ? [block.header] : []), ...block.rows];
  return rows.map((row) => row.map((cell) => inlinePlain(cell)).join(' ')).join('\n');
}

function collectLinksFromInline(nodes: Inline[], out: string[]): void {
  for (const node of nodes) {
    if (node.type === 'link') {
      out.push(node.href);
      collectLinksFromInline(node.children, out);
    } else if (node.type === 'strong' || node.type === 'em') {
      collectLinksFromInline(node.children, out);
    }
  }
}

function collectLinksFromBlocks(blocks: Block[], out: string[]): void {
  for (const block of blocks) {
    if (block.type === 'p') collectLinksFromInline(block.children, out);
    else if (block.type === 'ul' || block.type === 'ol') {
      for (const item of block.items) collectLinksFromInline(item, out);
    } else if (block.type === 'table') {
      if (block.header) for (const cell of block.header) collectLinksFromInline(cell, out);
      for (const row of block.rows) for (const cell of row) collectLinksFromInline(cell, out);
    }
  }
}

function categoryKeyFromPath(rawPath: string | undefined, locale: LocalArticleLocale): string | undefined {
  if (!rawPath) return undefined;
  const safe = sanitizeHref(rawPath);
  if (!safe || safe.external) return undefined;
  const m = /^\/(en|ru)\/products\/([a-z0-9-]+)(?:[#?].*)?$/i.exec(safe.href);
  if (!m) return undefined;
  const linkLocale = (m[1].toLowerCase() === 'ru' ? 'ru' : 'en') as LocalArticleLocale;
  const slug = m[2];
  const byExact = findCategoryBySlug(linkLocale, slug) ?? findCategoryBySlug(locale, slug);
  if (byExact) return byExact.key;
  const byKey = categoryMeta.find((c) => c.key === slug);
  return byKey?.key;
}

export function countWords(text: string): number {
  const words = text.match(/[\p{L}\p{N}]+(?:['’\-][\p{L}\p{N}]+)*/gu);
  return words ? words.length : 0;
}

export function localArticlePlainText(article: Pick<LocalArticle, 'title' | 'lead' | 'sections'>): string {
  const parts: string[] = [article.title, ...article.lead.map(blockPlain)];
  for (const section of article.sections) {
    parts.push(section.heading, ...section.blocks.map(blockPlain));
  }
  return parts.filter(Boolean).join('\n');
}

export function parseLocalArticle(raw: string): LocalArticle | null {
  const scrubbed = scrub(raw);
  const { meta, body } = parseFrontmatter(scrubbed);
  const locale = meta.locale === 'en' || meta.locale === 'ru' ? meta.locale : null;
  const slug = meta.slug && SLUG_RE.test(meta.slug) ? meta.slug : null;
  if (!locale || !slug) return null;

  const lines = body.split('\n');
  let h1 = '';
  let draft: Draft | null = null;
  let skipping = false;
  let current: LocalArticleSection | null = null;
  const lead: Block[] = [];
  const sections: LocalArticleSection[] = [];

  const flush = () => {
    if (!draft) return;
    const block = draftBlock(draft);
    draft = null;
    if (!block || skipping) return;
    if (current) current.blocks.push(block);
    else lead.push(block);
  };

  const close = () => {
    flush();
    if (!current) return;
    const section = current;
    current = null;
    if (section.blocks.length > 0) sections.push(section);
  };

  for (const line of lines) {
    const quote = /^\s*>/.test(line);
    const heading = /^(#{1,6})\s+(\S.*)$/.exec(line);
    const ul = /^[-*]\s+(.+)$/.exec(line);
    const ol = /^\d+[.)]\s+(.+)$/.exec(line);
    const table = /^\s*\|/.test(line);

    if (quote || heading || line.trim() === '') flush();
    if (quote || line.trim() === '') continue;

    if (heading) {
      const level = heading[1].length;
      const rawHeading = heading[2];
      const text = headingText(rawHeading);
      if (level >= 3 && current && !skipping && text && !hasPlaceholder(rawHeading)) {
        current.blocks.push({ type: 'h3', text });
        continue;
      }
      close();
      if (level === 1 && !h1 && text && !hasPlaceholder(rawHeading)) {
        h1 = text;
        skipping = false;
        continue;
      }
      if (!text || hasPlaceholder(rawHeading)) {
        skipping = true;
        continue;
      }
      skipping = false;
      current = { heading: text, blocks: [] };
      continue;
    }

    if (skipping) continue;

    if (ul || ol) {
      const kind = ul ? 'ul' : 'ol';
      const item = (ul ?? ol)![1];
      if (!draft || draft.kind !== kind) {
        flush();
        draft = { kind, items: [item] };
      } else {
        draft.items.push(item);
      }
      continue;
    }

    if (table) {
      if (!draft || draft.kind !== 'table') {
        flush();
        draft = { kind: 'table', lines: [line] };
      } else {
        draft.lines.push(line);
      }
      continue;
    }

    if (!draft || draft.kind !== 'p') {
      flush();
      draft = { kind: 'p', lines: [line.trim()] };
    } else {
      draft.lines.push(line.trim());
    }
  }
  close();

  const rawTitle = meta.title && !hasPlaceholder(meta.title) ? meta.title.trim() : h1;
  const title = rawTitle || h1;
  if (!title) return null;

  const seoTitle = meta.seo_title && !hasPlaceholder(meta.seo_title) ? meta.seo_title.trim() : undefined;
  const firstLead = lead.find((b) => b.type === 'p');
  const firstParagraph = firstLead ? blockPlain(firstLead) : '';
  const metaDescription =
    meta.meta_description && !hasPlaceholder(meta.meta_description)
      ? meta.meta_description.trim()
      : firstParagraph.slice(0, 160);
  const excerpt = metaDescription || firstParagraph;

  const categoryKey = categoryKeyFromPath(meta.landing_page, locale);
  const links: string[] = [];
  collectLinksFromBlocks(lead, links);
  for (const s of sections) collectLinksFromBlocks(s.blocks, links);
  const relatedSet = new Set<string>();
  if (categoryKey) relatedSet.add(categoryKey);
  for (const href of links) {
    const key = categoryKeyFromPath(href, locale);
    if (key) relatedSet.add(key);
  }

  const enVersion = meta.en_version && SLUG_RE.test(meta.en_version) ? meta.en_version : undefined;
  const plain = localArticlePlainText({ title, lead, sections });
  const wordCount = countWords(plain);
  const readingMinutes = Math.max(1, Math.round(wordCount / 200));

  return {
    slug,
    locale,
    title,
    seoTitle,
    metaDescription,
    excerpt,
    targetKeyword: meta.target_keyword && !hasPlaceholder(meta.target_keyword) ? meta.target_keyword : undefined,
    secondaryKeywords: meta.secondary_keywords,
    landingPage: meta.landing_page,
    categoryKey,
    relatedCategoryKeys: [...relatedSet],
    enVersion,
    alt: { [locale]: slug },
    lead,
    sections,
    wordCount,
    readingMinutes,
  };
}

function readLocalArticleSources(): string[] {
  if (existsSync(ARTICLES_DIR)) {
    try {
      const files = readdirSync(ARTICLES_DIR)
        .filter((f) => f.endsWith('.md'))
        .sort();
      if (files.length > 0) {
        return files.map((file) => readFileSync(path.join(ARTICLES_DIR, file), 'utf8'));
      }
    } catch {
      // 磁盘读取失败时安全回退到打包内嵌副本
    }
  }
  return LOCAL_ARTICLE_FILES.map((file) => LOCAL_ARTICLE_BODIES[file]).filter(
    (src): src is string => typeof src === 'string',
  );
}

let cachedArticles: LocalArticle[] | null = null;

function loadAllLocalArticles(sources?: string[]): LocalArticle[] {
  if (!sources && cachedArticles) return cachedArticles;
  const rawList = sources ?? readLocalArticleSources();
  const parsed = rawList
    .map((src) => parseLocalArticle(src))
    .filter((a): a is LocalArticle => a !== null);

  const byLocaleSlug = new Map<string, LocalArticle>();
  for (const article of parsed) {
    byLocaleSlug.set(`${article.locale}:${article.slug}`, article);
  }

  // 通过 RU 的 en_version 补齐 EN ↔ RU 双向对应关系
  for (const article of parsed) {
    if (article.locale === 'ru' && article.enVersion) {
      const counterpart = byLocaleSlug.get(`en:${article.enVersion}`);
      if (counterpart) {
        article.alt = { en: counterpart.slug, ru: article.slug };
        counterpart.alt = { en: counterpart.slug, ru: article.slug };
      }
    }
  }

  parsed.sort((a, b) => a.slug.localeCompare(b.slug));
  if (!sources) cachedArticles = parsed;
  return parsed;
}

export function _resetLocalArticlesCache(): void {
  cachedArticles = null;
}

export function getAllLocalArticles(sources?: string[]): LocalArticle[] {
  return loadAllLocalArticles(sources);
}

export function listLocalArticles(locale: LocalArticleLocale, sources?: string[]): LocalArticleSummary[] {
  return loadAllLocalArticles(sources)
    .filter((article) => article.locale === locale)
    .map(
      ({
        slug,
        locale: l,
        title,
        seoTitle,
        metaDescription,
        excerpt,
        categoryKey,
        relatedCategoryKeys,
        alt,
        wordCount,
        readingMinutes,
      }) => ({
        slug,
        locale: l,
        title,
        seoTitle,
        metaDescription,
        excerpt,
        categoryKey,
        relatedCategoryKeys,
        alt,
        wordCount,
        readingMinutes,
      }),
    );
}

const FALLBACK_CATEGORY_GUIDE_SLUGS: Record<LocalArticleLocale, readonly string[]> = {
  en: ['print-file-and-dieline-checklist', 'cmyk-vs-pantone-packaging'],
  ru: ['kak-podgotovit-maket-korobki-k-pechati', 'cmyk-ili-pantone'],
};

/**
 * 为品类落地页筛选最相关的本地选型指南：
 * 1) 优先匹配主品类 categoryKey；
 * 2) 其次匹配正文内链关联的 relatedCategoryKeys；
 * 3) 若某品类暂无直连或关联文章，则回退到通用印前/色彩精选指南。
 */
export function getRelatedArticlesForCategory(
  categoryKey: string,
  locale: LocalArticleLocale,
  limit = 3,
  sources?: string[],
): LocalArticleSummary[] {
  if (limit <= 0) return [];
  const all = listLocalArticles(locale, sources);
  const fallbackRank = new Map<string, number>(
    FALLBACK_CATEGORY_GUIDE_SLUGS[locale].map((slug, idx) => [slug, idx]),
  );
  const primary = all.filter((article) => article.categoryKey === categoryKey);
  const secondary = all
    .filter(
      (article) => article.categoryKey !== categoryKey && article.relatedCategoryKeys.includes(categoryKey),
    )
    .sort((a, b) => {
      const aRank = fallbackRank.get(a.slug) ?? Number.MAX_SAFE_INTEGER;
      const bRank = fallbackRank.get(b.slug) ?? Number.MAX_SAFE_INTEGER;
      if (aRank !== bRank) return aRank - bRank;
      const aIdx = a.relatedCategoryKeys.indexOf(categoryKey);
      const bIdx = b.relatedCategoryKeys.indexOf(categoryKey);
      if (aIdx !== bIdx) return aIdx - bIdx;
      return a.slug.localeCompare(b.slug);
    });
  const matched = [...primary, ...secondary];
  if (matched.length > 0) return matched.slice(0, limit);

  const bySlug = new Map(all.map((article) => [article.slug, article]));
  const fallbacks: LocalArticleSummary[] = [];
  for (const slug of FALLBACK_CATEGORY_GUIDE_SLUGS[locale]) {
    const doc = bySlug.get(slug);
    if (doc) fallbacks.push(doc);
    if (fallbacks.length >= limit) break;
  }
  return fallbacks.length > 0 ? fallbacks : all.slice(0, limit);
}

export function getLocalArticle(
  locale: LocalArticleLocale,
  slug: string,
  sources?: string[],
): LocalArticle | null {
  if (!SLUG_RE.test(slug)) return null;
  return loadAllLocalArticles(sources).find((a) => a.locale === locale && a.slug === slug) ?? null;
}

export function getAllLocalArticleParams(sources?: string[]): Array<{ locale: LocalArticleLocale; slug: string }> {
  return loadAllLocalArticles(sources).map((a) => ({ locale: a.locale, slug: a.slug }));
}

export function getLocalArticleAlternates(
  sources?: string[],
): Record<string, LocalArticleAlternates> {
  const map: Record<string, LocalArticleAlternates> = {};
  for (const article of loadAllLocalArticles(sources)) {
    map[`${article.locale}:${article.slug}`] = { ...article.alt };
  }
  return map;
}

/**
 * 纯函数：生成本地文章（列表页 + 详情页）的 sitemap 条目。
 * 与 src/lib/seo/sitemapEntries.ts 的 buildCmsEntries 复用同一套 hreflang / x-default / 优先级规则，
 * 供后续合入 sitemapEntries.ts / sitemap.ts 使用。
 */
export function getLocalArticleSitemapEntries(opts?: {
  siteUrl?: string;
  locales?: readonly PublishedLocale[];
  defaultLocale?: PublishedLocale;
  base?: string;
  lastModified?: Date;
  sources?: string[];
}): MetadataRoute.Sitemap {
  const siteUrl = opts?.siteUrl ?? SITE_URL;
  const locales = opts?.locales ?? PUBLISHED_LOCALES;
  const defaultLocale = opts?.defaultLocale ?? DEFAULT_PUBLISHED_LOCALE;
  const base = opts?.base ?? '/articles';
  const now = opts?.lastModified;
  const articles = loadAllLocalArticles(opts?.sources);

  // 将 EN/RU 配对文章去重归并成 CmsDoc，每组文章对应一条 CmsDoc
  const seen = new Set<string>();
  const docs: CmsDoc[] = [];
  for (const article of articles) {
    const groupKey = article.alt.en
      ? `en:${article.alt.en}`
      : `${article.locale}:${article.slug}`;
    if (seen.has(groupKey)) continue;
    seen.add(groupKey);
    docs.push({
      ...(now ? { updatedAt: now.toISOString() } : {}),
      noindex: false,
      slug: {
        ...(article.alt.en ? { en: article.alt.en } : {}),
        ...(article.alt.ru ? { ru: article.alt.ru } : {}),
      },
    });
  }

  return buildCmsEntries({
    siteUrl,
    locales,
    defaultLocale,
    base,
    docs,
    now,
  });
}

/** 合规 schema.org Article JSON-LD（只使用已核验字段，不编造日期或未确认声明）。 */
export function buildArticleJsonLd(opts: {
  siteUrl?: string;
  locale: LocalArticleLocale;
  article: Pick<LocalArticle, 'slug' | 'title' | 'metaDescription' | 'wordCount'>;
}) {
  const origin = new URL(opts.siteUrl ?? SITE_URL).origin;
  const pageUrl = new URL(`/${opts.locale}/articles/${encodeURIComponent(opts.article.slug)}`, origin).href;
  const og = new URL(ogImageUrl('home', opts.locale));
  const imageUrl = new URL(`${og.pathname}${og.search}`, origin).href;
  return {
    '@context': 'https://schema.org',
    '@type': 'Article',
    headline: opts.article.title,
    ...(opts.article.metaDescription ? { description: opts.article.metaDescription } : {}),
    inLanguage: opts.locale,
    url: pageUrl,
    mainEntityOfPage: {
      '@type': 'WebPage',
      '@id': pageUrl,
    },
    image: imageUrl,
    wordCount: opts.article.wordCount,
    author: {
      '@type': 'Organization',
      name: 'PackJoyU',
      url: origin,
    },
    publisher: {
      '@type': 'Organization',
      name: 'PackJoyU',
      url: origin,
    },
  };
}
