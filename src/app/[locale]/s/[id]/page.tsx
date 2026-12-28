import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import { Link } from '@/i18n/navigation';
import {
  CopyShareLinkButton,
  SharedDesignPreview,
} from '@/components/shared-design/SharedDesignPreview';
import { canonicalFor, lookupDesignForPage } from '@/lib/server/designs';
import { listPublishedModels, type PublishedModel } from '@/lib/server/published-models';
import {
  buildDesignCategoryHref,
  buildDesignInquiryHref,
  parseSafeDesignConfig,
  resolveDesignProduct,
  type SharedDesignLocale,
} from '@/lib/shared-design/resolve';
import { UnavailableNotice, unavailableTitle } from '../unavailable/notice';

export const dynamic = 'force-dynamic';

type Props = { params: Promise<{ locale: string; id: string }> };

const ROBOTS = { index: false, follow: false } as const;

const COPY = {
  en: {
    badge: 'Shared 3D Packaging Design',
    designIdLabel: 'Design ID',
    validUntil: 'Valid until',
    permanent: 'Linked to inquiry',
    specsTitle: 'Saved Configuration',
    noSpecs: 'Standard 3D preview configuration — share your dimensions, artwork, and quantity in the quote form.',
    dimensions: 'Dimensions',
    material: 'Material',
    finishes: 'Finishes',
    colors: 'Colors',
    quantity: 'Target quantity',
    logoPlacement: 'Logo placement',
    logoTitle: 'Attached logo preview',
    logoAlt: 'Uploaded customer logo for this shared design',
    ctaPrimary: 'Request a Quote for This Design',
    ctaCategory: 'View Category Details',
    ctaCatalog: 'Explore All 3D Products',
    expiredTitle: 'This design link has expired',
    expiredDesc: 'Saved share links remain active for a limited window. You can start a fresh inquiry or browse this packaging category.',
    expiredCategory: 'Browse this category',
    expiredQuote: 'Request a Quote',
    fallbackTitle: 'Custom Packaging Design',
    altFallback: (name: string) => `${name}: 3D packaging preview by PackJoyU`,
  },
  ru: {
    badge: 'Сохранённый 3D-дизайн упаковки',
    designIdLabel: 'Код дизайна',
    validUntil: 'Действует до',
    permanent: 'Привязан к запросу',
    specsTitle: 'Параметры дизайна',
    noSpecs: 'Базовая 3D-конфигурация — укажите размеры, макет и нужный тираж в форме расчёта.',
    dimensions: 'Размеры',
    material: 'Материал',
    finishes: 'Отделка',
    colors: 'Цвета',
    quantity: 'Ориентировочный тираж',
    logoPlacement: 'Расположение логотипа',
    logoTitle: 'Загруженный логотип',
    logoAlt: 'Логотип клиента для сохранённого дизайна',
    ctaPrimary: 'Запросить расчёт',
    ctaCategory: 'Подробнее о категории',
    ctaCatalog: 'Все 3D-модели упаковки',
    expiredTitle: 'Срок действия ссылки истёк',
    expiredDesc: 'Срок хранения этой ссылки истёк. Вы можете перейти в категорию упаковки или сразу отправить запрос на расчёт.',
    expiredCategory: 'Перейти к категории',
    expiredQuote: 'Запросить расчёт',
    fallbackTitle: 'Дизайн упаковки на заказ',
    altFallback: (name: string) => `${name}: 3D-превью упаковки от PackJoyU`,
  },
} as const;

const toLocale = (raw: string): SharedDesignLocale => (raw === 'ru' ? 'ru' : 'en');

function formatDate(d: Date, locale: SharedDesignLocale): string {
  return new Intl.DateTimeFormat(locale === 'ru' ? 'ru-RU' : 'en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(d);
}

function formatToken(token: string): string {
  return token
    .split('-')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id, locale } = await params;
  const l = toLocale(locale);
  const t = await getTranslations({ locale: l, namespace: 'DesignShared' });
  const r = await lookupDesignForPage(id);
  if (r.state === 'unavailable') return { title: unavailableTitle(l), robots: ROBOTS };
  if (r.state === 'missing') return { title: 'PackJoyU', robots: ROBOTS };
  const d = r.state === 'ok' ? r.design : r;
  return {
    title: { absolute: t('metaTitle') },
    robots: ROBOTS,
    alternates: { canonical: canonicalFor(d) },
  };
}

/**
 * 3D 定制分享短链真实着陆页：/{locale}/s/{id}。
 * - 不存在：404；过期：middleware 探测 HEAD /api/designs/:id 返回 HTTP 410，这里提供无探测兜底视图；
 * - 有效：加载对应产品 3D 模型（含海报回退）与白名单配置，提供带产品上下文的 /contact?product=... 询盘 CTA；
 * - 始终保持 robots: { index: false, follow: false } 保护客户私密设计不被收录。
 */
export default async function SharedDesignPage({ params }: Props) {
  const { id, locale } = await params;
  const l = toLocale(locale);
  setRequestLocale(l);
  const c = COPY[l];

  const r = await lookupDesignForPage(id);
  if (r.state === 'unavailable') return <UnavailableNotice locale={l} />;
  if (r.state === 'missing') notFound();

  if (r.state === 'expired') {
    const categoryHref = buildDesignCategoryHref(l, r.category);
    return (
      <main
        className="container legal"
        data-design-state="expired"
        style={{ maxWidth: 720, paddingTop: 48, paddingBottom: 72, textAlign: 'center' }}
      >
        <h1>{c.expiredTitle}</h1>
        <p style={{ color: 'var(--ink-2)' }}>{c.expiredDesc}</p>
        <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap', marginTop: 24 }}>
          <Link href={categoryHref} className="btn">
            {c.expiredCategory}
          </Link>
          <Link href="/contact" className="btn ghost">
            {c.expiredQuote}
          </Link>
        </div>
      </main>
    );
  }

  const d = r.design;
  let publishedModels: PublishedModel[] = [];
  try {
    publishedModels = await listPublishedModels();
  } catch {
    // 已发布模型表读取失败时安全回退到静态 products.ts 资源，不阻断分享页
  }

  const resolved = resolveDesignProduct(d, publishedModels);
  const config = parseSafeDesignConfig(d.config);
  const productT = await getTranslations({ locale: l, namespace: 'Products' });
  const key = resolved.productKey;
  const productName =
    key && productT.has(`names.${key}`)
      ? productT(`names.${key}`)
      : formatToken(d.productSlug) || c.fallbackTitle;
  const productDesc =
    key && productT.has(`desc.${key}`) ? productT(`desc.${key}`) : undefined;
  const posterAlt = resolved.posterAlt?.[l] ?? c.altFallback(productName);

  const inquiryHref = buildDesignInquiryHref(d, key);
  const categoryLinkHref = buildDesignCategoryHref(l, key);

  const hasSpecs = Boolean(
    config.size ||
      config.material ||
      (config.finishes && config.finishes.length > 0) ||
      (config.colors && Object.keys(config.colors).length > 0) ||
      typeof config.quantity === 'number' ||
      config.logo,
  );

  return (
    <main
      className="container"
      data-design-id={d.id}
      data-product={d.productSlug}
      style={{ paddingTop: 28, paddingBottom: 72 }}
    >
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
          marginBottom: 20,
          paddingBottom: 14,
          borderBottom: '1px solid var(--line)',
        }}
      >
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', fontSize: 14, color: 'var(--ink-2)' }}>
          <strong style={{ color: 'var(--ink)' }}>{c.badge}</strong>
          <span>
            {c.designIdLabel}: <code>{d.id}</code>
          </span>
          <span>
            {d.expiresAt ? `${c.validUntil}: ${formatDate(d.expiresAt, l)}` : c.permanent}
          </span>
        </div>
        <CopyShareLinkButton locale={l} />
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 340px), 1fr))',
          gap: 28,
          alignItems: 'start',
        }}
      >
        <section aria-label={productName}>
          <SharedDesignPreview
            locale={l}
            slug={key ?? d.productSlug}
            productName={productName}
            modelUrl={resolved.modelUrl}
            posterUrl={resolved.posterUrl}
            posterAlt={posterAlt}
            animated={resolved.animated}
            animationClips={resolved.animationClips}
            premium={resolved.premium}
          />

          {d.hasLogo && (
            <div
              className="card"
              style={{
                marginTop: 16,
                padding: 16,
                display: 'flex',
                alignItems: 'center',
                gap: 16,
              }}
            >
              {/* 客户私有 logo 由同源 /api/designs/:id/logo 返回（private, no-store, noindex） */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={`/api/designs/${encodeURIComponent(d.id)}/logo`}
                alt={c.logoAlt}
                style={{
                  width: 64,
                  height: 64,
                  objectFit: 'contain',
                  border: '1px solid var(--line)',
                  background: '#ffffff',
                  padding: 6,
                }}
              />
              <div>
                <p style={{ margin: '0 0 4px', fontWeight: 700, fontSize: 14 }}>{c.logoTitle}</p>
                {config.logo && (
                  <p style={{ margin: 0, fontSize: 13, color: 'var(--ink-2)' }}>
                    {c.logoPlacement}: {formatToken(config.logo.placement)}
                  </p>
                )}
              </div>
            </div>
          )}
        </section>

        <section
          className="card"
          style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 18 }}
        >
          <div>
            <h1 style={{ fontSize: 'clamp(24px, 4vw, 34px)', margin: '0 0 8px' }}>
              {productName}
            </h1>
            {productDesc && (
              <p style={{ margin: 0, color: 'var(--ink-2)' }}>{productDesc}</p>
            )}
          </div>

          <div style={{ borderTop: '1px solid var(--line)', paddingTop: 16 }}>
            <h2 style={{ fontSize: 18, margin: '0 0 12px' }}>{c.specsTitle}</h2>
            {!hasSpecs ? (
              <p style={{ margin: 0, fontSize: 14, color: 'var(--ink-2)' }}>{c.noSpecs}</p>
            ) : (
              <dl style={{ margin: 0, display: 'grid', gap: 10, fontSize: 14 }}>
                {config.size && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.dimensions}</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>
                      {config.size.length} × {config.size.width} × {config.size.height} {config.size.unit}
                    </dd>
                  </div>
                )}
                {config.material && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.material}</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>{formatToken(config.material)}</dd>
                  </div>
                )}
                {config.finishes && config.finishes.length > 0 && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.finishes}</dt>
                    <dd style={{ margin: 0, fontWeight: 600, textAlign: 'right' }}>
                      {config.finishes.map(formatToken).join(', ')}
                    </dd>
                  </div>
                )}
                {config.colors && Object.keys(config.colors).length > 0 && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.colors}</dt>
                    <dd style={{ margin: 0, display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'flex-end' }}>
                      {Object.entries(config.colors).map(([slot, hex]) => (
                        <span
                          key={slot}
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                            padding: '2px 8px',
                            border: '1px solid var(--line)',
                            fontSize: 13,
                          }}
                        >
                          <span
                            aria-hidden="true"
                            style={{
                              width: 12,
                              height: 12,
                              background: hex,
                              border: '1px solid rgba(0,0,0,.2)',
                              display: 'inline-block',
                            }}
                          />
                          {slot}: {hex.toUpperCase()}
                        </span>
                      ))}
                    </dd>
                  </div>
                )}
                {typeof config.quantity === 'number' && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.quantity}</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>
                      {new Intl.NumberFormat(l === 'ru' ? 'ru-RU' : 'en-US').format(config.quantity)}
                    </dd>
                  </div>
                )}
                {config.logo && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <dt style={{ color: 'var(--ink-2)' }}>{c.logoPlacement}</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>{formatToken(config.logo.placement)}</dd>
                  </div>
                )}
              </dl>
            )}
          </div>

          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 10,
              borderTop: '1px solid var(--line)',
              paddingTop: 18,
            }}
          >
            <Link
              href={inquiryHref}
              className="btn"
              data-testid="shared-design-inquire"
            >
              {c.ctaPrimary}
            </Link>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              <Link href={categoryLinkHref} className="btn ghost" style={{ flex: '1 1 160px' }}>
                {c.ctaCategory}
              </Link>
              <Link href="/products" className="btn ghost" style={{ flex: '1 1 160px' }}>
                {c.ctaCatalog}
              </Link>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
