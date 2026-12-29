import type { ReactNode } from 'react';
import { Link } from '@/i18n/navigation';
import type { LocalArticleSummary } from '@/lib/content/localArticles';
import type { Block, CategoryArticle as Article, Inline } from '@/lib/seo/categoryMarkdown';
import { safeCertUrl, type Dims } from '@/lib/seo/jsonld/product';

export type CategorySpecDisplay = {
  size?: { min?: Dims; max?: Dims; unit: 'mm' };
  material?: string;
  moq?: { value: number; unit: 'pcs' };
  sampleFee?: { free: true } | { amount: number; currency: string };
  leadTime?: { min?: number; max?: number; unit: 'day' };
  certifications?: Array<{ name: string; certNo?: string; url?: string }>;
  tradeTerms?: string[];
  notes?: string;
};

const SPEC_LABELS = {
  en: {
    heading: 'Key specifications',
    size: 'Dimensions',
    material: 'Material',
    moq: 'MOQ',
    sampleFee: 'Sample fee',
    leadTime: 'Lead time',
    tradeTerms: 'Trade terms',
    certifications: 'Certifications',
    notes: 'Notes',
    pcs: 'pcs',
    days: 'days',
    noCharge: 'Complimentary',
  },
  ru: {
    heading: 'Основные характеристики',
    size: 'Размеры',
    material: 'Материал',
    moq: 'Мин. тираж',
    sampleFee: 'Образец',
    leadTime: 'Срок производства',
    tradeTerms: 'Условия поставки',
    certifications: 'Сертификация',
    notes: 'Примечания',
    pcs: 'шт.',
    days: 'дн.',
    noCharge: 'Без оплаты',
  },
} as const;

const RELATED_LABELS = {
  en: {
    heading: 'Related Packaging Guides',
    readGuide: 'Read guide',
    minRead: (m: number) => `${m} min read`,
    calcBadge: 'Free tool',
    calcTitle: 'Box Size & CBM Volume Calculator',
    calcDesc:
      'Estimate outer box dimensions, carton CBM volume, dimensional weight and pallet loading before requesting a quote.',
    calcAction: 'Open box calculator',
  },
  ru: {
    heading: 'Полезные руководства',
    readGuide: 'Читать статью',
    minRead: (m: number) => `${m} мин чтения`,
    calcBadge: 'Бесплатный инструмент',
    calcTitle: 'Калькулятор объёма и размеров коробок',
    calcDesc:
      'Рассчитайте внешние габариты, объём партии в CBM, объёмный вес и укладку на паллетах перед запросом расчёта.',
    calcAction: 'Открыть калькулятор',
  },
} as const;

function formatDims(d: Dims): string {
  return `${d.l} × ${d.w} × ${d.h}`;
}

function formatSize(size: NonNullable<CategorySpecDisplay['size']>): string | null {
  if (size.min && size.max) return `${formatDims(size.min)} – ${formatDims(size.max)} ${size.unit}`;
  if (size.min) return `≥ ${formatDims(size.min)} ${size.unit}`;
  if (size.max) return `≤ ${formatDims(size.max)} ${size.unit}`;
  return null;
}

function formatLeadTime(lt: NonNullable<CategorySpecDisplay['leadTime']>, unitLabel: string): string | null {
  if (lt.min != null && lt.max != null) {
    return lt.min === lt.max ? `${lt.min} ${unitLabel}` : `${lt.min}–${lt.max} ${unitLabel}`;
  }
  if (lt.min != null) return `≥ ${lt.min} ${unitLabel}`;
  if (lt.max != null) return `≤ ${lt.max} ${unitLabel}`;
  return null;
}

function renderSpecRows(spec: CategorySpecDisplay, locale: 'en' | 'ru'): Array<{ key: string; label: string; value: ReactNode }> {
  const L = SPEC_LABELS[locale];
  const rows: Array<{ key: string; label: string; value: ReactNode }> = [];
  if (spec.size) {
    const formatted = formatSize(spec.size);
    if (formatted) rows.push({ key: 'size', label: L.size, value: formatted });
  }
  if (spec.material?.trim()) rows.push({ key: 'material', label: L.material, value: spec.material.trim() });
  if (spec.moq && spec.moq.value > 0) rows.push({ key: 'moq', label: L.moq, value: `${spec.moq.value.toLocaleString(locale === 'ru' ? 'ru-RU' : 'en-US')} ${L.pcs}` });
  if (spec.sampleFee) {
    const fee = 'free' in spec.sampleFee ? L.noCharge : `${spec.sampleFee.amount} ${spec.sampleFee.currency}`;
    rows.push({ key: 'sampleFee', label: L.sampleFee, value: fee });
  }
  if (spec.leadTime) {
    const lt = formatLeadTime(spec.leadTime, L.days);
    if (lt) rows.push({ key: 'leadTime', label: L.leadTime, value: lt });
  }
  if (spec.tradeTerms?.length) rows.push({ key: 'tradeTerms', label: L.tradeTerms, value: spec.tradeTerms.join(', ') });
  const certs = (spec.certifications ?? []).filter((c) => c.name?.trim());
  if (certs.length) {
    rows.push({
      key: 'certifications',
      label: L.certifications,
      value: certs.map((c, idx) => {
        const href = safeCertUrl(c.url);
        const text = c.certNo?.trim() ? `${c.name.trim()} (${c.certNo.trim()})` : c.name.trim();
        return (
          <span key={`${c.name}-${idx}`}>
            {idx > 0 ? ', ' : ''}
            {href ? <a href={href} rel="noopener noreferrer">{text}</a> : text}
          </span>
        );
      }),
    });
  }
  if (spec.notes?.trim()) rows.push({ key: 'notes', label: L.notes, value: spec.notes.trim() });
  return rows;
}

function renderInline(nodes: Inline[], prefix: string): ReactNode[] {
  return nodes.map((node, index) => {
    const key = `${prefix}-${index}`;
    if (node.type === 'text') return node.text;
    if (node.type === 'code') return <code key={key}>{node.text}</code>;
    if (node.type === 'strong') return <strong key={key}>{renderInline(node.children, key)}</strong>;
    if (node.type === 'em') return <em key={key}>{renderInline(node.children, key)}</em>;
    const children = renderInline(node.children, key);
    if (node.external) return <a key={key} href={node.href} rel="noopener noreferrer">{children}</a>;
    if (node.href.startsWith('#')) return <a key={key} href={node.href}>{children}</a>;
    const href = node.href.replace(/^\/(?:en|ru)(?=\/|#|$)/, '') || '/';
    return <Link key={key} href={href}>{children}</Link>;
  });
}

function renderBlock(block: Block, key: string): ReactNode {
  if (block.type === 'p') return <p key={key}>{renderInline(block.children, key)}</p>;
  if (block.type === 'h3') return <h3 key={key}>{block.text}</h3>;
  if (block.type === 'ul' || block.type === 'ol') {
    const Tag = block.type === 'ul' ? 'ul' : 'ol';
    return <Tag key={key}>{block.items.map((item, index) => <li key={`${key}-${index}`}>{renderInline(item, `${key}-${index}`)}</li>)}</Tag>;
  }
  return (
    <table key={key}>
      {block.header && <thead><tr>{block.header.map((cell, index) => <th key={index}>{renderInline(cell, `${key}-h-${index}`)}</th>)}</tr></thead>}
      <tbody>
        {block.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, index) => <td key={index}>{renderInline(cell, `${key}-${rowIndex}-${index}`)}</td>)}</tr>)}
      </tbody>
    </table>
  );
}

/** 导语在 H1 和 3D 目录链接之间。正文标题从 H2 起。CTA 只显示按钮文字，不显示文案里的写作说明。 */
export default function CategoryArticle({
  article,
  catalogHref,
  catalogLabel,
  productKey,
  poster,
  locale = 'en',
  spec,
  relatedArticles,
  calculatorHref,
}: {
  article: Article;
  catalogHref: string;
  catalogLabel: string;
  productKey?: string;
  poster?: { src: string; alt: string };
  locale?: 'en' | 'ru';
  spec?: CategorySpecDisplay | null;
  relatedArticles?: LocalArticleSummary[];
  calculatorHref?: string;
}) {
  // 删掉 FAQ 等小节后，md 里可能残留一个没有任何正文块的标题；
  // 渲染时跳过这类空 section，避免页面上出现只有标题的分节。
  const sections = article.sections.filter(
    (section) => section.type === 'cta' || section.blocks.length > 0,
  );
  const contactHref = productKey ? `/contact?product=${encodeURIComponent(productKey)}` : '/contact';
  const specRows = spec ? renderSpecRows(spec, locale) : [];
  const ctaIndex = sections.findIndex((s) => s.type === 'cta');
  const related = RELATED_LABELS[locale];
  const hasRelatedArticles = Boolean(relatedArticles && relatedArticles.length > 0);
  const showRelated = hasRelatedArticles || Boolean(calculatorHref);
  const specSection = specRows.length > 0 ? (
    <section key="category-specs" className="category-specs" data-testid="category-specs">
      <h2>{SPEC_LABELS[locale].heading}</h2>
      <table className="category-specs-table">
        <tbody>
          {specRows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              <td>{row.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  ) : null;

  return (
    <>
      <h1>{article.h1}</h1>
      {article.lead.length > 0 && <div className="lead" data-testid="category-lead">{article.lead.map((block, index) => renderBlock(block, `lead-${index}`))}</div>}
      {poster ? (
        <figure className="category-preview" data-testid="category-preview">
          {/* eslint-disable-next-line @next/next/no-img-element -- Product poster matches the 3D catalog card. */}
          <img src={poster.src} alt={poster.alt} width={640} height={480} decoding="async" />
          <figcaption className="category-preview-bar">
            <Link className="btn sm" href={catalogHref} data-testid="catalog-return-link">{catalogLabel}</Link>
          </figcaption>
        </figure>
      ) : (
        <p className="catalog-return"><Link href={catalogHref} data-testid="catalog-return-link">{catalogLabel}</Link></p>
      )}
      {sections.map((section, index) => (
        section.type === 'cta' ? (
          <div key={`cta-wrap-${index}`}>
            {index === ctaIndex ? specSection : null}
            <p className="category-cta"><Link className="btn" href={contactHref}>{section.label}</Link></p>
          </div>
        ) : (
          <section key={`s-${index}`}>{section.id ? <h2 id={section.id}>{section.heading}</h2> : <h2>{section.heading}</h2>}{section.blocks.map((block, blockIndex) => renderBlock(block, `s-${index}-${blockIndex}`))}</section>
        )
      ))}
      {ctaIndex === -1 ? specSection : null}
      {showRelated ? (
        <section className="category-related" data-testid="category-related-guides">
          <h2>{related.heading}</h2>
          {hasRelatedArticles ? (
            <ul className="category-related-list">
              {relatedArticles!.map((item) => (
                <li key={item.slug}>
                  <Link href={`/articles/${item.slug}`} className="category-related-card">
                    <h3>{item.title}</h3>
                    <p>{item.excerpt}</p>
                    <span className="category-related-meta">
                      {related.minRead(item.readingMinutes)} · {related.readGuide} →
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
          {calculatorHref ? (
            <div className="category-tool-card" data-testid="category-calculator-card">
              <span className="category-tool-badge">{related.calcBadge}</span>
              <h3>{related.calcTitle}</h3>
              <p>{related.calcDesc}</p>
              <Link href={calculatorHref} className="btn ghost sm" data-testid="category-calculator-link">
                {related.calcAction} →
              </Link>
            </div>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
