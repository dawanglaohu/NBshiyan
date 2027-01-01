import {
  BOX_DIM_MAX_MM,
  BOX_DIM_MIN_MM,
  getBoxPreset,
  isBoxPresetId,
  type BoxInquiryMaterial,
  type BoxPresetId,
} from '@/lib/tools/boxCalculator';

/** 严格匹配 LxWxH（每维 2–4 位数字，可选 1 位小数），防范畸形输入、超长字符串与注入 */
export const INQUIRY_DIMS_RE = /^\d{2,4}(?:\.\d)?x\d{2,4}(?:\.\d)?x\d{2,4}(?:\.\d)?$/;
export const INQUIRY_QTY_RE = /^\d{1,7}$/;
export const INQUIRY_QTY_MIN = 1;
export const INQUIRY_QTY_MAX = 10_000_000;
export const INQUIRY_PREFILL_SUMMARY_MAX_LEN = 280;

export type InquiryQtyTier = '500' | '1k' | '5k' | '10k' | '50k';

export type ParsedCalculatorPrefill = {
  dims: { length: number; width: number; height: number } | null;
  dimsText: string | null;
  quantity: number | null;
  qtyTier: InquiryQtyTier | null;
  style: BoxPresetId | null;
  suggestedProduct: string | null;
  suggestedMaterial: BoxInquiryMaterial | null;
};

/** 将具体目标数量映射到 InquiryWizard 最接近的档位选项 */
export function mapQuantityToTier(qty: number): InquiryQtyTier {
  if (qty <= 750) return '500';
  if (qty <= 2500) return '1k';
  if (qty <= 7500) return '5k';
  if (qty <= 25000) return '10k';
  return '50k';
}

function parseSafeDims(raw: string | null): { length: number; width: number; height: number } | null {
  const trimmed = raw?.trim();
  if (!trimmed || trimmed.length > 24 || !INQUIRY_DIMS_RE.test(trimmed)) return null;
  const parts = trimmed.split('x').map((n) => Number(n));
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return null;
  const [length, width, height] = parts;
  if (
    length < BOX_DIM_MIN_MM || length > BOX_DIM_MAX_MM ||
    width < BOX_DIM_MIN_MM || width > BOX_DIM_MAX_MM ||
    height < BOX_DIM_MIN_MM || height > BOX_DIM_MAX_MM
  ) {
    return null;
  }
  return { length, width, height };
}

function parseSafeQty(raw: string | null): number | null {
  const trimmed = raw?.trim();
  if (!trimmed || !INQUIRY_QTY_RE.test(trimmed)) return null;
  const qty = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(qty) || qty < INQUIRY_QTY_MIN || qty > INQUIRY_QTY_MAX) return null;
  return qty;
}

function parseSafeStyle(raw: string | null): BoxPresetId | null {
  const trimmed = raw?.trim();
  if (!trimmed || trimmed.length > 32) return null;
  return isBoxPresetId(trimmed) ? trimmed : null;
}

/**
 * 安全解析来自箱体计算器跳入 `/contact` 的查询参数：
 * - 若带 `from=quote`，始终返回 null（绝不干扰询价清单流程）；
 * - 独立校验 `dims`、`qty`、`style`，非法或超范围参数静默忽略；
 * - 至少有一项合法参数时才返回解析结果。
 */
export function parseInquiryCalculatorPrefill(search: string): ParsedCalculatorPrefill | null {
  const params = new URLSearchParams(search);
  if (params.get('from') === 'quote') return null;

  const dims = parseSafeDims(params.get('dims'));
  const quantity = parseSafeQty(params.get('qty'));
  const style = parseSafeStyle(params.get('style'));

  if (!dims && quantity === null && !style) return null;

  const preset = style ? getBoxPreset(style) : null;
  return {
    dims,
    dimsText: dims ? `${dims.length} × ${dims.width} × ${dims.height} mm` : null,
    quantity,
    qtyTier: quantity !== null ? mapQuantityToTier(quantity) : null,
    style,
    suggestedProduct: preset?.categoryKey ?? null,
    suggestedMaterial: preset?.inquiryMaterial ?? null,
  };
}

function sanitizeInlineText(raw: string): string {
  return raw.replace(/[\u0000-\u001f\u007f<>]/g, '').replace(/\s+/g, ' ').trim();
}

export type PrefillSummaryLabels = {
  prefix: string;
  size: string;
  qty: string;
  unitMm: string;
};

/**
 * 构建一行安全、可读的纯文本规格摘要，用于预填询盘备注框（用户可自由修改）。
 */
export function formatCalculatorPrefillSummary(
  prefill: ParsedCalculatorPrefill,
  opts: {
    locale: 'en' | 'ru';
    styleLabel?: string;
    labels: PrefillSummaryLabels;
  },
): string {
  const segments: string[] = [];
  if (opts.styleLabel) {
    const cleanStyle = sanitizeInlineText(opts.styleLabel);
    if (cleanStyle) segments.push(cleanStyle);
  }
  if (prefill.dims) {
    const unit = sanitizeInlineText(opts.labels.unitMm) || 'mm';
    segments.push(
      `${sanitizeInlineText(opts.labels.size)}: ${prefill.dims.length} × ${prefill.dims.width} × ${prefill.dims.height} ${unit}`,
    );
  }
  if (prefill.quantity !== null) {
    const formattedQty = new Intl.NumberFormat(opts.locale === 'ru' ? 'ru-RU' : 'en-US').format(prefill.quantity);
    segments.push(`${sanitizeInlineText(opts.labels.qty)}: ${formattedQty}`);
  }
  if (segments.length === 0) return '';
  const prefix = sanitizeInlineText(opts.labels.prefix);
  const line = prefix ? `${prefix}: ${segments.join(' | ')}` : segments.join(' | ');
  return line.slice(0, INQUIRY_PREFILL_SUMMARY_MAX_LEN);
}
