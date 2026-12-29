import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  buildDesignCategoryHref,
  buildDesignInquiryHref,
  localeFromAcceptLanguage,
  parseSafeDesignConfig,
  resolveDesignProduct,
  resolveProductKey,
} from '../src/lib/shared-design/resolve';
import {
  INQUIRY_DESIGN_ID_RE,
  buildInquiryItems,
  parseInquiryEntryParams,
} from '../src/lib/inquiry/design';
import { DESIGN_ID_RE } from '../src/lib/server/designs';
import { categoryProducts } from '../src/data/categories';
import type { PublishedModel } from '../src/lib/server/published-models';
import { lintText } from '../scripts/lint-ru-yo.mjs';

const samplePublishedModel: PublishedModel = {
  id: 'cm12345678901234567890',
  productSlug: 'gift-boxes',
  category: 'gift-boxes',
  sortOrder: 1,
  animated: true,
  customizable: null,
  slugs: { en: 'custom-gift-boxes', ru: 'podarochnye-korobki' },
  glbUrl: '/api/models/cm12345678901234567890/glb?v=abc123',
  lodUrl: null,
  posterUrl: '/api/models/cm12345678901234567890/poster?v=abc123',
};

test('resolveProductKey 支持 category key、productSlug 与 EN/RU 品类 slug 反查', () => {
  assert.equal(resolveProductKey({ productSlug: 'corrugated-boxes', category: 'corrugated-boxes' }), 'corrugated-boxes');
  assert.equal(resolveProductKey({ productSlug: 'custom-wine-boxes', category: null }), 'wine-boxes');
  assert.equal(resolveProductKey({ productSlug: 'podarochnye-korobki', category: null }), 'gift-boxes');
  assert.equal(resolveProductKey({ productSlug: 'unknown-pack-item', category: null }), null);
});

test('resolveDesignProduct 优先使用合法的已发布 Model3D，非法资源安全回退本地模型与海报', () => {
  // 命中 config.modelId 的已发布模型
  const fromModelId = resolveDesignProduct(
    {
      productSlug: 'gift-boxes',
      category: 'gift-boxes',
      config: { modelId: samplePublishedModel.id },
    },
    [samplePublishedModel],
  );
  assert.equal(fromModelId.productKey, 'gift-boxes');
  assert.equal(fromModelId.modelUrl, samplePublishedModel.glbUrl);
  assert.equal(fromModelId.posterUrl, samplePublishedModel.posterUrl);
  assert.equal(fromModelId.premium, true);
  assert.equal(fromModelId.animated, true);

  // 已发布模型带危险外部地址时拒绝并安全回退到本地资源
  const unsafeModel: PublishedModel = {
    ...samplePublishedModel,
    glbUrl: 'https://evil.example/a.glb',
    posterUrl: 'javascript:alert(1)',
  };
  const fallback = resolveDesignProduct(
    { productSlug: 'gift-boxes', category: 'gift-boxes', config: { modelId: unsafeModel.id } },
    [unsafeModel],
  );
  assert.ok(fallback.modelUrl?.startsWith('/models/gift-box'));
  assert.ok(fallback.posterUrl.startsWith('/images/posters/custom-gift-boxes'));

  // 未知产品不崩溃，安全回退到占位图
  const unknown = resolveDesignProduct({ productSlug: 'mystery-box', category: null, config: {} }, []);
  assert.equal(unknown.productKey, null);
  assert.equal(unknown.modelUrl, undefined);
  assert.equal(unknown.posterUrl, '/images/placeholder.svg');
});

test('parseSafeDesignConfig 按白名单解析配置，严格拒绝非法和未知字段', () => {
  const valid = parseSafeDesignConfig({
    size: { length: 240, width: 180, height: 80, unit: 'mm' },
    material: 'corrugated-e-flute',
    finishes: ['matte-lamination', 'foil-stamping'],
    colors: { outer: '#1a2b3c', inner: '#ffffff' },
    quantity: 2000,
    logo: { placement: 'top-lid', scale: 1.2, offset: [0, 0.1], rotation: 0 },
  });
  assert.deepEqual(valid.size, { length: 240, width: 180, height: 80, unit: 'mm' });
  assert.equal(valid.material, 'corrugated-e-flute');
  assert.deepEqual(valid.finishes, ['matte-lamination', 'foil-stamping']);
  assert.equal(valid.quantity, 2000);

  // 包含未知字段（strict schema 拒绝）或非法颜色时安全返回空对象
  assert.deepEqual(parseSafeDesignConfig({ evil: '<script>alert(1)</script>' }), {});
  assert.deepEqual(parseSafeDesignConfig({ colors: { outer: 'red; background:url(x)' } }), {});
  assert.deepEqual(parseSafeDesignConfig(null), {});
});

test('buildDesignInquiryHref 与 buildDesignCategoryHref 正确携带产品上下文且不生成 404', () => {
  assert.equal(
    buildDesignInquiryHref({ id: 'abcDEF1234567890', productSlug: 'wine-boxes', category: 'wine-boxes' }),
    '/contact?product=wine-boxes&design=abcDEF1234567890',
  );
  assert.equal(
    buildDesignInquiryHref({ id: 'abcDEF1234567890', productSlug: 'unknown-slug', category: null }),
    '/contact?design=abcDEF1234567890',
  );
  assert.equal(buildDesignCategoryHref('en', 'wine-boxes'), '/products/custom-wine-boxes');
  assert.equal(buildDesignCategoryHref('ru', 'wine-boxes'), '/products#wine-boxes');
  assert.equal(buildDesignCategoryHref('en', null), '/products');
});

test('localeFromAcceptLanguage 准确区分 ru 与默认 en', () => {
  assert.equal(localeFromAcceptLanguage('ru-RU,ru;q=0.9,en;q=0.8'), 'ru');
  assert.equal(localeFromAcceptLanguage('ru'), 'ru');
  assert.equal(localeFromAcceptLanguage('en-US,en;q=0.9'), 'en');
  assert.equal(localeFromAcceptLanguage(null), 'en');
});

test('分享着陆页源码安全契约：noindex/nofollow、不改 three 原文件、俄语 ё 全绿', () => {
  const files = [
    'src/app/[locale]/s/[id]/page.tsx',
    'src/app/s/[id]/page.tsx',
    'src/app/s/layout.tsx',
    'src/components/shared-design/SharedDesignPreview.tsx',
    'src/lib/shared-design/resolve.ts',
  ];
  for (const file of files) {
    const src = readFileSync(file, 'utf8');
    const hits = lintText(src, file, []);
    assert.deepEqual(hits, [], `${file} failed lint:ru-yo: ${JSON.stringify(hits)}`);
  }

  for (const route of ['src/app/[locale]/s/[id]/page.tsx', 'src/app/s/[id]/page.tsx', 'src/app/s/layout.tsx']) {
    const src = readFileSync(route, 'utf8');
    assert.match(src, /index:\s*false,\s*follow:\s*false/, `${route} must keep noindex, nofollow`);
  }

  const localePage = readFileSync('src/app/[locale]/s/[id]/page.tsx', 'utf8');
  assert.match(localePage, /SharedDesignPreview/);
  assert.match(localePage, /buildDesignInquiryHref/);
  assert.match(localePage, /notFound\(\)/);

  const rootPage = readFileSync('src/app/s/[id]/page.tsx', 'utf8');
  assert.match(rootPage, /lookupDesignForPage/);
  assert.match(rootPage, /redirect\(`\/\$\{r\.design\.locale\}\/s\/\$\{r\.design\.id\}`\)/);
  assert.match(rootPage, /notFound\(\)/);
});

test('InquiryWizard 透传 design 参数：校验规则与服务端 DESIGN_ID_RE 一致，仅绑到匹配产品', () => {
  assert.equal(INQUIRY_DESIGN_ID_RE.source, DESIGN_ID_RE.source);
  const known = new Set(categoryProducts.map((p) => p.slug));
  const isKnown = (slug: string) => known.has(slug);

  // 1) 从 /s/[id] 跳转生成的标准链接：/contact?product=wine-boxes&design=<id>
  const href = buildDesignInquiryHref({ id: 'abcDEF1234567890', productSlug: 'wine-boxes', category: 'wine-boxes' });
  const query = href.slice(href.indexOf('?'));
  const entry = parseInquiryEntryParams(query, isKnown);
  assert.deepEqual(entry, {
    fromQuote: false,
    hasProductParam: true,
    entryProduct: 'wine-boxes',
    designId: 'abcDEF1234567890',
    fallbackProductSlug: null,
  });

  // 仅选原产品 → 附带 designId
  assert.deepEqual(
    buildInquiryItems({
      selected: ['wine-boxes'],
      entryProduct: entry.entryProduct,
      designId: entry.designId,
      quantity: 1000,
      config: { material: 'kraft' },
    }),
    [{ productSlug: 'wine-boxes', quantity: 1000, config: { material: 'kraft' }, designId: 'abcDEF1234567890' }],
  );

  // 加选第二个产品 → 只挂在匹配产品 wine-boxes 上
  assert.deepEqual(
    buildInquiryItems({
      selected: ['wine-boxes', 'gift-boxes'],
      entryProduct: entry.entryProduct,
      designId: entry.designId,
    }),
    [
      { productSlug: 'wine-boxes', designId: 'abcDEF1234567890' },
      { productSlug: 'gift-boxes' },
    ],
  );

  // 用户主动取消原产品、改选无关产品 → 不把 designId 误挂到 gift-boxes
  assert.deepEqual(
    buildInquiryItems({
      selected: ['gift-boxes'],
      entryProduct: entry.entryProduct,
      designId: entry.designId,
    }),
    [{ productSlug: 'gift-boxes' }],
  );

  // 2) 已退役/非展示静态品类（如 eco-paper-cups）仍可安全兜底提交 designId
  const retired = parseInquiryEntryParams('?product=eco-paper-cups&design=abcDEF1234', isKnown);
  assert.equal(retired.entryProduct, null);
  assert.equal(retired.designId, 'abcDEF1234');
  assert.equal(retired.fallbackProductSlug, 'eco-paper-cups');
  assert.deepEqual(
    buildInquiryItems({
      selected: [],
      entryProduct: retired.entryProduct,
      designId: retired.designId,
      fallbackProductSlug: retired.fallbackProductSlug,
    }),
    [{ productSlug: 'eco-paper-cups', designId: 'abcDEF1234' }],
  );

  // 3) 无 product 仅 ?design=<id> 时，用户勾选产品可正确绑定
  const designOnly = parseInquiryEntryParams('?design=abcDEF1234567890', isKnown);
  assert.equal(designOnly.entryProduct, null);
  assert.equal(designOnly.designId, 'abcDEF1234567890');
  assert.deepEqual(
    buildInquiryItems({
      selected: ['corrugated-boxes'],
      entryProduct: designOnly.entryProduct,
      designId: designOnly.designId,
    }),
    [{ productSlug: 'corrugated-boxes', designId: 'abcDEF1234567890' }],
  );

  // 4) 非法 design 参数与 from=quote 均静默忽略，绝不引发 400
  for (const bad of ['short', 'bad!char1234', 'tooLongDesignId123456']) {
    const parsed = parseInquiryEntryParams(`?product=wine-boxes&design=${encodeURIComponent(bad)}`, isKnown);
    assert.equal(parsed.designId, null);
    assert.deepEqual(
      buildInquiryItems({ selected: ['wine-boxes'], entryProduct: parsed.entryProduct, designId: parsed.designId }),
      [{ productSlug: 'wine-boxes' }],
    );
  }
  const quoteEntry = parseInquiryEntryParams('?from=quote&product=wine-boxes&design=abcDEF1234567890', isKnown);
  assert.equal(quoteEntry.fromQuote, true);
  assert.equal(quoteEntry.designId, null);

  // 5) 源码接线契约检查
  const wizardSrc = readFileSync('src/components/inquiry/InquiryWizard.tsx', 'utf8');
  assert.match(wizardSrc, /parseInquiryEntryParams/);
  assert.match(wizardSrc, /buildInquiryItems/);
});
