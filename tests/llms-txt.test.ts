import { test } from 'node:test';
import assert from 'node:assert/strict';
import { unstable_doesMiddlewareMatch } from 'next/experimental/testing/server';
import { GET } from '../src/app/llms.txt/route';
import { buildLlmsTxt, LLMS_TXT_CACHE_CONTROL } from '../src/lib/seo/llmsTxt';
import { categoryMeta } from '../src/lib/seo/categoryMeta';
import { listLocalArticles } from '../src/lib/content/localArticles';
import { config as middlewareConfig } from '../src/middleware';

// 与 tests/unconfirmed-claims.test.ts 同口径的未确认商业声明禁词 + 占位符与未公开敏感信息红线
const FORBIDDEN_CLAIMS: RegExp[] = [
  /(reply|respond|response|get back|within|support|ответ\S*|в течение|поддержк\S*|(?<![а-яё])за(?![а-яё]))[^.\n]{0,30}24[\s-]*(hours?|h\b|час)/i,
  /24[\s-]*(hours?|h\b|час\S*)[^.\n]{0,20}(support|reply|response|turnaround|поддержк|ответ)/i,
  /24\s*\/\s*7|круглосуточн/i,
  /\b\d+\s*(?:[-–]\s*\d+\s*)?-?\s*(?:business[-\s]|working[-\s])?(?:days?|weeks?)\s+(?:lead[-\s]?time|turnaround|production|delivery|shipping|dispatch)|(?:lead[-\s]?times?|turnaround|production|delivery|ship(?:ping|s)?|dispatch|ready|samples?|proofs?)[^.\n()]{0,25}?\b\d+\s*(?:[-–]\s*\d+\s*)?(?:business\s+|working\s+)?(?:days?|weeks?)\b|\b\d+\s*[-–]\s*\d+\s*(?:business\s+|working\s+)?(?:days|weeks)\b/i,
  /(?:срок\S*|производств\S*|изготовлен\S*|доставк\S*|отгрузк\S*|образц\S*|образец|готов\S*)[^.\n()]{0,25}?\d+\s*(?:[-–]\s*\d+\s*)?(?:рабоч\S*\s+)?(?:дн|недел)|(?<![а-яё])за\s*\d+\s*(?:[-–]\s*\d+\s*)?(?:рабоч\S*\s+)?(?:дн|недел)|\d+\s*[-–]\s*\d+\s*(?:рабоч\S*\s+)?(?:дн|недел)/i,
  /\bMOQ\b[^.\n]{0,15}\d|min(imum)?\.?\s+order(\s+quantity)?[^.\n]{0,15}\d|\bfrom\s+\d[\d,.\s]*\s*(pcs|pieces|units)\b/i,
  /(?<![а-яё])от\s*\d[\d\s\u00a0\u202f]*\s*(шт|экз)|минимальн\S*\s+(тираж|заказ|парти)\S*[^.\n]{0,15}\d/i,
  /factory[-\s]direct/i,
  /food[-\s]safe/i,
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
  /\bFSC\b/,
  /\bISO\s*900\d|\bISO\s*1400\d/i,
  /\bEPS\b|polystyrene|styrofoam|пенопласт|полистирол/i,
  /heidelberg|хайдельберг|гейдельберг/i,
  /for\s+export|export\s+worldwide|worldwide\s+export|export\s+to\s+\d+\s+countries|экспорт/i,
  // 占位符与未公开个人/工厂邮箱及电话红线
  /\{\{|待\s*Ryan\s*确认|待确认|\bTBD\b/i,
  /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/i,
  /\+\d[\d\s-]{7,}/,
];

test('buildLlmsTxt: includes required sections, core routes, 11 EN categories, calculator, and bilingual local articles', () => {
  const site = 'https://geiom.com';
  const text = buildLlmsTxt({ siteUrl: site });

  // 必需结构段落
  for (const heading of [
    '# PackJoyU',
    '## Core Capabilities',
    '## Key Pages (EN & RU)',
    '## Active Product Categories (EN)',
    '## Free Packaging Tool',
    '## Packaging Guides (EN)',
    '## Packaging Guides (RU)',
    '## How to Request a Quote',
  ]) {
    assert.ok(text.includes(heading), `missing heading: ${heading}`);
  }

  // 核心页面与询盘入口
  for (const url of [
    `${site}/en`,
    `${site}/ru`,
    `${site}/en/products`,
    `${site}/ru/products`,
    `${site}/en/articles`,
    `${site}/ru/articles`,
    `${site}/en/contact`,
    `${site}/ru/contact`,
    `${site}/sitemap.xml`,
    `${site}/en/tools/box-calculator`,
    `${site}/ru/tools/box-calculator`,
  ]) {
    assert.ok(text.includes(url), `missing core URL: ${url}`);
  }

  // 11 个英文活跃品类全部列出，且不输出未上线的俄语品类路径
  assert.equal(categoryMeta.length, 11);
  for (const cat of categoryMeta) {
    assert.ok(
      text.includes(`${site}/en/products/${cat.en.slug}`),
      `missing active EN category URL: ${cat.en.slug}`,
    );
    assert.ok(
      !text.includes(`${site}/ru/products/${cat.ru.slug}`),
      `unexpected draft RU category URL: ${cat.ru.slug}`,
    );
  }

  // 动态包含全部本地 EN 与 RU 文章（共 22 篇：11 EN + 11 RU）
  const enArticles = listLocalArticles('en');
  const ruArticles = listLocalArticles('ru');
  assert.equal(enArticles.length, 11, 'expected 11 local EN articles');
  assert.equal(ruArticles.length, 11, 'expected 11 local RU articles');
  for (const a of enArticles) {
    assert.ok(text.includes(`${site}/en/articles/${a.slug}`), `missing EN article: ${a.slug}`);
  }
  for (const a of ruArticles) {
    assert.ok(text.includes(`${site}/ru/articles/${a.slug}`), `missing RU article: ${a.slug}`);
  }

  // 零占位符与零未确认商业声明
  for (const re of FORBIDDEN_CLAIMS) {
    assert.ok(!re.test(text), `llms.txt matched forbidden pattern ${re}`);
  }
});

test('buildLlmsTxt: dynamically reflects newly added articles and strips placeholder fragments', () => {
  const custom = buildLlmsTxt({
    siteUrl: 'https://geiom.com/',
    enArticles: [
      {
        slug: 'future-packaging-guide',
        locale: 'en',
        title: 'Future Packaging Guide',
        metaDescription: 'Practical planning checklist. Lead time: {{待Ryan确认}}.',
        excerpt: 'Practical planning checklist.',
        relatedCategoryKeys: [],
        alt: { en: 'future-packaging-guide' },
        wordCount: 500,
        readingMinutes: 3,
      },
    ],
    ruArticles: [
      {
        slug: 'budushchee-rukovodstvo',
        locale: 'ru',
        title: 'Руководство по выбору коробки',
        metaDescription: 'Краткий обзор конструкций и расчёта объёма.',
        excerpt: 'Краткий обзор конструкций.',
        relatedCategoryKeys: [],
        alt: { ru: 'budushchee-rukovodstvo' },
        wordCount: 400,
        readingMinutes: 2,
      },
    ],
  });

  assert.ok(custom.includes('https://geiom.com/en/articles/future-packaging-guide'));
  assert.ok(custom.includes('https://geiom.com/ru/articles/budushchee-rukovodstvo'));
  assert.ok(custom.includes('Practical planning checklist.'));
  assert.ok(!custom.includes('{{'));
  assert.ok(!custom.includes('待Ryan确认'));
});

test('GET /llms.txt: returns text/plain utf-8 with cache headers across environments without sensitive info', async () => {
  const prevAppEnv = process.env.APP_ENV;
  const prevSiteUrl = process.env.NEXT_PUBLIC_SITE_URL;
  try {
    process.env.APP_ENV = 'preview';
    process.env.NEXT_PUBLIC_SITE_URL = 'https://geiom.com';
    const res = GET();
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('content-type'), 'text/plain; charset=utf-8');
    assert.equal(res.headers.get('cache-control'), LLMS_TXT_CACHE_CONTROL);
    const body = await res.text();
    assert.ok(body.startsWith('# PackJoyU\n'));
    assert.ok(body.includes('https://geiom.com/en/tools/box-calculator'));
    for (const re of FORBIDDEN_CLAIMS) {
      assert.ok(!re.test(body), `GET /llms.txt body matched forbidden pattern ${re}`);
    }
  } finally {
    if (prevAppEnv === undefined) delete process.env.APP_ENV;
    else process.env.APP_ENV = prevAppEnv;
    if (prevSiteUrl === undefined) delete process.env.NEXT_PUBLIC_SITE_URL;
    else process.env.NEXT_PUBLIC_SITE_URL = prevSiteUrl;
  }
});

test('/llms.txt is excluded from middleware matcher (no NEXT_LOCALE redirect or Set-Cookie)', () => {
  assert.equal(
    unstable_doesMiddlewareMatch({ config: middlewareConfig, url: '/llms.txt' }),
    false,
    '/llms.txt must not match middleware',
  );
  assert.equal(
    unstable_doesMiddlewareMatch({ config: middlewareConfig, url: '/llms.txt?v=1' }),
    false,
    '/llms.txt with query must not match middleware',
  );
});
