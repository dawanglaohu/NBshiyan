export const BOX_DIM_MIN_MM = 20;
export const BOX_DIM_MAX_MM = 2000;
export const BOX_QTY_MIN = 100;
export const BOX_QTY_MAX = 500_000;
export const DEFAULT_PALLET_MAX_HEIGHT_MM = 1500;
export const PALLET_MAX_HEIGHT_MIN_MM = 200;
export const PALLET_MAX_HEIGHT_MAX_MM = 2600;
export const VOLUMETRIC_DIVISOR_EXPRESS = 5000;
export const VOLUMETRIC_DIVISOR_AIR = 6000;

export const BOX_PRESET_IDS = [
  'corrugated-e',
  'corrugated-b',
  'corrugated-c',
  'corrugated-bc',
  'folding-carton',
  'rigid-gift',
  'wine-box',
] as const;

export type BoxPresetId = (typeof BOX_PRESET_IDS)[number];

export type BoxInquiryMaterial = 'corrugated' | 'paperboard';

export type BoxPreset = {
  readonly id: BoxPresetId;
  /** 单侧壁厚/结构余量估算值（mm）；外尺寸按内尺寸 + 2 × wallAllowanceMm 估算 */
  readonly wallAllowanceMm: number;
  /** 对应 PackJoyU 活跃品类 slug（与 src/data/categories.ts 对齐） */
  readonly categoryKey: 'corrugated-boxes' | 'color-boxes' | 'gift-boxes' | 'wine-boxes';
  /** 对应 InquiryWizard 默认材质选项 */
  readonly inquiryMaterial: BoxInquiryMaterial;
  /** 是否常规支持展开平铺（flat-pack）打捆发货 */
  readonly flatPack: boolean;
  /** 选择该盒型时的参考内尺寸（mm） */
  readonly defaultInnerMm: { readonly length: number; readonly width: number; readonly height: number };
};

export const BOX_PRESETS: readonly BoxPreset[] = [
  {
    id: 'corrugated-e',
    wallAllowanceMm: 3,
    categoryKey: 'corrugated-boxes',
    inquiryMaterial: 'corrugated',
    flatPack: true,
    defaultInnerMm: { length: 300, width: 200, height: 100 },
  },
  {
    id: 'corrugated-b',
    wallAllowanceMm: 4,
    categoryKey: 'corrugated-boxes',
    inquiryMaterial: 'corrugated',
    flatPack: true,
    defaultInnerMm: { length: 350, width: 250, height: 150 },
  },
  {
    id: 'corrugated-c',
    wallAllowanceMm: 5,
    categoryKey: 'corrugated-boxes',
    inquiryMaterial: 'corrugated',
    flatPack: true,
    defaultInnerMm: { length: 400, width: 300, height: 250 },
  },
  {
    id: 'corrugated-bc',
    wallAllowanceMm: 8,
    categoryKey: 'corrugated-boxes',
    inquiryMaterial: 'corrugated',
    flatPack: true,
    defaultInnerMm: { length: 500, width: 400, height: 350 },
  },
  {
    id: 'folding-carton',
    wallAllowanceMm: 1.5,
    categoryKey: 'color-boxes',
    inquiryMaterial: 'paperboard',
    flatPack: true,
    defaultInnerMm: { length: 120, width: 80, height: 160 },
  },
  {
    id: 'rigid-gift',
    wallAllowanceMm: 5,
    categoryKey: 'gift-boxes',
    inquiryMaterial: 'paperboard',
    flatPack: false,
    defaultInnerMm: { length: 240, width: 180, height: 80 },
  },
  {
    id: 'wine-box',
    wallAllowanceMm: 6,
    categoryKey: 'wine-boxes',
    inquiryMaterial: 'paperboard',
    flatPack: false,
    defaultInnerMm: { length: 90, width: 90, height: 330 },
  },
] as const;

const PRESET_MAP: ReadonlyMap<BoxPresetId, BoxPreset> = new Map(BOX_PRESETS.map((p) => [p.id, p]));

export function isBoxPresetId(value: unknown): value is BoxPresetId {
  return typeof value === 'string' && PRESET_MAP.has(value as BoxPresetId);
}

export function getBoxPreset(id: BoxPresetId): BoxPreset {
  return PRESET_MAP.get(id) ?? BOX_PRESETS[0];
}

const PRODUCT_TO_DEFAULT_PRESET: Readonly<Record<string, BoxPresetId>> = {
  'corrugated-boxes': 'corrugated-e',
  'custom-corrugated-boxes': 'corrugated-e',
  'color-boxes': 'folding-carton',
  'custom-printed-boxes': 'folding-carton',
  'gift-boxes': 'rigid-gift',
  'custom-gift-boxes': 'rigid-gift',
  'wine-boxes': 'wine-box',
  'custom-wine-boxes': 'wine-box',
};

/** 按 URL ?product=<key> 初始化默认盒型预设；未知值回退 corrugated-e。 */
export function presetForProductSlug(slug: string | null | undefined): BoxPresetId {
  if (!slug) return 'corrugated-e';
  const normalized = slug.trim().toLowerCase();
  if (isBoxPresetId(normalized)) return normalized;
  return PRODUCT_TO_DEFAULT_PRESET[normalized] ?? 'corrugated-e';
}

export const PALLET_TYPES = ['euro', 'us'] as const;
export type PalletType = (typeof PALLET_TYPES)[number];

export type PalletSpec = {
  readonly id: PalletType;
  readonly lengthMm: number;
  readonly widthMm: number;
  readonly defaultMaxHeightMm: number;
};

export const PALLET_SPECS: Readonly<Record<PalletType, PalletSpec>> = {
  euro: { id: 'euro', lengthMm: 1200, widthMm: 800, defaultMaxHeightMm: DEFAULT_PALLET_MAX_HEIGHT_MM },
  us: { id: 'us', lengthMm: 1200, widthMm: 1000, defaultMaxHeightMm: DEFAULT_PALLET_MAX_HEIGHT_MM },
};

export function isPalletType(value: unknown): value is PalletType {
  return value === 'euro' || value === 'us';
}

export type BoxCalculatorInput = {
  presetId: BoxPresetId;
  innerLengthMm: number;
  innerWidthMm: number;
  innerHeightMm: number;
  quantity: number;
  palletType: PalletType;
  maxStackHeightMm?: number;
};

export type BoxCalculatorField =
  | 'presetId'
  | 'innerLengthMm'
  | 'innerWidthMm'
  | 'innerHeightMm'
  | 'quantity'
  | 'palletType'
  | 'maxStackHeightMm';

export type BoxCalculatorErrors = Partial<Record<BoxCalculatorField, 'invalid' | 'range'>>;

export type PalletLayoutResult = {
  type: PalletType;
  lengthMm: number;
  widthMm: number;
  maxStackHeightMm: number;
  perLayer: number;
  orientation: 'standard-0' | 'rotated-90';
  cols: number;
  rows: number;
  perLayerStandard: number;
  perLayerRotated: number;
  layers: number;
  boxesPerPallet: number;
  estimatedPallets: number | null;
  areaUtilizationPct: number;
  oversized: boolean;
};

export type BoxCalculationResult = {
  preset: BoxPreset;
  innerMm: { length: number; width: number; height: number };
  outerMm: { length: number; width: number; height: number };
  wallAllowanceMm: number;
  quantity: number;
  unitCbm: number;
  totalCbm: number;
  volumetricWeight5000Kg: number;
  volumetricWeight6000Kg: number;
  totalVolumetricWeight5000Kg: number;
  totalVolumetricWeight6000Kg: number;
  pallet: PalletLayoutResult;
  flatPackAvailable: boolean;
};

export type BoxCalculationOutcome =
  | { ok: true; data: BoxCalculationResult }
  | { ok: false; errors: BoxCalculatorErrors };

function roundTo(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round((value + Number.EPSILON) * factor) / factor;
}

export function validateBoxCalculatorInput(input: Partial<BoxCalculatorInput>): BoxCalculatorErrors {
  const errors: BoxCalculatorErrors = {};

  if (!isBoxPresetId(input.presetId)) {
    errors.presetId = 'invalid';
  }
  if (!isPalletType(input.palletType)) {
    errors.palletType = 'invalid';
  }

  const checkDim = (field: 'innerLengthMm' | 'innerWidthMm' | 'innerHeightMm', value: unknown) => {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      errors[field] = 'invalid';
      return;
    }
    if (value < BOX_DIM_MIN_MM || value > BOX_DIM_MAX_MM) {
      errors[field] = 'range';
    }
  };

  checkDim('innerLengthMm', input.innerLengthMm);
  checkDim('innerWidthMm', input.innerWidthMm);
  checkDim('innerHeightMm', input.innerHeightMm);

  if (typeof input.quantity !== 'number' || !Number.isFinite(input.quantity) || !Number.isInteger(input.quantity)) {
    errors.quantity = 'invalid';
  } else if (input.quantity < BOX_QTY_MIN || input.quantity > BOX_QTY_MAX) {
    errors.quantity = 'range';
  }

  if (input.maxStackHeightMm !== undefined) {
    if (typeof input.maxStackHeightMm !== 'number' || !Number.isFinite(input.maxStackHeightMm)) {
      errors.maxStackHeightMm = 'invalid';
    } else if (
      input.maxStackHeightMm < PALLET_MAX_HEIGHT_MIN_MM ||
      input.maxStackHeightMm > PALLET_MAX_HEIGHT_MAX_MM
    ) {
      errors.maxStackHeightMm = 'range';
    }
  }

  return errors;
}

/**
 * 计算包装盒估算外尺寸、单箱/整批 CBM、国际快递/空运体积重与托盘装箱排布（0°/90° 自动取优）。
 * 估算公式仅供规划参考，实际尺寸与净重以实物打样及刀模为准。
 */
export function calculateBoxSpecs(input: BoxCalculatorInput): BoxCalculationOutcome {
  const errors = validateBoxCalculatorInput(input);
  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }

  const preset = getBoxPreset(input.presetId);
  const palletSpec = PALLET_SPECS[input.palletType];
  const maxStackHeightMm = input.maxStackHeightMm ?? palletSpec.defaultMaxHeightMm;
  const allowance = preset.wallAllowanceMm;

  const innerL = roundTo(input.innerLengthMm, 1);
  const innerW = roundTo(input.innerWidthMm, 1);
  const innerH = roundTo(input.innerHeightMm, 1);

  const outerL = roundTo(innerL + allowance * 2, 1);
  const outerW = roundTo(innerW + allowance * 2, 1);
  const outerH = roundTo(innerH + allowance * 2, 1);

  const outerVolumeMm3 = outerL * outerW * outerH;
  const unitCbm = outerVolumeMm3 / 1_000_000_000;
  const totalCbm = unitCbm * input.quantity;

  // 体积重：外尺寸换算为 cm 后 (Lcm × Wcm × Hcm) / divisor = outerVolumeMm3 / (divisor * 1000)
  const volumetricWeight5000Kg = outerVolumeMm3 / (VOLUMETRIC_DIVISOR_EXPRESS * 1000);
  const volumetricWeight6000Kg = outerVolumeMm3 / (VOLUMETRIC_DIVISOR_AIR * 1000);
  const totalVolumetricWeight5000Kg = volumetricWeight5000Kg * input.quantity;
  const totalVolumetricWeight6000Kg = volumetricWeight6000Kg * input.quantity;

  // 对比 0° 与 90° 两种托盘底面排布，取每层箱数更多者
  const cols0 = Math.floor(palletSpec.lengthMm / outerL);
  const rows0 = Math.floor(palletSpec.widthMm / outerW);
  const perLayerStandard = cols0 * rows0;

  const cols90 = Math.floor(palletSpec.lengthMm / outerW);
  const rows90 = Math.floor(palletSpec.widthMm / outerL);
  const perLayerRotated = cols90 * rows90;

  const useRotated = perLayerRotated > perLayerStandard;
  const perLayer = useRotated ? perLayerRotated : perLayerStandard;
  const cols = useRotated ? cols90 : cols0;
  const rows = useRotated ? rows90 : rows0;
  const orientation: PalletLayoutResult['orientation'] = useRotated ? 'rotated-90' : 'standard-0';

  const layers = perLayer > 0 ? Math.floor(maxStackHeightMm / outerH) : 0;
  const boxesPerPallet = perLayer * layers;
  const oversized = boxesPerPallet <= 0;
  const estimatedPallets = oversized ? null : Math.ceil(input.quantity / boxesPerPallet);
  const areaUtilizationPct =
    perLayer > 0
      ? Math.min(100, roundTo(((perLayer * outerL * outerW) / (palletSpec.lengthMm * palletSpec.widthMm)) * 100, 1))
      : 0;

  return {
    ok: true,
    data: {
      preset,
      innerMm: { length: innerL, width: innerW, height: innerH },
      outerMm: { length: outerL, width: outerW, height: outerH },
      wallAllowanceMm: allowance,
      quantity: input.quantity,
      unitCbm,
      totalCbm,
      volumetricWeight5000Kg,
      volumetricWeight6000Kg,
      totalVolumetricWeight5000Kg,
      totalVolumetricWeight6000Kg,
      pallet: {
        type: palletSpec.id,
        lengthMm: palletSpec.lengthMm,
        widthMm: palletSpec.widthMm,
        maxStackHeightMm,
        perLayer,
        orientation,
        cols,
        rows,
        perLayerStandard,
        perLayerRotated,
        layers,
        boxesPerPallet,
        estimatedPallets,
        areaUtilizationPct,
        oversized,
      },
      flatPackAvailable: preset.flatPack,
    },
  };
}

function clampInt(value: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(value)) return fallback;
  return Math.min(max, Math.max(min, Math.round(value)));
}

function clampDim(value: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(value)) return roundTo(fallback, 1);
  return Math.min(max, Math.max(min, roundTo(value, 1)));
}

/**
 * 生成安全的询盘页预填相对链接（不含 locale 前缀，交由 next-intl Link 自动补全 /{locale}）：
 * `/contact?product=<categoryKey>&dims=LxWxH&qty=<qty>&style=<preset>`
 * 尺寸维全程按 0.1 mm（最多一位小数）保留精度，不四舍五入取整。
 */
export function buildCalculatorQuoteHref(
  input: Pick<BoxCalculatorInput, 'presetId' | 'innerLengthMm' | 'innerWidthMm' | 'innerHeightMm' | 'quantity'>,
): string {
  const preset = isBoxPresetId(input.presetId) ? getBoxPreset(input.presetId) : BOX_PRESETS[0];
  const l = clampDim(input.innerLengthMm, BOX_DIM_MIN_MM, BOX_DIM_MAX_MM, preset.defaultInnerMm.length);
  const w = clampDim(input.innerWidthMm, BOX_DIM_MIN_MM, BOX_DIM_MAX_MM, preset.defaultInnerMm.width);
  const h = clampDim(input.innerHeightMm, BOX_DIM_MIN_MM, BOX_DIM_MAX_MM, preset.defaultInnerMm.height);
  const qty = clampInt(input.quantity, BOX_QTY_MIN, BOX_QTY_MAX, 1000);

  const params = new URLSearchParams({
    product: preset.categoryKey,
    dims: `${l}x${w}x${h}`,
    qty: String(qty),
    style: preset.id,
  });
  return `/contact?${params.toString()}`;
}
