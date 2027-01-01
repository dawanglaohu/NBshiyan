'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Link } from '@/i18n/navigation';
import {
  BOX_DIM_MAX_MM,
  BOX_DIM_MIN_MM,
  BOX_PRESETS,
  BOX_QTY_MAX,
  BOX_QTY_MIN,
  PALLET_TYPES,
  buildCalculatorQuoteHref,
  calculateBoxSpecs,
  getBoxPreset,
  presetForProductSlug,
  type BoxPresetId,
  type PalletType,
} from '@/lib/tools/boxCalculator';
import './BoxCalculator.css';

const QUICK_EXAMPLES: readonly {
  id: 'mailerSmall' | 'mailerMedium' | 'giftBox' | 'wineSingle';
  presetId: BoxPresetId;
  l: number;
  w: number;
  h: number;
  qty: number;
}[] = [
  { id: 'mailerSmall', presetId: 'corrugated-e', l: 200, w: 150, h: 80, qty: 1000 },
  { id: 'mailerMedium', presetId: 'corrugated-b', l: 320, w: 240, h: 120, qty: 2000 },
  { id: 'giftBox', presetId: 'rigid-gift', l: 260, w: 200, h: 90, qty: 1000 },
  { id: 'wineSingle', presetId: 'wine-box', l: 90, w: 90, h: 330, qty: 1000 },
];

function parseNumberField(raw: string): number {
  const trimmed = raw.trim().replace(',', '.');
  if (!trimmed) return Number.NaN;
  return Number(trimmed);
}

export default function BoxCalculator() {
  const t = useTranslations('BoxCalculator');
  const productNames = useTranslations('Products.names');
  const locale = useLocale();
  const numLocale = locale === 'ru' ? 'ru-RU' : 'en-US';

  const [presetId, setPresetId] = useState<BoxPresetId>('corrugated-e');
  const [lengthText, setLengthText] = useState('300');
  const [widthText, setWidthText] = useState('200');
  const [heightText, setHeightText] = useState('100');
  const [qtyText, setQtyText] = useState('1000');
  const [palletType, setPalletType] = useState<PalletType>('euro');
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);
  const initializedFromUrl = useRef(false);

  // 支持通过 ?product=<key> 初始化默认盒型与参考内尺寸，避免服务端 bailout，保持 ISR 静态渲染
  useEffect(() => {
    if (initializedFromUrl.current) return;
    initializedFromUrl.current = true;
    const params = new URLSearchParams(window.location.search);
    const productParam = params.get('product');
    if (!productParam) return;
    const matchedPreset = presetForProductSlug(productParam);
    const preset = getBoxPreset(matchedPreset);
    setPresetId(matchedPreset);
    setLengthText(String(preset.defaultInnerMm.length));
    setWidthText(String(preset.defaultInnerMm.width));
    setHeightText(String(preset.defaultInnerMm.height));
  }, []);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const inputValues = useMemo(
    () => ({
      presetId,
      innerLengthMm: parseNumberField(lengthText),
      innerWidthMm: parseNumberField(widthText),
      innerHeightMm: parseNumberField(heightText),
      quantity: parseNumberField(qtyText),
      palletType,
    }),
    [presetId, lengthText, widthText, heightText, qtyText, palletType],
  );

  const outcome = useMemo(() => calculateBoxSpecs(inputValues), [inputValues]);

  const fmt = useMemo(
    () => ({
      int: (n: number) => new Intl.NumberFormat(numLocale, { maximumFractionDigits: 0 }).format(n),
      dim: (n: number) => new Intl.NumberFormat(numLocale, { maximumFractionDigits: 1 }).format(n),
      cbmUnit: (n: number) => new Intl.NumberFormat(numLocale, { minimumFractionDigits: 4, maximumFractionDigits: 4 }).format(n),
      cbmTotal: (n: number) =>
        new Intl.NumberFormat(numLocale, {
          minimumFractionDigits: n < 0.1 ? 3 : 2,
          maximumFractionDigits: n < 0.1 ? 3 : 2,
        }).format(n),
      kg: (n: number) =>
        new Intl.NumberFormat(numLocale, {
          minimumFractionDigits: n < 10 ? 2 : 1,
          maximumFractionDigits: n < 10 ? 2 : 1,
        }).format(n),
    }),
    [numLocale],
  );

  const activePreset = getBoxPreset(presetId);
  const quoteHref = outcome.ok
    ? buildCalculatorQuoteHref({
        presetId,
        innerLengthMm: outcome.data.innerMm.length,
        innerWidthMm: outcome.data.innerMm.width,
        innerHeightMm: outcome.data.innerMm.height,
        quantity: outcome.data.quantity,
      })
    : buildCalculatorQuoteHref({
        presetId,
        innerLengthMm: activePreset.defaultInnerMm.length,
        innerWidthMm: activePreset.defaultInnerMm.width,
        innerHeightMm: activePreset.defaultInnerMm.height,
        quantity: 1000,
      });

  const applyQuickExample = (example: (typeof QUICK_EXAMPLES)[number]) => {
    setPresetId(example.presetId);
    setLengthText(String(example.l));
    setWidthText(String(example.w));
    setHeightText(String(example.h));
    setQtyText(String(example.qty));
  };

  const handleCopySummary = async () => {
    if (!outcome.ok) return;
    const d = outcome.data;
    const presetShort = t(`presets.${d.preset.id}.short`);
    const lines = [
      `PackJoyU — ${t('title')}`,
      `${presetShort}`,
      `${t('dimsLegend')}: ${fmt.dim(d.innerMm.length)} × ${fmt.dim(d.innerMm.width)} × ${fmt.dim(d.innerMm.height)} mm`,
      `${t('outerSizeLabel')}: ${fmt.dim(d.outerMm.length)} × ${fmt.dim(d.outerMm.width)} × ${fmt.dim(d.outerMm.height)} mm`,
      `${t('quantityLabel')}: ${fmt.int(d.quantity)}`,
      `${t('unitCbmLabel')}: ${fmt.cbmUnit(d.unitCbm)} m³ | ${t('totalCbmLabel')}: ${fmt.cbmTotal(d.totalCbm)} m³`,
      `${t('volExpressLabel')}: ${fmt.kg(d.volumetricWeight5000Kg)} ${t('kgUnit')} (${fmt.kg(d.totalVolumetricWeight5000Kg)} ${t('kgUnit')})`,
      `${t('volAirLabel')}: ${fmt.kg(d.volumetricWeight6000Kg)} ${t('kgUnit')} (${fmt.kg(d.totalVolumetricWeight6000Kg)} ${t('kgUnit')})`,
      d.pallet.oversized
        ? `${t('palletTitle')}: —`
        : `${t('palletTitle')}: ${t('perLayerLabel')} ${fmt.int(d.pallet.perLayer)} | ${t('perPalletLabel')} ${fmt.int(d.pallet.boxesPerPallet)} | ${t('palletsNeededLabel')} ${d.pallet.estimatedPallets !== null ? fmt.int(d.pallet.estimatedPallets) : '—'}`,
    ];
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // 剪贴板在非安全上下文或受限浏览器中可能不可用，静默降级
    }
  };

  const dimErrText = (kind: 'invalid' | 'range' | undefined) =>
    kind === 'range' ? t('errors.dimRange') : kind === 'invalid' ? t('errors.dimInvalid') : null;
  const qtyErrText = (kind: 'invalid' | 'range' | undefined) =>
    kind === 'range' ? t('errors.qtyRange') : kind === 'invalid' ? t('errors.qtyInvalid') : null;

  const errs = outcome.ok ? {} : outcome.errors;
  const categoryName = productNames.has(activePreset.categoryKey)
    ? productNames(activePreset.categoryKey)
    : activePreset.categoryKey;

  return (
    <section className="calc-grid" aria-label={t('title')} data-testid="box-calculator">
      {/* 左侧：输入参数面板 */}
      <div className="calc-panel">
        <h2 className="calc-panel-title">{t('inputsTitle')}</h2>

        <fieldset className="calc-section">
          <legend className="calc-legend">{t('presetLabel')}</legend>
          <div className="calc-presets">
            {BOX_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="calc-preset-btn"
                aria-pressed={presetId === preset.id}
                data-testid={`preset-${preset.id}`}
                onClick={() => setPresetId(preset.id)}
              >
                <span className="calc-preset-name">{t(`presets.${preset.id}.name`)}</span>
                <span className="calc-preset-spec">{t(`presets.${preset.id}.spec`)}</span>
              </button>
            ))}
          </div>
        </fieldset>

        <div className="calc-section">
          <p className="calc-legend">{t('quickSizesLabel')}</p>
          <div className="calc-quick-list">
            {QUICK_EXAMPLES.map((ex) => (
              <button
                key={ex.id}
                type="button"
                className="calc-quick-btn"
                onClick={() => applyQuickExample(ex)}
              >
                {t(`quickSizes.${ex.id}`)}
              </button>
            ))}
          </div>
        </div>

        <fieldset className="calc-section">
          <legend className="calc-legend">{t('dimsLegend')}</legend>
          <div className="calc-dims-row">
            <div className="calc-field">
              <label htmlFor="calc-length">{t('lengthLabel')}</label>
              <input
                id="calc-length"
                type="number"
                inputMode="decimal"
                min={BOX_DIM_MIN_MM}
                max={BOX_DIM_MAX_MM}
                step={0.1}
                value={lengthText}
                aria-invalid={errs.innerLengthMm ? true : undefined}
                aria-describedby={errs.innerLengthMm ? 'calc-length-err' : 'calc-dims-hint'}
                onChange={(e) => setLengthText(e.target.value)}
              />
              {errs.innerLengthMm && (
                <p id="calc-length-err" className="calc-err" role="alert">
                  {dimErrText(errs.innerLengthMm)}
                </p>
              )}
            </div>

            <div className="calc-field">
              <label htmlFor="calc-width">{t('widthLabel')}</label>
              <input
                id="calc-width"
                type="number"
                inputMode="decimal"
                min={BOX_DIM_MIN_MM}
                max={BOX_DIM_MAX_MM}
                step={0.1}
                value={widthText}
                aria-invalid={errs.innerWidthMm ? true : undefined}
                aria-describedby={errs.innerWidthMm ? 'calc-width-err' : 'calc-dims-hint'}
                onChange={(e) => setWidthText(e.target.value)}
              />
              {errs.innerWidthMm && (
                <p id="calc-width-err" className="calc-err" role="alert">
                  {dimErrText(errs.innerWidthMm)}
                </p>
              )}
            </div>

            <div className="calc-field">
              <label htmlFor="calc-height">{t('heightLabel')}</label>
              <input
                id="calc-height"
                type="number"
                inputMode="decimal"
                min={BOX_DIM_MIN_MM}
                max={BOX_DIM_MAX_MM}
                step={0.1}
                value={heightText}
                aria-invalid={errs.innerHeightMm ? true : undefined}
                aria-describedby={errs.innerHeightMm ? 'calc-height-err' : 'calc-dims-hint'}
                onChange={(e) => setHeightText(e.target.value)}
              />
              {errs.innerHeightMm && (
                <p id="calc-height-err" className="calc-err" role="alert">
                  {dimErrText(errs.innerHeightMm)}
                </p>
              )}
            </div>
          </div>
          <p id="calc-dims-hint" className="calc-hint">
            {t('dimsHint')}
          </p>
        </fieldset>

        <div className="calc-section">
          <div className="calc-field">
            <label htmlFor="calc-qty">{t('quantityLabel')}</label>
            <input
              id="calc-qty"
              type="number"
              inputMode="numeric"
              min={BOX_QTY_MIN}
              max={BOX_QTY_MAX}
              step={100}
              value={qtyText}
              aria-invalid={errs.quantity ? true : undefined}
              aria-describedby={errs.quantity ? 'calc-qty-err' : 'calc-qty-hint'}
              onChange={(e) => setQtyText(e.target.value)}
            />
            {errs.quantity && (
              <p id="calc-qty-err" className="calc-err" role="alert">
                {qtyErrText(errs.quantity)}
              </p>
            )}
            <p id="calc-qty-hint" className="calc-hint">
              {t('quantityHint')}
            </p>
          </div>
        </div>

        <fieldset className="calc-section">
          <legend className="calc-legend">{t('palletLegend')}</legend>
          <div className="calc-pallet-toggle">
            {PALLET_TYPES.map((pt) => (
              <button
                key={pt}
                type="button"
                className="calc-preset-btn"
                aria-pressed={palletType === pt}
                data-testid={`pallet-${pt}`}
                onClick={() => setPalletType(pt)}
              >
                <span className="calc-preset-name">{pt === 'euro' ? t('palletEuro') : t('palletUs')}</span>
              </button>
            ))}
          </div>
        </fieldset>
      </div>

      {/* 右侧：实时计算结果与转化面板 */}
      <div className="calc-panel calc-panel-results" aria-live="polite" data-testid="calculator-results">
        <h2 className="calc-panel-title">{t('resultsTitle')}</h2>

        {!outcome.ok ? (
          <div className="alert warn" role="alert" data-testid="calculator-invalid-notice">
            {t('errors.fixInputs')}
          </div>
        ) : (
          <>
            <div className="calc-hero-metric">
              <p className="calc-metric-label">{t('outerSizeLabel')}</p>
              <p className="calc-metric-value" data-testid="result-outer-dims">
                {fmt.dim(outcome.data.outerMm.length)} × {fmt.dim(outcome.data.outerMm.width)} ×{' '}
                {fmt.dim(outcome.data.outerMm.height)} mm
              </p>
              <p className="calc-metric-sub">
                {t('outerSizeNote', { allowance: fmt.dim(outcome.data.wallAllowanceMm) })}
              </p>
            </div>

            <div className="calc-kpi-grid">
              <div className="calc-kpi-card">
                <p className="calc-metric-label">{t('unitCbmLabel')}</p>
                <p className="calc-kpi-val" data-testid="result-unit-cbm">
                  {fmt.cbmUnit(outcome.data.unitCbm)} m³
                </p>
                <p className="calc-metric-sub">{t('cbmUnit')}</p>
              </div>
              <div className="calc-kpi-card is-accent">
                <p className="calc-metric-label">{t('totalCbmLabel')}</p>
                <p className="calc-kpi-val" data-testid="result-total-cbm">
                  {fmt.cbmTotal(outcome.data.totalCbm)} m³
                </p>
                <p className="calc-metric-sub">
                  {fmt.int(outcome.data.quantity)} × {t('cbmUnit')}
                </p>
              </div>
            </div>

            <div className="calc-subblock">
              <h3>{t('volWeightTitle')}</h3>
              <div className="calc-vol-grid">
                <div className="calc-vol-item">
                  <span>{t('volExpressLabel')}</span>
                  <strong data-testid="result-vol-5000">
                    {fmt.kg(outcome.data.volumetricWeight5000Kg)} {t('kgUnit')}
                  </strong>
                  <span>
                    {fmt.kg(outcome.data.totalVolumetricWeight5000Kg)} {t('kgUnit')} ({t('batchSuffix')})
                  </span>
                </div>
                <div className="calc-vol-item">
                  <span>{t('volAirLabel')}</span>
                  <strong data-testid="result-vol-6000">
                    {fmt.kg(outcome.data.volumetricWeight6000Kg)} {t('kgUnit')}
                  </strong>
                  <span>
                    {fmt.kg(outcome.data.totalVolumetricWeight6000Kg)} {t('kgUnit')} ({t('batchSuffix')})
                  </span>
                </div>
              </div>
              <p className="calc-hint">{t('volDisclaimer')}</p>
            </div>

            <div className="calc-subblock">
              <h3>{t('palletTitle')}</h3>
              {outcome.data.pallet.oversized ? (
                <div className="alert warn" data-testid="result-pallet-oversized">
                  {t('palletOversized', {
                    pallet: outcome.data.pallet.type === 'euro' ? t('palletEuro') : t('palletUs'),
                    height: fmt.int(outcome.data.pallet.maxStackHeightMm),
                  })}
                </div>
              ) : (
                <>
                  <div className="calc-pallet-grid">
                    <div className="calc-pallet-stat">
                      <span>{t('perLayerLabel')}</span>
                      <strong data-testid="result-pallet-per-layer">{fmt.int(outcome.data.pallet.perLayer)}</strong>
                    </div>
                    <div className="calc-pallet-stat">
                      <span>{t('layersLabel', { height: fmt.int(outcome.data.pallet.maxStackHeightMm) })}</span>
                      <strong data-testid="result-pallet-layers">{fmt.int(outcome.data.pallet.layers)}</strong>
                    </div>
                    <div className="calc-pallet-stat">
                      <span>{t('perPalletLabel')}</span>
                      <strong data-testid="result-pallet-total">{fmt.int(outcome.data.pallet.boxesPerPallet)}</strong>
                    </div>
                    <div className="calc-pallet-stat">
                      <span>{t('palletsNeededLabel')}</span>
                      <strong data-testid="result-pallets-needed">
                        {outcome.data.pallet.estimatedPallets !== null ? fmt.int(outcome.data.pallet.estimatedPallets) : '—'}
                      </strong>
                    </div>
                  </div>
                  <p className="calc-hint">
                    {outcome.data.pallet.orientation === 'rotated-90'
                      ? t('orientationRotated', {
                          cols: outcome.data.pallet.cols,
                          rows: outcome.data.pallet.rows,
                          pct: outcome.data.pallet.areaUtilizationPct,
                        })
                      : t('orientationStandard', {
                          cols: outcome.data.pallet.cols,
                          rows: outcome.data.pallet.rows,
                          pct: outcome.data.pallet.areaUtilizationPct,
                        })}
                  </p>
                </>
              )}
            </div>

            <div className="calc-note-box" data-testid="result-flatpack-note">
              <strong>{t('flatPackTitle')}</strong>
              {outcome.data.flatPackAvailable
                ? t('flatPackYes', { preset: t(`presets.${outcome.data.preset.id}.name`) })
                : t('flatPackNo', { preset: t(`presets.${outcome.data.preset.id}.name`) })}
            </div>

            <div className="calc-actions">
              <Link href={quoteHref} className="btn calc-cta-primary" data-testid="calculator-quote-cta">
                {t('ctaQuote')}
              </Link>
              <div className="calc-actions-secondary">
                <Link href={`/products#${outcome.data.preset.categoryKey}`} className="btn ghost sm">
                  {t('cta3d', { category: categoryName })}
                </Link>
                <button
                  type="button"
                  className="btn ghost sm"
                  data-testid="calculator-copy-btn"
                  onClick={handleCopySummary}
                >
                  {copied ? t('copied') : t('copySummary')}
                </button>
              </div>
              <p className="calc-hint" style={{ marginTop: 0 }}>
                {t('summaryNote')}
              </p>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
