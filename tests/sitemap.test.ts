import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildSitemap } from '../src/lib/seo/sitemapEntries';
import { categoryMeta } from '../src/lib/seo/categoryMeta';

const opts = { siteUrl: 'https://example.com/', locales: ['en', 'ru'] as const, defaultLocale: 'en' as const };

test('static pages only by default, with en/ru/x-default alternates', () => {
  const s = buildSitemap(opts);
  assert.equal(s.length, 6);
  for (const e of s) {
    const l = e.alternates!.languages as Record<string, string>;
    assert.ok(l.en && l.ru && l['x-default']);
    assert.equal(l['x-default'], l.en);
    assert.ok(e.url.startsWith('https://example.com/'));
  }
  assert.ok(s.some((e) => e.url === 'https://example.com/en'));
});

test('category pages: only live locales in sitemap, no ru entries while ru is unpublished', () => {
  const s = buildSitemap({ ...opts, includeCategories: true });
  // fix1 口径：品类页只上 en，因此 sitemap 只多出 en 的 11 条，没有 ru 条目。
  assert.equal(s.length, 6 + categoryMeta.length);
  for (const c of categoryMeta) {
    const en = s.find((e) => e.url === `https://example.com/en/products/${c.en.slug}`);
    const ru = s.find((e) => e.url === `https://example.com/ru/products/${c.ru.slug}`);
    assert.ok(en, `${c.key} 缺少 en 品类条目`);
    assert.equal(ru, undefined, `${c.key} 不应输出未上线的 ru 品类条目`);
    // alternates 只含已上线语言与 en 的 x-default，不得指 ru。
    const langs = en.alternates!.languages as Record<string, string>;
    assert.equal(langs.en, en.url);
    assert.equal(langs.ru, undefined, `${c.key} 的 alternates 不得指 ru`);
    assert.equal(langs['x-default'], en.url);
  }
});

test('noindex / placeholder paths never appear', () => {
  const s = buildSitemap({ ...opts, includeCategories: true });
  for (const e of s) assert.doesNotMatch(new URL(e.url).pathname, /\/(privacy|s|solutions|industries|factory|cases|case-studies|admin|api)(\/|$)/);
});

import { buildCmsEntries, buildArticleSitemapEntries, buildToolSitemapEntries } from '../src/lib/seo/sitemapEntries';
const cms = { ...opts, base: '/articles' };

test('cms: Sanity not configured (null) → no entries', () => {
  assert.deepEqual(buildCmsEntries({ ...cms, docs: null }), []);
  assert.deepEqual(buildCmsEntries({ ...cms, docs: [] }), []);
});

test('cms: detail pages use per-locale slug, lastModified, alternates; noindex skipped', () => {
  const s = buildCmsEntries({ ...cms, docs: [
    { updatedAt: '2026-10-01T00:00:00Z', slug: { en: 'how-to', ru: 'kak' } },
    { updatedAt: '2026-10-05T00:00:00Z', slug: { en: 'en-only' } },
    { updatedAt: '2026-10-09T00:00:00Z', noindex: true, slug: { en: 'hidden', ru: 'skryto' } }
  ] });
  const urls = s.map((e) => e.url);
  assert.ok(!urls.some((u) => /hidden|skryto/.test(u)));
  const ru = s.find((e) => e.url === 'https://example.com/ru/articles/kak')!;
  assert.deepEqual(ru.alternates!.languages, { en: 'https://example.com/en/articles/how-to', ru: 'https://example.com/ru/articles/kak', 'x-default': 'https://example.com/en/articles/how-to' });
  assert.equal((ru.lastModified as Date).toISOString(), '2026-10-01T00:00:00.000Z');
  const enOnly = s.find((e) => e.url.endsWith('/en/articles/en-only'))!;
  assert.deepEqual(Object.keys(enOnly.alternates!.languages!).sort(), ['en', 'x-default']);
  assert.ok(!urls.includes('https://example.com/ru/articles/en-only'));
  // list pages: both locales have docs → both listed; en list lastModified = newest indexable doc
  const enList = s.find((e) => e.url === 'https://example.com/en/articles')!;
  assert.equal((enList.lastModified as Date).toISOString(), '2026-10-05T00:00:00.000Z');
  assert.ok(urls.includes('https://example.com/ru/articles'));
});

test('cms: list page omitted for a locale with no docs', () => {
  const s = buildCmsEntries({ ...cms, docs: [{ slug: { en: 'a' } }] });
  assert.ok(s.some((e) => e.url === 'https://example.com/en/articles'));
  assert.ok(!s.some((e) => e.url === 'https://example.com/ru/articles'));
});

import { categoryPagePath, CATEGORY_PAGES_LIVE } from '../src/lib/seo/categoryPages';
test('categoryPagePath: live for en; null for unpublished ru, flag off, or unknown key', () => {
  assert.equal(CATEGORY_PAGES_LIVE, true);
  assert.equal(categoryPagePath('en', 'gift-boxes'), '/en/products/custom-gift-boxes');
  assert.equal(categoryPagePath('en', 'gift-boxes', false), null);
  // fix1 口径：ru 文案仍是草稿，未上线，因此即使开关打开也不生成 ru 品类路径。
  assert.equal(categoryPagePath('ru', 'gift-boxes', true), null);
  assert.equal(categoryPagePath('en', 'nope', true), null);
  assert.ok(!buildSitemap(opts).some((e) => /\/products\/custom-/.test(e.url)));
});

test('cms: list page omitted when a locale only has noindex docs (#207)', () => {
  const s = buildCmsEntries({ ...cms, docs: [{ slug: { en: 'a' } }, { noindex: true, slug: { ru: 'b' } }] });
  assert.ok(s.some((e) => e.url === 'https://example.com/en/articles'));
  assert.ok(!s.some((e) => e.url.startsWith('https://example.com/ru/')));
});

test('cms: x-default only when the en version exists (matches page HTML docAlternates)', () => {
  const s = buildCmsEntries({ ...cms, docs: [{ slug: { ru: 'tolko-ru' } }, { slug: { en: 'both', ru: 'oba' } }] });
  const ruOnly = s.find((e) => e.url === 'https://example.com/ru/articles/tolko-ru')!;
  assert.deepEqual(ruOnly.alternates!.languages, { ru: 'https://example.com/ru/articles/tolko-ru' });
  const oba = s.find((e) => e.url === 'https://example.com/ru/articles/oba')!;
  assert.equal((oba.alternates!.languages as Record<string, string>)['x-default'], 'https://example.com/en/articles/both');
});

test('cms: list page alternates only cross-link indexable list pages', () => {
  // both locales indexable → en/ru/x-default
  const both = buildCmsEntries({ ...cms, docs: [{ slug: { en: 'a', ru: 'a-ru' } }] });
  const bothRu = both.find((e) => e.url === 'https://example.com/ru/articles')!;
  assert.deepEqual(bothRu.alternates!.languages, { en: 'https://example.com/en/articles', ru: 'https://example.com/ru/articles', 'x-default': 'https://example.com/en/articles' });
  // only en indexable → en list does not point to the noindex ru list
  const enOnly = buildCmsEntries({ ...cms, docs: [{ slug: { en: 'a' } }, { noindex: true, slug: { ru: 'b' } }] });
  const enList = enOnly.find((e) => e.url === 'https://example.com/en/articles')!;
  assert.deepEqual(enList.alternates!.languages, { en: 'https://example.com/en/articles', 'x-default': 'https://example.com/en/articles' });
  // only ru indexable → ru list alone, no x-default (en list is noindex)
  const ruOnly = buildCmsEntries({ ...cms, docs: [{ slug: { ru: 'b' } }] });
  const ruList = ruOnly.find((e) => e.url === 'https://example.com/ru/articles')!;
  assert.deepEqual(ruList.alternates!.languages, { ru: 'https://example.com/ru/articles' });
  assert.ok(!ruOnly.some((e) => e.url === 'https://example.com/en/articles'));
});

test('sitemap omits synthetic new Date() lastModified when no real timestamp is provided', () => {
  const staticOnly = buildSitemap({ ...opts, includeCategories: true });
  for (const e of staticOnly) {
    assert.equal('lastModified' in e, false, `${e.url} should omit synthetic lastModified`);
  }
  const fixed = new Date('2026-05-01T00:00:00Z');
  const withExplicit = buildSitemap({ ...opts, lastModified: fixed });
  for (const e of withExplicit) {
    assert.equal(e.lastModified, fixed);
  }
  const undatedCms = buildCmsEntries({ ...cms, docs: [{ slug: { en: 'undated' } }] });
  for (const e of undatedCms) {
    assert.equal('lastModified' in e, false, `${e.url} should omit synthetic lastModified`);
  }
});

test('articles sitemap falls back to local Markdown articles (2 list + 22 detail) when Sanity docs are empty', () => {
  const fromNull = buildArticleSitemapEntries({ ...cms, docs: null });
  const fromEmpty = buildArticleSitemapEntries({ ...cms, docs: [] });
  assert.equal(fromNull.length, 24);
  assert.deepEqual(fromEmpty, fromNull);

  const combined = [...buildSitemap({ ...opts, includeCategories: true }), ...buildToolSitemapEntries(opts), ...fromNull];
  // 6 静态 + 11 EN 品类 + 2 计算器工具 + 2 文章列表 + 22 本地文章 = 43
  assert.equal(combined.length, 43);
  assert.equal(new Set(combined.map((e) => e.url)).size, 43);

  const urls = fromNull.map((e) => e.url);
  assert.ok(urls.includes('https://example.com/en/articles'));
  assert.ok(urls.includes('https://example.com/ru/articles'));
  assert.ok(urls.includes('https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide'));
  assert.ok(urls.includes('https://example.com/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina'));
  assert.ok(urls.includes('https://example.com/en/articles/wine-box-sizes-and-inserts-guide'));
  assert.ok(urls.includes('https://example.com/ru/articles/razmery-korobok-dlya-vina'));

  for (const e of fromNull) {
    assert.equal('lastModified' in e, false, `${e.url} should omit synthetic lastModified`);
    const langs = e.alternates!.languages as Record<string, string>;
    assert.ok(langs.en && langs.ru && langs['x-default']);
    assert.equal(langs['x-default'], langs.en);
  }
});

test('articles sitemap prefers external Sanity docs over local fallback when Sanity returns indexable docs', () => {
  const s = buildArticleSitemapEntries({
    ...cms,
    docs: [{ updatedAt: '2026-10-01T00:00:00Z', slug: { en: 'sanity-post', ru: 'sanity-statya' } }]
  });
  const urls = s.map((e) => e.url);
  assert.deepEqual(urls, [
    'https://example.com/en/articles',
    'https://example.com/ru/articles',
    'https://example.com/en/articles/sanity-post',
    'https://example.com/ru/articles/sanity-statya'
  ]);
});

test('articles sitemap falls back per-locale when Sanity only has EN docs (RU falls back to local RU list + articles)', () => {
  const s = buildArticleSitemapEntries({
    ...cms,
    docs: [
      { updatedAt: '2026-10-01T00:00:00Z', slug: { en: 'sanity-en-only' } },
      { updatedAt: '2026-10-02T00:00:00Z', noindex: true, slug: { ru: 'hidden-ru' } },
    ]
  });
  const urls = s.map((e) => e.url);
  // 2 list pages + 1 Sanity EN detail + 11 local RU details = 14
  assert.equal(s.length, 14);
  assert.equal(new Set(urls).size, 14);
  assert.ok(urls.includes('https://example.com/en/articles'));
  assert.ok(urls.includes('https://example.com/ru/articles'));
  assert.ok(urls.includes('https://example.com/en/articles/sanity-en-only'));
  assert.ok(urls.includes('https://example.com/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina'));
  // EN 已有 Sanity 文章，不再输出本地 EN 文章；RU 的 noindex Sanity 文章也不输出
  assert.ok(!urls.includes('https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide'));
  assert.ok(!urls.some((u) => u.includes('hidden-ru')));

  const enList = s.find((e) => e.url === 'https://example.com/en/articles')!;
  const ruList = s.find((e) => e.url === 'https://example.com/ru/articles')!;
  assert.equal((enList.lastModified as Date).toISOString(), '2026-10-01T00:00:00.000Z');
  assert.equal('lastModified' in ruList, false);
  const expectedListLangs = {
    en: 'https://example.com/en/articles',
    ru: 'https://example.com/ru/articles',
    'x-default': 'https://example.com/en/articles',
  };
  assert.deepEqual(enList.alternates!.languages, expectedListLangs);
  assert.deepEqual(ruList.alternates!.languages, expectedListLangs);

  const localRuDetail = s.find((e) => e.url === 'https://example.com/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina')!;
  assert.deepEqual(localRuDetail.alternates!.languages, {
    ru: 'https://example.com/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina',
  });
});

test('articles sitemap falls back per-locale when Sanity only has RU docs (EN falls back to local EN list + articles)', () => {
  const s = buildArticleSitemapEntries({
    ...cms,
    docs: [{ updatedAt: '2026-10-03T00:00:00Z', slug: { ru: 'sanity-ru-only' } }]
  });
  const urls = s.map((e) => e.url);
  assert.equal(s.length, 14);
  assert.ok(urls.includes('https://example.com/en/articles'));
  assert.ok(urls.includes('https://example.com/ru/articles'));
  assert.ok(urls.includes('https://example.com/ru/articles/sanity-ru-only'));
  assert.ok(urls.includes('https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide'));
  assert.ok(!urls.includes('https://example.com/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina'));

  const localEnDetail = s.find((e) => e.url === 'https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide')!;
  assert.deepEqual(localEnDetail.alternates!.languages, {
    en: 'https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide',
    'x-default': 'https://example.com/en/articles/custom-mailer-boxes-ecommerce-buyers-guide',
  });
});

test('tool sitemap entries emit en/ru box-calculator with bidirectional hreflang and x-default without changing buildSitemap default length', () => {
  assert.equal(buildSitemap(opts).length, 6);
  const tools = buildToolSitemapEntries(opts);
  assert.equal(tools.length, 2);
  const urls = tools.map((e) => e.url);
  assert.deepEqual(urls, [
    'https://example.com/en/tools/box-calculator',
    'https://example.com/ru/tools/box-calculator',
  ]);
  const expectedLangs = {
    en: 'https://example.com/en/tools/box-calculator',
    ru: 'https://example.com/ru/tools/box-calculator',
    'x-default': 'https://example.com/en/tools/box-calculator',
  };
  for (const e of tools) {
    assert.deepEqual(e.alternates!.languages, expectedLangs);
    assert.equal('lastModified' in e, false, `${e.url} should omit synthetic lastModified`);
  }
  const fixed = new Date('2026-06-01T00:00:00Z');
  const dated = buildToolSitemapEntries({ ...opts, lastModified: fixed });
  for (const e of dated) {
    assert.equal(e.lastModified, fixed);
  }
});
