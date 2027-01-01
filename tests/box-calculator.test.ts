import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  BOX_DIM_MAX_MM,
  BOX_DIM_MIN_MM,
  BOX_PRESETS,
  BOX_QTY_MAX,
  BOX_QTY_MIN,
  DEFAULT_PALLET_MAX_HEIGHT_MM,
  buildCalculatorQuoteHref,
  calculateBoxSpecs,
  presetForProductSlug,
  type BoxPresetId,
} from '../src/lib/tools/boxCalculator';
import {
  INQUIRY_PREFILL_SUMMARY_MAX_LEN,
  formatCalculatorPrefillSummary,
  mapQuantityToTier,
  parseInquiryCalculatorPrefill,
} from '../src/lib/inquiry/prefill';
import { parseInquiryEntryParams } from '../src/lib/inquiry/design';
import { categoryProducts } from '../src/data/categories';

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), 'utf8');

test('all 7 box presets compute exact outer dims, CBM, volumetric weights (/5000 & /6000) and map to active categories', () => {
  assert.equal(BOX_PRESETS.length, 7);
  const activeSlugs = new Set(categoryProducts.map((p) => p.slug));
  const expectedWalls: Record<BoxPresetId, { wall: number; category: string; flatPack: boolean }> = {
    'corrugated-e': { wall: 3, category: 'corrugated-boxes', flatPack: true },
    'corrugated-b': { wall: 4, category: 'corrugated-boxes', flatPack: true },
    'corrugated-c': { wall: 5, category: 'corrugated-boxes', flatPack: true },
    'corrugated-bc': { wall: 8, category: 'corrugated-boxes', flatPack: true },
    'folding-carton': { wall: 1.5, category: 'color-boxes', flatPack: true },
    'rigid-gift': { wall: 5, category: 'gift-boxes', flatPack: false },
    'wine-box': { wall: 6, category: 'wine-boxes', flatPack: false },
  };

  for (const preset of BOX_PRESETS) {
    const exp = expectedWalls[preset.id];
    assert.equal(preset.wallAllowanceMm, exp.wall, preset.id);
    assert.equal(preset.categoryKey, exp.category, preset.id);
    assert.equal(preset.flatPack, exp.flatPack, preset.id);
    assert.ok(activeSlugs.has(preset.categoryKey), `${preset.categoryKey} must be an active category`);

    const out = calculateBoxSpecs({
      presetId: preset.id,
      innerLengthMm: 300,
      innerWidthMm: 200,
      innerHeightMm: 100,
      quantity: 1000,
      palletType: 'euro',
    });
    assert.equal(out.ok, true, preset.id);
    if (!out.ok) continue;

    const oL = 300 + exp.wall * 2;
    const oW = 200 + exp.wall * 2;
    const oH = 100 + exp.wall * 2;
    assert.deepEqual(out.data.outerMm, { length: oL, width: oW, height: oH }, preset.id);

    const expectedUnitCbm = (oL * oW * oH) / 1_000_000_000;
    assert.ok(Math.abs(out.data.unitCbm - expectedUnitCbm) < 1e-12, preset.id);
    assert.ok(Math.abs(out.data.totalCbm - expectedUnitCbm * 1000) < 1e-9, preset.id);

    const expectedVol5000 = (oL * oW * oH) / 5_000_000;
    const expectedVol6000 = (oL * oW * oH) / 6_000_000;
    assert.ok(Math.abs(out.data.volumetricWeight5000Kg - expectedVol5000) < 1e-12, preset.id);
    assert.ok(Math.abs(out.data.volumetricWeight6000Kg - expectedVol6000) < 1e-12, preset.id);
    assert.ok(Math.abs(out.data.totalVolumetricWeight5000Kg - expectedVol5000 * 1000) < 1e-9, preset.id);
    assert.ok(Math.abs(out.data.totalVolumetricWeight6000Kg - expectedVol6000 * 1000) < 1e-9, preset.id);
    assert.equal(out.data.flatPackAvailable, exp.flatPack, preset.id);
  }
});

test('input validation enforces dimension (20-2000mm), quantity (100-500000), and finite numeric bounds', () => {
  // Exact min and max boundaries pass
  const minOk = calculateBoxSpecs({
    presetId: 'folding-carton',
    innerLengthMm: BOX_DIM_MIN_MM,
    innerWidthMm: BOX_DIM_MIN_MM,
    innerHeightMm: BOX_DIM_MIN_MM,
    quantity: BOX_QTY_MIN,
    palletType: 'euro',
  });
  assert.equal(minOk.ok, true);

  const maxOk = calculateBoxSpecs({
    presetId: 'corrugated-bc',
    innerLengthMm: BOX_DIM_MAX_MM,
    innerWidthMm: BOX_DIM_MAX_MM,
    innerHeightMm: BOX_DIM_MAX_MM,
    quantity: BOX_QTY_MAX,
    palletType: 'us',
  });
  assert.equal(maxOk.ok, true);
  if (maxOk.ok) {
    assert.equal(maxOk.data.pallet.oversized, true);
    assert.equal(maxOk.data.pallet.boxesPerPallet, 0);
    assert.equal(maxOk.data.pallet.estimatedPallets, null);
  }

  // Out-of-range and non-finite inputs fail cleanly
  const outOfRange = calculateBoxSpecs({
    presetId: 'corrugated-e',
    innerLengthMm: 19,
    innerWidthMm: 2001,
    innerHeightMm: Number.NaN,
    quantity: 99,
    palletType: 'euro',
  });
  assert.equal(outOfRange.ok, false);
  if (!outOfRange.ok) {
    assert.equal(outOfRange.errors.innerLengthMm, 'range');
    assert.equal(outOfRange.errors.innerWidthMm, 'range');
    assert.equal(outOfRange.errors.innerHeightMm, 'invalid');
    assert.equal(outOfRange.errors.quantity, 'range');
  }

  const badQty = calculateBoxSpecs({
    presetId: 'corrugated-e',
    innerLengthMm: 200,
    innerWidthMm: 150,
    innerHeightMm: 100,
    quantity: 500_001,
    palletType: 'euro',
  });
  assert.equal(badQty.ok, false);
  if (!badQty.ok) assert.equal(badQty.errors.quantity, 'range');

  const floatQty = calculateBoxSpecs({
    presetId: 'corrugated-e',
    innerLengthMm: 200,
    innerWidthMm: 150,
    innerHeightMm: 100,
    quantity: 250.5,
    palletType: 'euro',
  });
  assert.equal(floatQty.ok, false);
  if (!floatQty.ok) assert.equal(floatQty.errors.quantity, 'invalid');
});

test('pallet calculation compares 0° vs 90° rotation and selects optimal layout for Euro and US pallets', () => {
  // Folding carton wall = 1.5mm -> +3mm outer.
  // Choose inner 390x290x247 => outer 393x293x250 on Euro pallet (1200x800, stack 1500):
  // 0°: floor(1200/393)=3, floor(800/293)=2 => 6 per layer
  // 90°: floor(1200/293)=4, floor(800/393)=2 => 8 per layer (90° wins!)
  // layers: floor(1500/250) = 6 => 48 boxes/pallet; qty=100 => ceil(100/48)=3 pallets
  const rotatedEuro = calculateBoxSpecs({
    presetId: 'folding-carton',
    innerLengthMm: 390,
    innerWidthMm: 290,
    innerHeightMm: 247,
    quantity: 100,
    palletType: 'euro',
  });
  assert.equal(rotatedEuro.ok, true);
  if (rotatedEuro.ok) {
    assert.equal(rotatedEuro.data.pallet.perLayerStandard, 6);
    assert.equal(rotatedEuro.data.pallet.perLayerRotated, 8);
    assert.equal(rotatedEuro.data.pallet.perLayer, 8);
    assert.equal(rotatedEuro.data.pallet.orientation, 'rotated-90');
    assert.equal(rotatedEuro.data.pallet.cols, 4);
    assert.equal(rotatedEuro.data.pallet.rows, 2);
    assert.equal(rotatedEuro.data.pallet.layers, 6);
    assert.equal(rotatedEuro.data.pallet.boxesPerPallet, 48);
    assert.equal(rotatedEuro.data.pallet.estimatedPallets, 3);
    assert.equal(rotatedEuro.data.pallet.maxStackHeightMm, DEFAULT_PALLET_MAX_HEIGHT_MM);
  }

  // On US pallet (1200x1000): inner 590x240x297 with folding-carton (+3mm) => outer 593x243x300:
  // 0°: floor(1200/593)=2, floor(1000/243)=4 => 8 per layer
  // 90°: floor(1200/243)=4, floor(1000/593)=1 => 4 per layer (0° wins!)
  // layers: floor(1500/300)=5 => 40 boxes/pallet; qty=200 => 5 pallets
  const standardUs = calculateBoxSpecs({
    presetId: 'folding-carton',
    innerLengthMm: 590,
    innerWidthMm: 240,
    innerHeightMm: 297,
    quantity: 200,
    palletType: 'us',
  });
  assert.equal(standardUs.ok, true);
  if (standardUs.ok) {
    assert.equal(standardUs.data.pallet.perLayerStandard, 8);
    assert.equal(standardUs.data.pallet.perLayerRotated, 4);
    assert.equal(standardUs.data.pallet.perLayer, 8);
    assert.equal(standardUs.data.pallet.orientation, 'standard-0');
    assert.equal(standardUs.data.pallet.layers, 5);
    assert.equal(standardUs.data.pallet.boxesPerPallet, 40);
    assert.equal(standardUs.data.pallet.estimatedPallets, 5);
  }

  // Height exceeding 1500mm stack cap => oversized
  const tooTall = calculateBoxSpecs({
    presetId: 'corrugated-e',
    innerLengthMm: 300,
    innerWidthMm: 200,
    innerHeightMm: 1550,
    quantity: 100,
    palletType: 'euro',
  });
  assert.equal(tooTall.ok, true);
  if (tooTall.ok) {
    assert.equal(tooTall.data.pallet.layers, 0);
    assert.equal(tooTall.data.pallet.boxesPerPallet, 0);
    assert.equal(tooTall.data.pallet.oversized, true);
    assert.equal(tooTall.data.pallet.estimatedPallets, null);
  }
});

test('presetForProductSlug and buildCalculatorQuoteHref produce safe normalized URLs', () => {
  assert.equal(presetForProductSlug('corrugated-boxes'), 'corrugated-e');
  assert.equal(presetForProductSlug('color-boxes'), 'folding-carton');
  assert.equal(presetForProductSlug('gift-boxes'), 'rigid-gift');
  assert.equal(presetForProductSlug('wine-boxes'), 'wine-box');
  assert.equal(presetForProductSlug('corrugated-bc'), 'corrugated-bc');
  assert.equal(presetForProductSlug('unknown-slug'), 'corrugated-e');
  assert.equal(presetForProductSlug(null), 'corrugated-e');

  const href = buildCalculatorQuoteHref({
    presetId: 'rigid-gift',
    innerLengthMm: 260,
    innerWidthMm: 200,
    innerHeightMm: 90,
    quantity: 1500,
  });
  assert.equal(href, '/contact?product=gift-boxes&dims=260x200x90&qty=1500&style=rigid-gift');

  // Out-of-range inputs are safely clamped
  const clamped = buildCalculatorQuoteHref({
    presetId: 'corrugated-e',
    innerLengthMm: 5,
    innerWidthMm: 99999,
    innerHeightMm: Number.NaN,
    quantity: -50,
  });
  assert.equal(clamped, '/contact?product=corrugated-boxes&dims=20x2000x100&qty=100&style=corrugated-e');

  // 1-decimal dimensions are preserved across URL serialization instead of rounding to integers
  const decimalHref = buildCalculatorQuoteHref({
    presetId: 'corrugated-e',
    innerLengthMm: 249.6,
    innerWidthMm: 180.4,
    innerHeightMm: 90.5,
    quantity: 1000,
  });
  assert.equal(decimalHref, '/contact?product=corrugated-boxes&dims=249.6x180.4x90.5&qty=1000&style=corrugated-e');

  // More than 1 decimal place rounds cleanly to 1 decimal place before serialization
  const roundedDecimalHref = buildCalculatorQuoteHref({
    presetId: 'folding-carton',
    innerLengthMm: 249.66,
    innerWidthMm: 180.44,
    innerHeightMm: 90.55,
    quantity: 1000,
  });
  assert.equal(roundedDecimalHref, '/contact?product=color-boxes&dims=249.7x180.4x90.6&qty=1000&style=folding-carton');
});

test('decimal inner dimensions round-trip end-to-end across calculator, URL, EN/RU size field and notes with 1-decimal precision', () => {
  const calcOut = calculateBoxSpecs({
    presetId: 'corrugated-e',
    innerLengthMm: 249.6,
    innerWidthMm: 180.4,
    innerHeightMm: 90.5,
    quantity: 1000,
    palletType: 'euro',
  });
  assert.equal(calcOut.ok, true);
  if (!calcOut.ok) return;
  assert.deepEqual(calcOut.data.innerMm, { length: 249.6, width: 180.4, height: 90.5 });
  assert.deepEqual(calcOut.data.outerMm, { length: 255.6, width: 186.4, height: 96.5 });

  const href = buildCalculatorQuoteHref({
    presetId: calcOut.data.preset.id,
    innerLengthMm: calcOut.data.innerMm.length,
    innerWidthMm: calcOut.data.innerMm.width,
    innerHeightMm: calcOut.data.innerMm.height,
    quantity: calcOut.data.quantity,
  });
  assert.equal(href, '/contact?product=corrugated-boxes&dims=249.6x180.4x90.5&qty=1000&style=corrugated-e');

  const prefill = parseInquiryCalculatorPrefill(href.slice(href.indexOf('?')));
  assert.deepEqual(prefill, {
    dims: { length: 249.6, width: 180.4, height: 90.5 },
    dimsText: '249.6 × 180.4 × 90.5 mm',
    quantity: 1000,
    qtyTier: '1k',
    style: 'corrugated-e',
    suggestedProduct: 'corrugated-boxes',
    suggestedMaterial: 'corrugated',
  });

  const summaryEn = formatCalculatorPrefillSummary(prefill!, {
    locale: 'en',
    styleLabel: 'Corrugated E-flute (3 mm)',
    labels: { prefix: 'Box calculator specs', size: 'Inner size', qty: 'Target qty', unitMm: 'mm' },
  });
  assert.equal(
    summaryEn,
    'Box calculator specs: Corrugated E-flute (3 mm) | Inner size: 249.6 × 180.4 × 90.5 mm | Target qty: 1,000',
  );

  const summaryRu = formatCalculatorPrefillSummary(prefill!, {
    locale: 'ru',
    styleLabel: 'Гофрокартон E-профиль (3 мм)',
    labels: { prefix: 'Параметры из калькулятора', size: 'Внутренний размер', qty: 'Планируемое количество', unitMm: 'мм' },
  });
  assert.match(summaryRu, /Внутренний размер: 249\.6 × 180\.4 × 90\.5 мм/);
  assert.equal(summaryRu.includes('250 × 180 × 91'), false);

  // Boundary decimal validation on query params
  const boundaryOk = parseInquiryCalculatorPrefill('?dims=20.0x2000.0x90.5');
  assert.deepEqual(boundaryOk?.dims, { length: 20, width: 2000, height: 90.5 });
  assert.equal(boundaryOk?.dimsText, '20 × 2000 × 90.5 mm');

  assert.equal(parseInquiryCalculatorPrefill('?dims=19.9x180.4x90.5'), null); // below 20mm
  assert.equal(parseInquiryCalculatorPrefill('?dims=2000.1x180.4x90.5'), null); // above 2000mm
  assert.equal(parseInquiryCalculatorPrefill('?dims=249.65x180.4x90.5'), null); // more than 1 decimal place
  assert.equal(parseInquiryCalculatorPrefill('?dims=249.x180.4x90.5'), null); // dangling decimal point
  assert.equal(parseInquiryCalculatorPrefill('?dims=249,6x180.4x90.5'), null); // comma decimal in query

  // Calculator inputs allow 0.1 mm decimal stepping and decimal mobile keypad
  const calcComponentSrc = read('../src/components/tools/BoxCalculator.tsx');
  assert.equal((calcComponentSrc.match(/inputMode="decimal"/g) ?? []).length, 3);
  assert.equal((calcComponentSrc.match(/step=\{0\.1\}/g) ?? []).length, 3);
});

test('parseInquiryCalculatorPrefill validates params, preserves from=quote and design compatibility, and blocks XSS/oversized input', () => {
  const known = new Set(categoryProducts.map((p) => p.slug));
  const isKnown = (s: string) => known.has(s);

  // Valid round-trip from buildCalculatorQuoteHref
  const href = buildCalculatorQuoteHref({
    presetId: 'wine-box',
    innerLengthMm: 90,
    innerWidthMm: 90,
    innerHeightMm: 330,
    quantity: 2000,
  });
  const query = href.slice(href.indexOf('?'));
  const prefill = parseInquiryCalculatorPrefill(query);
  assert.deepEqual(prefill, {
    dims: { length: 90, width: 90, height: 330 },
    dimsText: '90 × 90 × 330 mm',
    quantity: 2000,
    qtyTier: '1k',
    style: 'wine-box',
    suggestedProduct: 'wine-boxes',
    suggestedMaterial: 'paperboard',
  });

  // Quantity tier mapping boundaries
  assert.equal(mapQuantityToTier(500), '500');
  assert.equal(mapQuantityToTier(1000), '1k');
  assert.equal(mapQuantityToTier(5000), '5k');
  assert.equal(mapQuantityToTier(12000), '10k');
  assert.equal(mapQuantityToTier(50000), '50k');

  // Summary formatting strips dangerous characters and respects max length
  const summaryEn = formatCalculatorPrefillSummary(prefill!, {
    locale: 'en',
    styleLabel: 'Wine box (6 mm) <script>',
    labels: { prefix: 'Box calculator specs', size: 'Inner size', qty: 'Target qty', unitMm: 'mm' },
  });
  assert.equal(summaryEn.includes('<'), false);
  assert.equal(summaryEn.includes('>'), false);
  assert.ok(summaryEn.length <= INQUIRY_PREFILL_SUMMARY_MAX_LEN);
  assert.match(summaryEn, /90 × 90 × 330 mm/);
  assert.match(summaryEn, /2,000/);

  // from=quote must completely bypass calculator prefill
  assert.equal(
    parseInquiryCalculatorPrefill('?from=quote&product=wine-boxes&dims=90x90x330&qty=2000&style=wine-box'),
    null,
  );

  // Coexistence with design=<id> leaves parseInquiryEntryParams intact
  const designQuery = '?product=wine-boxes&design=abcDEF1234567890&dims=90x90x330&qty=1000&style=wine-box';
  const entry = parseInquiryEntryParams(designQuery, isKnown);
  assert.equal(entry.designId, 'abcDEF1234567890');
  assert.equal(entry.entryProduct, 'wine-boxes');
  const calc = parseInquiryCalculatorPrefill(designQuery);
  assert.equal(calc?.style, 'wine-box');

  // Invalid / malicious parameters are rejected silently
  assert.equal(parseInquiryCalculatorPrefill(''), null);
  assert.equal(
    parseInquiryCalculatorPrefill(
      `?dims=${encodeURIComponent('<script>alert(1)</script>')}&qty=-5&style=evil-preset`,
    ),
    null,
  );
  assert.equal(parseInquiryCalculatorPrefill('?dims=10x20x30'), null); // below 20mm
  assert.equal(parseInquiryCalculatorPrefill('?dims=2001x200x100'), null); // above 2000mm
  assert.equal(parseInquiryCalculatorPrefill('?dims=300x200x100x50'), null);
  assert.equal(parseInquiryCalculatorPrefill('?qty=0'), null);
  assert.equal(parseInquiryCalculatorPrefill('?qty=1000.5'), null);
  assert.equal(parseInquiryCalculatorPrefill(`?qty=${'9'.repeat(20)}`), null);
  assert.equal(parseInquiryCalculatorPrefill(`?style=${'a'.repeat(5000)}`), null);

  // Partial valid params keep only the valid subset
  const partial = parseInquiryCalculatorPrefill('?dims=bad&qty=5000&style=corrugated-bc');
  assert.deepEqual(partial, {
    dims: null,
    dimsText: null,
    quantity: 5000,
    qtyTier: '5k',
    style: 'corrugated-bc',
    suggestedProduct: 'corrugated-boxes',
    suggestedMaterial: 'corrugated',
  });
});

test('bilingual copy keys, navigation/footer integration, and calculator page SEO wiring are complete', () => {
  const en = JSON.parse(read('../messages/en.json')) as Record<string, unknown>;
  const ru = JSON.parse(read('../messages/ru.json')) as Record<string, unknown>;

  const keysOf = (obj: unknown, prefix = ''): string[] =>
    obj && typeof obj === 'object'
      ? Object.entries(obj as Record<string, unknown>).flatMap(([k, v]) => keysOf(v, prefix ? `${prefix}.${k}` : k))
      : [prefix];

  assert.deepEqual(keysOf(en.BoxCalculator).sort(), keysOf(ru.BoxCalculator).sort());
  const enCalc = en.BoxCalculator as Record<string, string>;
  const ruCalc = ru.BoxCalculator as Record<string, string>;
  assert.ok(enCalc.metaDescription.length >= 70 && enCalc.metaDescription.length <= 160);
  assert.ok(ruCalc.metaDescription.length >= 70 && ruCalc.metaDescription.length <= 160);

  const pageSrc = read('../src/app/[locale]/tools/box-calculator/page.tsx');
  assert.match(pageSrc, /export const revalidate = 3600;/);
  assert.match(pageSrc, /export function generateStaticParams\(\)/);
  assert.match(pageSrc, /'@type': 'WebApplication'/);
  assert.match(pageSrc, /breadcrumbJsonLd\(/);
  assert.match(pageSrc, /path: '\/tools\/box-calculator'/);

  const headerSrc = read('../src/components/layout/SiteHeader.tsx');
  assert.match(headerSrc, /PUBLIC_ROUTES\.articles\.path/);
  assert.match(headerSrc, /PUBLIC_ROUTES\.products\.path/);
  assert.match(headerSrc, /PUBLIC_ROUTES\.contact\.path/);

  const footerSrc = read('../src/components/layout/SiteFooter.tsx');
  assert.match(footerSrc, /PUBLIC_ROUTES\.articles\.path/);
  assert.match(footerSrc, /PUBLIC_ROUTES\.boxCalculator\.path/);
  assert.match(footerSrc, /id="footer-contact-link"/);

  const wizardSrc = read('../src/components/inquiry/InquiryWizard.tsx');
  assert.match(wizardSrc, /parseInquiryCalculatorPrefill/);
  assert.match(wizardSrc, /formatCalculatorPrefillSummary/);
});
