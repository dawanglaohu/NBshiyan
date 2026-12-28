import { products, type Product } from '@/data/products';
import { catalogAssetUrl } from '@/lib/catalog/catalog';
import { categoryMeta } from '@/lib/seo/categoryMeta';
import { categoryHref, findCategoryBySlug } from '@/lib/seo/categoryPages';
import { DesignConfig, type PublicDesign } from '@/lib/server/designs';
import type { PublishedModel } from '@/lib/server/published-models';

export type SharedDesignLocale = 'en' | 'ru';

export type SafeDesignConfig = {
  modelId?: string;
  colors?: Record<string, string>;
  size?: { length: number; width: number; height: number; unit: 'mm' | 'cm' | 'in' };
  material?: string;
  finishes?: string[];
  quantity?: number;
  logo?: {
    placement: string;
    scale: number;
    offset: [number, number];
    rotation: number;
  };
};

export type ResolvedDesignProduct = {
  /** 规范化的产品/品类内部 key（若能映射到 products.ts 或 categoryMeta） */
  productKey: string | null;
  /** 3D GLB 模型地址（已通过站内安全白名单校验） */
  modelUrl?: string;
  /** 海报回退图地址（永不为空） */
  posterUrl: string;
  /** 是否支持开盖/刀模切换 */
  animated: boolean;
  animationClips?: { open?: string; unfold?: string };
  /** 是否应用深色高定舞台主题（gift-boxes / wine-boxes） */
  premium: boolean;
  /** 海报静态描述 alt（当使用本地默认海报时可用） */
  posterAlt?: { en: string; ru: string };
};

const PLACEHOLDER_POSTER = '/images/placeholder.svg';
const PREMIUM_KEYS = new Set(['gift-boxes', 'wine-boxes']);
const KNOWN_PRODUCT_SLUGS = new Set(products.map((p) => p.slug));
const KNOWN_CATEGORY_KEYS = new Set(categoryMeta.map((c) => c.key));

/** 用 DesignConfig 白名单严格提取可展示字段，丢弃任何非法/未知字段。 */
export function parseSafeDesignConfig(raw: unknown): SafeDesignConfig {
  const parsed = DesignConfig.safeParse(raw);
  if (!parsed.success) return {};
  const { modelId, colors, size, material, finishes, quantity, logo } = parsed.data;
  return {
    ...(modelId ? { modelId } : {}),
    ...(colors && Object.keys(colors).length > 0 ? { colors } : {}),
    ...(size ? { size } : {}),
    ...(material ? { material } : {}),
    ...(finishes && finishes.length > 0 ? { finishes } : {}),
    ...(typeof quantity === 'number' ? { quantity } : {}),
    ...(logo ? { logo } : {}),
  };
}

/** 将 design.category 或 design.productSlug 规范化到内部 key（支持中英文品类 slug 反查）。 */
export function resolveProductKey(design: Pick<PublicDesign, 'productSlug' | 'category'>): string | null {
  const candidates = [design.category, design.productSlug].filter(
    (v): v is string => typeof v === 'string' && v.length > 0,
  );
  for (const cand of candidates) {
    if (KNOWN_PRODUCT_SLUGS.has(cand) || KNOWN_CATEGORY_KEYS.has(cand)) return cand;
    const byEn = findCategoryBySlug('en', cand);
    if (byEn) return byEn.key;
    const byRu = findCategoryBySlug('ru', cand);
    if (byRu) return byRu.key;
  }
  return null;
}

/**
 * 为已保存的定制方案匹配 3D 模型和海报回退图：
 * 1. 若 config.modelId 命中已发布的 Model3D 且资源 URL 安全，优先采用；
 * 2. 否则匹配同 category/productSlug 的已发布 Model3D；
 * 3. 静态回退到 src/data/products.ts 对应产品（保留开盖动画片段与本地海报 alt）；
 * 4. 完全未知产品时安全回退到占位图，不报错、不阻塞展示。
 */
export function resolveDesignProduct(
  design: Pick<PublicDesign, 'productSlug' | 'category' | 'config'>,
  publishedModels: readonly PublishedModel[] = [],
): ResolvedDesignProduct {
  const key = resolveProductKey(design);
  const cfg = parseSafeDesignConfig(design.config);
  const local: Product | undefined = key ? products.find((p) => p.slug === key) : undefined;

  const matchedPublished =
    (cfg.modelId ? publishedModels.find((m) => m.id === cfg.modelId) : undefined) ??
    (key ? publishedModels.find((m) => m.category === key || m.productSlug === key) : undefined) ??
    publishedModels.find((m) => m.productSlug === design.productSlug);

  const publishedGlb = matchedPublished ? catalogAssetUrl(matchedPublished.glbUrl) : undefined;
  const publishedPoster = matchedPublished?.posterUrl
    ? catalogAssetUrl(matchedPublished.posterUrl)
    : undefined;

  const modelUrl = publishedGlb ?? local?.model;
  const posterUrl = publishedPoster ?? local?.poster ?? PLACEHOLDER_POSTER;
  const usesLocalPoster = Boolean(local?.posterAlt && posterUrl === local.poster);

  return {
    productKey: key,
    modelUrl,
    posterUrl,
    animated: Boolean(local?.animated),
    animationClips: local?.animationClips,
    premium: Boolean(key && PREMIUM_KEYS.has(key)),
    posterAlt: usesLocalPoster ? local?.posterAlt : undefined,
  };
}

/**
 * 构造带产品上下文的一键询盘链接：
 * InquiryWizard 校验 product 必须在 products.ts 列表中，命中时传 ?product=<key>&design=<id>，否则传 ?design=<id>。
 */
export function buildDesignInquiryHref(
  design: Pick<PublicDesign, 'id' | 'productSlug' | 'category'>,
  resolvedKey: string | null = resolveProductKey(design),
): string {
  const params = new URLSearchParams();
  if (resolvedKey && KNOWN_PRODUCT_SLUGS.has(resolvedKey)) {
    params.set('product', resolvedKey);
  }
  params.set('design', design.id);
  return `/contact?${params.toString()}`;
}

/** 构造安全的品类返回路径（未上线语言自动指向 /products#<key>，避免站内 404）。 */
export function buildDesignCategoryHref(
  locale: SharedDesignLocale,
  resolvedKey: string | null,
): string {
  if (!resolvedKey || !KNOWN_CATEGORY_KEYS.has(resolvedKey)) return '/products';
  return categoryHref(locale, resolvedKey);
}

/** 按 Accept-Language 推断默认展示语言（无前缀 /s/[id] 兜底场景用）。 */
export function localeFromAcceptLanguage(header: string | null | undefined): SharedDesignLocale {
  return /^ru\b/i.test((header ?? '').trim()) ? 'ru' : 'en';
}
