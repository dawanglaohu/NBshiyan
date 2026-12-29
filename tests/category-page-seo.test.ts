import React, { createElement } from 'react';

(globalThis as { React?: typeof React }).React = React;

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { renderToStaticMarkup } from 'react-dom/server';
import { NextIntlClientProvider } from 'next-intl';
import CategoryArticleView, { type CategorySpecDisplay } from '../src/components/category/CategoryArticle';
import { getRelatedArticlesForCategory, type LocalArticleSummary } from '../src/lib/content/localArticles';
import { loadCategoryArticle } from '../src/lib/seo/categoryMarkdown';
import { categoryMeta } from '../src/lib/seo/categoryMeta';
import { isCategoryLocaleLive } from '../src/lib/seo/categoryPages';
import { PUBLISHED_LOCALES } from '../src/i18n/published-locales';

function renderArticle(props: {
  key: string;
  locale?: 'en' | 'ru';
  poster?: { src: string; alt: string };
  spec?: CategorySpecDisplay | null;
  relatedArticles?: LocalArticleSummary[];
  calculatorHref?: string;
}) {
  const locale = props.locale ?? 'en';
  const article = loadCategoryArticle(props.key, locale)!;
  return renderToStaticMarkup(createElement(
    NextIntlClientProvider,
    { locale, messages: {} } as Parameters<typeof NextIntlClientProvider>[0],
    createElement(CategoryArticleView, {
      article,
      catalogHref: `/products#${props.key}`,
      catalogLabel: locale === 'ru' ? 'Смотреть в 3D-каталоге' : 'Preview in 3D catalog',
      productKey: props.key,
      poster: props.poster,
      locale,
      spec: props.spec,
      relatedArticles: props.relatedArticles,
      calculatorHref: props.calculatorHref,
    }),
  ));
}

test('category landing page exports revalidate=3600, generateStaticParams, full OpenGraph and Product JSON-LD', () => {
  const pageSrc = readFileSync('src/app/[locale]/products/[slug]/page.tsx', 'utf8');
  assert.match(pageSrc, /export const revalidate = 3600;/);
  assert.match(pageSrc, /export function generateStaticParams\(\)/);
  assert.match(pageSrc, /openGraph:\s*\{[\s\S]*type:\s*'website'[\s\S]*siteName:\s*'PackJoyU'[\s\S]*url[\s\S]*locale:\s*ogLocale/);
  assert.match(pageSrc, /buildProductJsonLd\(/);
  assert.match(pageSrc, /loadSpecs\(/);
  assert.match(pageSrc, /try\s*\{[\s\S]*loadSpecs\(\)[\s\S]*\}\s*catch/);
  assert.doesNotMatch(pageSrc, /dangerouslySetInnerHTML/);
  // setRequestLocale 必须在任何 notFound() 之前调用，否则静态/ISR 渲染未知或未发布 slug 时 not-found 会触发 headers() 报 500
  const bodyIdx = pageSrc.indexOf('export default async function CategoryPage');
  const setLocaleIdx = pageSrc.indexOf('setRequestLocale(locale);', bodyIdx);
  const firstNotFoundIdx = pageSrc.indexOf('notFound()', bodyIdx);
  assert.ok(bodyIdx >= 0 && setLocaleIdx > bodyIdx && firstNotFoundIdx > setLocaleIdx, 'setRequestLocale must precede notFound()');

  const expectedCount = PUBLISHED_LOCALES.filter(isCategoryLocaleLive).length * categoryMeta.length;
  assert.equal(expectedCount, 11);
});

test('CategoryArticle forwards ?product=<key>, renders poster + 3D preview entry, and hides specs when empty', () => {
  const html = renderArticle({
    key: 'gift-boxes',
    poster: {
      src: '/images/posters/custom-gift-boxes.b8d335bc.webp',
      alt: 'Gift Boxes: custom packaging by PackJoyU',
    },
    spec: null,
  });
  assert.match(html, /href="(?:\/en)?\/contact\?product=gift-boxes"/);
  assert.match(html, /data-testid="category-preview"/);
  assert.match(html, /src="\/images\/posters\/custom-gift-boxes\.b8d335bc\.webp"/);
  assert.match(html, /alt="Gift Boxes: custom packaging by PackJoyU"/);
  assert.match(html, /data-testid="catalog-return-link"[^>]*>Preview in 3D catalog</);
  assert.doesNotMatch(html, /data-testid="category-specs"/);
});

test('CategoryArticle renders confirmed CategorySpec values and rejects non-https certification URLs', () => {
  const html = renderArticle({
    key: 'wine-boxes',
    locale: 'en',
    spec: {
      size: { min: { l: 80, w: 80, h: 250 }, max: { l: 360, w: 260, h: 420 }, unit: 'mm' },
      material: 'Rigid greyboard with art paper wrap',
      moq: { value: 500, unit: 'pcs' },
      leadTime: { min: 15, max: 20, unit: 'day' },
      tradeTerms: ['FOB', 'CIF'],
      certifications: [
        { name: 'Verified Cert', certNo: 'CERT-1', url: 'https://issuer.example/cert-1' },
        { name: 'Unsafe Cert', url: 'javascript:alert(1)' },
      ],
    },
  });
  assert.match(html, /data-testid="category-specs"/);
  assert.match(html, /80 × 80 × 250 – 360 × 260 × 420 mm/);
  assert.match(html, /Rigid greyboard with art paper wrap/);
  assert.match(html, /500 pcs/);
  assert.match(html, /15–20 days/);
  assert.match(html, /FOB, CIF/);
  assert.match(html, /href="https:\/\/issuer\.example\/cert-1" rel="noopener noreferrer"/);
  assert.doesNotMatch(html, /javascript:/i);
});

test('CategoryArticle renders Related Packaging Guides and Box Calculator link in EN and RU', () => {
  const pageSrc = readFileSync('src/app/[locale]/products/[slug]/page.tsx', 'utf8');
  assert.match(pageSrc, /getRelatedArticlesForCategory\(/);
  assert.match(pageSrc, /\/tools\/box-calculator\?product=/);

  const enHtml = renderArticle({
    key: 'wine-boxes',
    locale: 'en',
    relatedArticles: getRelatedArticlesForCategory('wine-boxes', 'en'),
    calculatorHref: '/tools/box-calculator?product=wine-boxes',
  });
  assert.match(enHtml, /data-testid="category-related-guides"/);
  assert.match(enHtml, /<h2>Related Packaging Guides<\/h2>/);
  assert.match(enHtml, /href="(?:\/en)?\/articles\/wine-box-sizes-and-inserts-guide"/);
  assert.match(enHtml, /data-testid="category-calculator-link"/);
  assert.match(enHtml, /href="(?:\/en)?\/tools\/box-calculator\?product=wine-boxes"/);

  const ruHtml = renderArticle({
    key: 'gift-cards',
    locale: 'ru',
    relatedArticles: getRelatedArticlesForCategory('gift-cards', 'ru'),
    calculatorHref: '/tools/box-calculator?product=gift-cards',
  });
  assert.match(ruHtml, /<h2>Полезные руководства<\/h2>/);
  assert.match(ruHtml, /href="(?:\/ru)?\/articles\/kak-podgotovit-maket-korobki-k-pechati"/);
  assert.match(ruHtml, /href="(?:\/ru)?\/tools\/box-calculator\?product=gift-cards"/);
});

test('home page fixes AboutHomeBlock branch and provides non-empty descriptive alt on all entry thumbnails', () => {
  const home = readFileSync('src/app/[locale]/page.tsx', 'utf8');
  assert.match(home, /\{aboutVisible && about \? <AboutHomeBlock content=\{about\} aboutVisible=\{aboutVisible\} \/> : null\}/);
  assert.doesNotMatch(home, /aboutVisible \? null : <AboutHomeBlock/);
  assert.match(home, /<img src=\{p\.poster\} alt=\{prodT\('alt', \{ name: names\(p\.slug\) \}\)\}/);
  assert.doesNotMatch(home, /<img src=\{p\.poster\} alt=""/);
});
