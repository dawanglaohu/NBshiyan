/** 与服务端 src/lib/server/designs.ts 中的 DESIGN_ID_RE 保持严格一致（客户端安全副本，避免引入 Prisma）。 */
export const INQUIRY_DESIGN_ID_RE = /^[A-Za-z0-9]{10,16}$/;
export const INQUIRY_PRODUCT_SLUG_RE = /^[a-z0-9-]{1,80}$/;

export type InquiryEntryParams = {
  fromQuote: boolean;
  hasProductParam: boolean;
  entryProduct: string | null;
  designId: string | null;
  fallbackProductSlug: string | null;
};

/** 校验来自 URL query 的 design id；非法格式返回 null，避免提交 400。 */
export function parseSafeInquiryDesignId(raw: string | null | undefined): string | null {
  const trimmed = raw?.trim();
  if (!trimmed || !INQUIRY_DESIGN_ID_RE.test(trimmed)) return null;
  return trimmed;
}

/**
 * 解析 /contact?product=<slug>&design=<id> 入口参数：
 * - from=quote 走原询价清单流程，不触发单品/单设计预填；
 * - 合法 design id 仅当匹配 INQUIRY_DESIGN_ID_RE 时保留；
 * - 若 product 命中可展示目录则作为 entryProduct 预选；若未命中但合法且带 designId（例如退役品类或动态模型），保留为 fallbackProductSlug。
 */
export function parseInquiryEntryParams(
  search: string,
  isKnownProduct: (slug: string) => boolean,
): InquiryEntryParams {
  const params = new URLSearchParams(search);
  if (params.get('from') === 'quote') {
    return {
      fromQuote: true,
      hasProductParam: false,
      entryProduct: null,
      designId: null,
      fallbackProductSlug: null,
    };
  }
  const hasProductParam = params.has('product');
  const rawProduct = params.get('product')?.trim() ?? '';
  const entryProduct = rawProduct && isKnownProduct(rawProduct) ? rawProduct : null;
  const designId = parseSafeInquiryDesignId(params.get('design'));
  const fallbackProductSlug =
    !entryProduct && designId && rawProduct && INQUIRY_PRODUCT_SLUG_RE.test(rawProduct)
      ? rawProduct
      : null;

  return {
    fromQuote: false,
    hasProductParam,
    entryProduct,
    designId,
    fallbackProductSlug,
  };
}

export type InquiryWizardItemPayload = {
  productSlug: string;
  quantity?: number;
  config?: Record<string, string>;
  designId?: string;
};

/**
 * 组装提交给 POST /api/inquiries 的 items 数组：
 * - 若通过带 product 的设计链接进入（entryProduct 非空），仅当该产品仍在 selected 中时才把 designId 挂到对应 item；
 * - 若未指定可展示的 entryProduct 但带了合法 designId，用户选中产品时挂到首项，未选中但有合法 fallbackProductSlug 时兜底发送该单品项；
 * - 绝不把同一个 designId 误挂到无关产品，也绝不发送非法格式的 designId。
 */
export function buildInquiryItems(input: {
  selected: readonly string[];
  entryProduct: string | null;
  designId: string | null;
  fallbackProductSlug?: string | null;
  quantity?: number;
  config?: Record<string, string>;
}): InquiryWizardItemPayload[] {
  const safeDesignId = parseSafeInquiryDesignId(input.designId);
  const hasConfig = Boolean(input.config && Object.keys(input.config).length > 0);
  const common = {
    ...(input.quantity ? { quantity: input.quantity } : {}),
    ...(hasConfig ? { config: input.config } : {}),
  };

  if (input.selected.length > 0) {
    let designTargetSlug: string | null = null;
    if (safeDesignId) {
      if (input.entryProduct) {
        designTargetSlug = input.selected.includes(input.entryProduct) ? input.entryProduct : null;
      } else {
        designTargetSlug = input.selected[0];
      }
    }
    return input.selected.map((productSlug) => ({
      productSlug,
      ...common,
      ...(safeDesignId && productSlug === designTargetSlug ? { designId: safeDesignId } : {}),
    }));
  }

  if (safeDesignId && input.fallbackProductSlug && INQUIRY_PRODUCT_SLUG_RE.test(input.fallbackProductSlug)) {
    return [{ productSlug: input.fallbackProductSlug, ...common, designId: safeDesignId }];
  }

  return [];
}
