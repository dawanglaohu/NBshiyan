import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import * as React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import {
  _resetLocalArticlesCache,
  buildArticleJsonLd,
  getAllLocalArticleParams,
  getAllLocalArticles,
  getLocalArticle,
  getLocalArticleAlternates,
  getLocalArticleSitemapEntries,
  getRelatedArticlesForCategory,
  hasPlaceholder,
  listLocalArticles,
  localArticlePlainText,
  parseLocalArticle,
  stripPlaceholderText,
} from '../src/lib/content/localArticles';
import { LOCAL_ARTICLE_BODIES, LOCAL_ARTICLE_FILES } from '../src/lib/content/localArticleBodies';
import { resolveArticleInternalHref } from '../src/components/articles/LocalArticleView';
import { categoryMeta } from '../src/lib/seo/categoryMeta';
import { lintText } from '../scripts/lint-ru-yo.mjs';

const ARTICLES_DIR = path.join(process.cwd(), 'docs', 'content', 'articles');

// 与 tests/unconfirmed-claims.test.ts 及 tests/unconfirmed-claims-content.test.ts 保持一致的全量禁词规则
const FORBIDDEN_CLAIMS: RegExp[] = [
  /(reply|respond|response|get back|within|support|ответ\S*|в течение|поддержк\S*|(?<![а-яё])за(?![а-яё]))[^.\n]{0,30}24[\s-]*(hours?|h\b|час)/i,
  /24[\s-]*(hours?|h\b|час\S*)[^.\n]{0,20}(support|reply|response|turnaround|поддержк|ответ)/i,
  /24\s*\/\s*7|круглосуточн/i,
  /\b\d+\s*(?:[-–]\s*\d+\s*)?-?\s*(?:business[-\s]|working[-\s])?(?:days?|weeks?)\s+(?:lead[-\s]?time|turnaround|production|delivery|shipping|dispatch)|(?:lead[-\s]?times?|turnaround|production|delivery|ship(?:ping|s)?|dispatch|ready|samples?|proofs?)[^.\n()]{0,25}?\b\d+\s*(?:[-–]\s*\d+\s*)?(?:business\s+|working\s+)?(?:days?|weeks?)\b|\b\d+\s*[-–]\s*\d+\s*(?:business\s+|working\s+)?(?:days|weeks)\b/i,
  /(?:срок\S*|производств\S*|изготовлен\S*|доставк\S*|отгрузк\S*|образц\S*|образец|готов\S*)[^.\n()]{0,25}?\d+\s*(?:[-–]\s*\d+\s*)?(?:рабоч\S*\s+)?(?:дн|недел)|(?<![а-яё])за\s*\d+\s*(?:[-–]\s*\d+\s*)?(?:рабоч\S*\s+)?(?:дн|недел)|\d+\s*[-–]\s*\d+\s*(?:рабоч\S*\s+)?(?:дн|недел)/i,
  /\bMOQ\b[^.\n]{0,15}\d|min(imum)?\.?\s+order(\s+quantity)?[^.\n]{0,15}\d|\bfrom\s+\d[\d,.\s]*\s*(pcs|pieces|units)\b/i,
  /(?<![а-яё])от\s*\d[\d\s\u00a0\u202f]*\s*(шт|экз)|минимальн\S*\s+(тираж|заказ|парти)\S*[^.\n]{0,15}\d/i,
  /factory[-\s]direct/i,
  /food[-\s]?(safe|grade|contact)/i,
  /пищев\S*\s+(картон|бумаг|материал|краск|сырь|покрыт|допуск)|(контакт\S*|соприкосновен\S*)\s+с\s+пищ/i,
  /\bPLA\b/,
  /пищев\S*\s+краск/i,
  /samples?\s+(are\s+)?free|free\s+(of\s+charge\s+)?samples?/i,
  /бесплатн\S*\s+образц|образц\S*\s+бесплатн/i,
  /прям\S*\s+поставк\S*\s+с\s+фабрик/i,
  /plastic[-\s]free/i,
  /без\s+пластик|вместо\s+пластик/i,
  /water[-\s]based/i,
  /водн\S*\s+(покрыти|основ)|на\s+водной\s+основе/i,
  /\bFDA\b/,
  /\bEPS\b|polystyrene|styrofoam|пенопласт|полистирол/i,
  /heidelberg|хайдельберг|гейдельберг/i,
  /for\s+export|export\s+worldwide|worldwide\s+export|export\s+to\s+\d+\s+countries|экспорт/i,
  /compostab|biodegradab|компостируем|биоразлагаем/i,
];
const PLACEHOLDER_LEAK = /\{\{|待\s*Ryan\s*确认|待确认|\bTBD\b|<script/i;

const BATCH15_PAIRS: ReadonlyArray<{
  en: string;
  ru: string;
  categoryKey: string;
  relatedKeys: string[];
}> = [
  {
    en: 'rigid-gift-box-styles-guide',
    ru: 'vidy-podarochnykh-korobok',
    categoryKey: 'gift-boxes',
    relatedKeys: ['gift-boxes'],
  },
  {
    en: 'wet-press-vs-dry-press-molded-pulp',
    ru: 'formovannaya-tsellyuloza-mokroe-i-suhoe-pressovanie',
    categoryKey: 'pulp-molding',
    relatedKeys: ['pulp-molding'],
  },
  {
    en: 'offset-vs-digital-printing-packaging',
    ru: 'ofsetnaya-ili-tsifrovaya-pechat-upakovki',
    categoryKey: 'offset-printing',
    relatedKeys: ['offset-printing'],
  },
  {
    en: 'print-file-and-dieline-checklist',
    ru: 'kak-podgotovit-maket-korobki-k-pechati',
    categoryKey: 'color-printing',
    relatedKeys: ['color-printing', 'color-boxes'],
  },
  {
    en: 'wine-box-sizes-and-inserts-guide',
    ru: 'razmery-korobok-dlya-vina',
    categoryKey: 'wine-boxes',
    relatedKeys: ['wine-boxes', 'gift-boxes', 'pulp-molding'],
  },
];

test('LOCAL_ARTICLE_BODIES 与 docs/content/articles/*.md 全部 22 篇逐字一致（防止 Docker 副本漂移）', () => {
  const diskFiles = readdirSync(ARTICLES_DIR)
    .filter((f) => f.endsWith('.md'))
    .sort();
  assert.deepEqual([...LOCAL_ARTICLE_FILES], diskFiles);
  assert.equal(diskFiles.length, 22);
  for (const file of diskFiles) {
    const disk = readFileSync(path.join(ARTICLES_DIR, file), 'utf8').replace(/\r\n?/g, '\n');
    assert.equal(LOCAL_ARTICLE_BODIES[file], disk, `${file} mismatch`);
  }
});

test('22 篇 EN/RU 本地文章全部解析成功，双语 11 对 slug 100% 双向互指', () => {
  _resetLocalArticlesCache();
  const enList = listLocalArticles('en');
  const ruList = listLocalArticles('ru');
  assert.equal(enList.length, 11);
  assert.equal(ruList.length, 11);
  assert.equal(getAllLocalArticleParams().length, 22);

  const alts = getLocalArticleAlternates();
  for (const enDoc of enList) {
    assert.ok(enDoc.alt.en === enDoc.slug);
    assert.ok(enDoc.alt.ru, `EN ${enDoc.slug} missing RU counterpart`);
    const ruDoc = getLocalArticle('ru', enDoc.alt.ru);
    assert.ok(ruDoc, `RU counterpart ${enDoc.alt.ru} not found`);
    assert.equal(ruDoc.alt.en, enDoc.slug, `RU ${ruDoc.slug} must point back to EN ${enDoc.slug}`);
    assert.deepEqual(alts[`en:${enDoc.slug}`], { en: enDoc.slug, ru: ruDoc.slug });
    assert.deepEqual(alts[`ru:${ruDoc.slug}`], { en: enDoc.slug, ru: ruDoc.slug });
  }

  for (const pair of BATCH15_PAIRS) {
    const enDoc = getLocalArticle('en', pair.en);
    const ruDoc = getLocalArticle('ru', pair.ru);
    assert.ok(enDoc, `Missing EN article ${pair.en}`);
    assert.ok(ruDoc, `Missing RU article ${pair.ru}`);
    assert.equal(enDoc.alt.ru, pair.ru);
    assert.equal(ruDoc.alt.en, pair.en);
    assert.equal(enDoc.categoryKey, pair.categoryKey);
    assert.equal(ruDoc.categoryKey, pair.categoryKey);
    for (const relKey of pair.relatedKeys) {
      assert.ok(enDoc.relatedCategoryKeys.includes(relKey), `EN ${pair.en} missing related ${relKey}`);
      assert.ok(ruDoc.relatedCategoryKeys.includes(relKey), `RU ${pair.ru} missing related ${relKey}`);
    }
    for (const [loc, slug] of [
      ['en', pair.en],
      ['ru', pair.ru],
    ] as const) {
      const raw = readFileSync(path.join(ARTICLES_DIR, `${slug}.md`), 'utf8');
      assert.equal(PLACEHOLDER_LEAK.test(raw), false, `${slug}.md raw file must have zero placeholders`);
      assert.doesNotMatch(raw, /\b(FSC|ISO|BSCI|FDA)\b/, `${slug}.md must not contain unconfirmed certifications`);
      assert.match(raw, /\/tools\/box-calculator/, `${slug}.md must link to /tools/box-calculator`);
      assert.match(raw, /\/contact\?product=/, `${slug}.md must link to /contact?product=`);
      const doc = loc === 'en' ? enDoc : ruDoc;
      assert.ok(doc.wordCount >= 650 && doc.wordCount <= 1050, `${slug} wordCount out of range: ${doc.wordCount}`);
    }
  }
});

test('严格事实守卫：全部 22 篇本地文章解析文本 100% 不含占位符，且 0 命中未确认宣称红线', () => {
  const all = getAllLocalArticles();
  assert.equal(all.length, 22);
  for (const article of all) {
    assert.ok(article.wordCount > 250, `${article.slug} wordCount too low: ${article.wordCount}`);
    assert.ok(article.sections.length >= 4, `${article.slug} should retain core sections`);
    assert.ok(article.categoryKey, `${article.slug} should map to a valid categoryKey`);

    const plain = localArticlePlainText(article);
    const metaCombined = [
      article.title,
      article.seoTitle ?? '',
      article.metaDescription,
      article.excerpt,
      plain,
    ].join('\n');

    assert.equal(
      PLACEHOLDER_LEAK.test(metaCombined),
      false,
      `${article.locale}/${article.slug} leaked placeholder`,
    );

    for (const line of metaCombined.split('\n')) {
      for (const re of FORBIDDEN_CLAIMS) {
        assert.equal(
          re.test(line),
          false,
          `${article.locale}/${article.slug} matched forbidden claim ${re}: ${line}`,
        );
      }
    }

    // 任意渲染后的结构块也不能含空节或占位符
    for (const section of article.sections) {
      assert.ok(section.blocks.length > 0, `${article.slug} empty section ${section.heading}`);
      assert.equal(hasPlaceholder(section.heading), false);
    }
  }
});

test('stripPlaceholderText 按句安全剥离占位符，保留同段其余有效句子并清理残缺前缀', () => {
  assert.equal(
    stripPlaceholderText(
      'A physical sample shows fit. The sample lead time is {{待Ryan确认}}, and policy is {{待Ryan确认}}.',
    ),
    'A physical sample shows fit.',
  );
  assert.equal(
    stripPlaceholderText(
      'Remember that every finish adds a step. Ask how each affects lead time (TBD per quote).',
    ),
    'Remember that every finish adds a step.',
  );
  assert.equal(
    stripPlaceholderText('Which proof will I approve colour on? ({{待Ryan确认}})'),
    '',
  );
  assert.equal(
    stripPlaceholderText('What is the minimum order quantity? (TBD)'),
    '',
  );
  assert.equal(
    stripPlaceholderText('**Limits:** each spot colour adds set-up work. How priced: {{待Ryan确认}}.'),
    '**Limits:** each spot colour adds set-up work.',
  );
  assert.equal(
    stripPlaceholderText('**Available options:** {{待Ryan确认}}.'),
    '',
  );
  assert.equal(
    stripPlaceholderText('Minimum order quantity: TBD — varies by structure.'),
    '',
  );
});

test('parseLocalArticle 安全剥离表格占位行、空节、编辑备注及 XSS/非法协议链接', () => {
  const md = `---
title: "Safe Guide"
slug: safe-guide
locale: en
meta_description: "Clean summary."
---

> ⚠️ Editorial note with {{待Ryan确认}} and TBD

# Safe Guide

Intro with [bad](javascript:alert(1)) and [proto](//evil.com/x) and <script>alert(1)</script>clean text.

## Specs

| Item | Value |
|---|---|
| Board | Kraft |
| MOQ | {{待Ryan确认}} |
| Lead | TBD |

## Empty Section

- Only question? ({{待Ryan确认}})
- Another TBD item? (TBD)
`;
  const parsed = parseLocalArticle(md);
  assert.ok(parsed);
  const plain = localArticlePlainText(parsed);
  assert.equal(PLACEHOLDER_LEAK.test(plain), false);
  assert.ok(!plain.includes('Editorial note'));
  assert.ok(!plain.includes('alert(1)'));
  assert.ok(!plain.includes('Empty Section'));
  assert.equal(parsed.sections.length, 1);
  assert.equal(parsed.sections[0].heading, 'Specs');
  const table = parsed.sections[0].blocks[0];
  assert.equal(table.type, 'table');
  if (table.type === 'table') {
    assert.equal(table.rows.length, 1);
  }
});

test('getLocalArticleSitemapEntries 输出 2 列表页 + 22 详情页，带完整双向 hreflang 与 x-default', () => {
  const fixed = new Date('2026-12-28T00:00:00.000Z');
  const entries = getLocalArticleSitemapEntries({
    siteUrl: 'https://geiom.com',
    lastModified: fixed,
  });
  assert.equal(entries.length, 24);

  const enList = entries.find((e) => e.url === 'https://geiom.com/en/articles');
  const ruList = entries.find((e) => e.url === 'https://geiom.com/ru/articles');
  assert.ok(enList && ruList);
  assert.deepEqual(enList.alternates?.languages, {
    en: 'https://geiom.com/en/articles',
    ru: 'https://geiom.com/ru/articles',
    'x-default': 'https://geiom.com/en/articles',
  });

  const cmykEn = entries.find((e) => e.url === 'https://geiom.com/en/articles/cmyk-vs-pantone-packaging');
  const cmykRu = entries.find((e) => e.url === 'https://geiom.com/ru/articles/cmyk-ili-pantone');
  assert.ok(cmykEn && cmykRu);
  assert.deepEqual(cmykEn.alternates?.languages, {
    en: 'https://geiom.com/en/articles/cmyk-vs-pantone-packaging',
    ru: 'https://geiom.com/ru/articles/cmyk-ili-pantone',
    'x-default': 'https://geiom.com/en/articles/cmyk-vs-pantone-packaging',
  });
  assert.deepEqual(cmykRu.alternates?.languages, cmykEn.alternates?.languages);

  const wineEn = entries.find((e) => e.url === 'https://geiom.com/en/articles/wine-box-sizes-and-inserts-guide');
  const wineRu = entries.find((e) => e.url === 'https://geiom.com/ru/articles/razmery-korobok-dlya-vina');
  assert.ok(wineEn && wineRu);
  assert.deepEqual(wineEn.alternates?.languages, {
    en: 'https://geiom.com/en/articles/wine-box-sizes-and-inserts-guide',
    ru: 'https://geiom.com/ru/articles/razmery-korobok-dlya-vina',
    'x-default': 'https://geiom.com/en/articles/wine-box-sizes-and-inserts-guide',
  });
  assert.deepEqual(wineRu.alternates?.languages, wineEn.alternates?.languages);
});

test('getRelatedArticlesForCategory 按主品类与关联品类精准匹配，无直连时优雅回退通用指南', () => {
  const wineEn = getRelatedArticlesForCategory('wine-boxes', 'en');
  assert.ok(wineEn.some((a) => a.slug === 'wine-box-sizes-and-inserts-guide'));

  const pulpRu = getRelatedArticlesForCategory('pulp-molding', 'ru');
  assert.ok(pulpRu.some((a) => a.slug === 'formovannaya-tsellyuloza-mokroe-i-suhoe-pressovanie'));

  const colorBoxesEn = getRelatedArticlesForCategory('color-boxes', 'en');
  assert.ok(colorBoxesEn.some((a) => a.slug === 'folding-carton-styles'));
  assert.ok(colorBoxesEn.some((a) => a.slug === 'print-file-and-dieline-checklist'));

  // gift-cards 无直连文章，回退精选通用指南
  const cardsEn = getRelatedArticlesForCategory('gift-cards', 'en');
  assert.deepEqual(
    cardsEn.map((a) => a.slug),
    ['print-file-and-dieline-checklist', 'cmyk-vs-pantone-packaging'],
  );
  const cardsRu = getRelatedArticlesForCategory('gift-cards', 'ru');
  assert.deepEqual(
    cardsRu.map((a) => a.slug),
    ['kak-podgotovit-maket-korobki-k-pechati', 'cmyk-ili-pantone'],
  );

  // 全部 11 个品类在 EN/RU 下都能拿到至少 1 篇非空指南
  for (const cat of categoryMeta) {
    for (const loc of ['en', 'ru'] as const) {
      const list = getRelatedArticlesForCategory(cat.key, loc);
      assert.ok(list.length >= 1 && list.length <= 3, `${cat.key}/${loc} related count=${list.length}`);
    }
  }
});

test('buildArticleJsonLd 输出合规 Article 结构化数据，无占位符与虚构日期', () => {
  const doc = getLocalArticle('en', 'cmyk-vs-pantone-packaging');
  assert.ok(doc);
  const ld = buildArticleJsonLd({ siteUrl: 'https://geiom.com', locale: 'en', article: doc });
  assert.equal(ld['@type'], 'Article');
  assert.equal(ld.headline, doc.title);
  assert.equal(ld.inLanguage, 'en');
  assert.equal(ld.url, 'https://geiom.com/en/articles/cmyk-vs-pantone-packaging');
  assert.ok(String(ld.image).startsWith('https://'));
  assert.ok(typeof ld.wordCount === 'number' && ld.wordCount > 250);
  assert.equal('datePublished' in ld, false);
  assert.equal(PLACEHOLDER_LEAK.test(JSON.stringify(ld)), false);
});

test('resolveArticleInternalHref：EN 已上线品类直达落地页，RU 未上线品类安全回退到 3D 目录锚点', () => {
  assert.equal(
    resolveArticleInternalHref('/en/products/custom-corrugated-boxes', 'en'),
    '/products/custom-corrugated-boxes',
  );
  assert.equal(
    resolveArticleInternalHref('/ru/products/gofrokorobki', 'ru'),
    '/products#corrugated-boxes',
  );
  assert.equal(
    resolveArticleInternalHref('/ru/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina', 'ru'),
    '/articles/pochtovye-korobki-s-logotipom-dlya-internet-magazina',
  );
});

test('文章页路由源码契约与俄语 ё 规范检查', () => {
  const listSrc = readFileSync('src/app/[locale]/articles/page.tsx', 'utf8');
  const detailSrc = readFileSync('src/app/[locale]/articles/[slug]/page.tsx', 'utf8');
  assert.match(listSrc, /export const revalidate = 3600/);
  assert.match(listSrc, /export function generateStaticParams/);
  assert.match(detailSrc, /export const revalidate = 3600/);
  assert.match(detailSrc, /export function generateStaticParams/);
  assert.match(detailSrc, /buildArticleJsonLd/);
  assert.match(detailSrc, /articleBreadcrumb/);

  for (const file of [
    'src/lib/content/localArticles.ts',
    'src/components/articles/LocalArticleView.tsx',
    'src/components/category/CategoryArticle.tsx',
    'src/app/[locale]/articles/page.tsx',
    'src/app/[locale]/articles/[slug]/page.tsx',
    'src/app/[locale]/products/[slug]/page.tsx',
    ...listLocalArticles('ru').map((a) => `docs/content/articles/${a.slug}.md`),
  ]) {
    const hits = lintText(readFileSync(file, 'utf8'), file, []);
    assert.deepEqual(hits, [], `${file} failed lint:ru-yo: ${JSON.stringify(hits)}`);
  }

  // 校验渲染后的 HTML 片段结构（确保 React SSR 正常且零占位符）
  const sample = getLocalArticle('en', 'folding-carton-styles');
  assert.ok(sample);
  const html = renderToStaticMarkup(
    React.createElement('article', null, React.createElement('h1', null, sample.title), localArticlePlainText(sample)),
  );
  assert.equal(PLACEHOLDER_LEAK.test(html), false);
});
