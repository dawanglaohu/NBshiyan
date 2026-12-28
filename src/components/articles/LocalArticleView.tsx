import type { ReactNode } from 'react';
import { Link } from '@/i18n/navigation';
import type { Block, Inline } from '@/lib/seo/categoryMarkdown';
import { categoryMeta } from '@/lib/seo/categoryMeta';
import { categoryHref, findCategoryBySlug, isCategoryLocaleLive } from '@/lib/seo/categoryPages';
import type {
  LocalArticle,
  LocalArticleLocale,
  LocalArticleSummary,
} from '@/lib/content/localArticles';

const COPY = {
  en: {
    listTitle: 'Packaging & Printing Guides',
    listIntro:
      'Practical B2B buying guides on corrugated mailers, folding cartons, rigid gift boxes, paper cups, and print color matching.',
    minRead: (m: number) => `${m} min read`,
    readGuide: 'Read guide',
    home: 'Home',
    articles: 'Articles',
    allArticles: 'All articles',
    relatedHeading: 'Explore related packaging categories',
    ctaHeading: 'Planning a custom packaging order?',
    ctaBody:
      'Share your dimensions, artwork references, and target quantities with our team to receive a written quotation.',
    ctaPrimary: 'Request a Quote',
    ctaSecondary: 'Explore 3D Product Showcase',
    categoryFallback: 'Custom Packaging',
  },
  ru: {
    listTitle: 'Статьи об упаковке и печати',
    listIntro:
      'Практические руководства для бизнеса: почтовые коробки, складной картон, жёсткие подарочные коробки, бумажные стаканы и выбор цвета при печати.',
    minRead: (m: number) => `${m} мин чтения`,
    readGuide: 'Читать статью',
    home: 'Главная',
    articles: 'Статьи',
    allArticles: 'Все статьи',
    relatedHeading: 'Похожие категории упаковки',
    ctaHeading: 'Планируете заказ упаковки с логотипом?',
    ctaBody:
      'Пришлите размеры изделия, референсы или макет — наша команда подготовит расчёт и подскажет конструкцию.',
    ctaPrimary: 'Запросить расчёт',
    ctaSecondary: 'Открыть 3D-каталог',
    categoryFallback: 'Упаковка на заказ',
  },
} as const;

const CATEGORY_LABELS: Record<string, { en: string; ru: string }> = {
  'corrugated-boxes': { en: 'Custom Corrugated Boxes', ru: 'Гофрокороба на заказ' },
  'color-boxes': { en: 'Custom Printed Boxes', ru: 'Картонные коробки с печатью' },
  'gift-boxes': { en: 'Custom Gift Boxes', ru: 'Подарочные коробки на заказ' },
  'pulp-molding': { en: 'Molded Pulp Packaging', ru: 'Формованная целлюлоза' },
  'paper-cups': { en: 'Custom Paper Cups', ru: 'Бумажные стаканы с логотипом' },
  'party-supplies': { en: 'Custom Party Supplies', ru: 'Бумажная посуда для праздника' },
  'wine-boxes': { en: 'Custom Wine Boxes', ru: 'Коробки для вина на заказ' },
  'color-printing': { en: 'Packaging Printing', ru: 'Цветная печать упаковки' },
  'offset-printing': { en: 'Offset Printing Services', ru: 'Офсетная печать упаковки' },
  'gift-cards': { en: 'Custom Greeting Cards', ru: 'Открытки на заказ' },
  'christmas-merchandise': { en: 'Custom Christmas Packaging', ru: 'Новогодняя упаковка на заказ' },
};

function categoryLabel(key: string, locale: LocalArticleLocale): string {
  return CATEGORY_LABELS[key]?.[locale] ?? categoryMeta.find((c) => c.key === key)?.[locale].keyword ?? COPY[locale].categoryFallback;
}

/**
 * 站内正文链接解析：
 * - 若指向某语言尚未上线的品类落地页（例如目前 RU 品类页仍未上线），自动降级到该语言 3D 目录对应品类锚点（/products#<key>），避免站内 404；
 * - 其余站内路径去掉 locale 前缀后交由 next-intl Link 渲染。
 */
export function resolveArticleInternalHref(rawHref: string, locale: LocalArticleLocale): string {
  if (rawHref.startsWith('#')) return rawHref;
  const m = /^\/(en|ru)\/products\/([a-z0-9-]+)(?:[#?].*)?$/i.exec(rawHref);
  if (m) {
    const linkLocale = (m[1].toLowerCase() === 'ru' ? 'ru' : 'en') as LocalArticleLocale;
    const cat = findCategoryBySlug(linkLocale, m[2]) ?? findCategoryBySlug(locale, m[2]);
    if (cat) {
      return isCategoryLocaleLive(locale) ? categoryHref(locale, cat.key, true) : categoryHref(locale, cat.key, false);
    }
  }
  return rawHref.replace(/^\/(?:en|ru)(?=\/|#|$)/, '') || '/';
}

function renderInline(nodes: Inline[], locale: LocalArticleLocale, prefix: string): ReactNode[] {
  return nodes.map((node, index) => {
    const key = `${prefix}-${index}`;
    if (node.type === 'text') return node.text;
    if (node.type === 'code') return <code key={key}>{node.text}</code>;
    if (node.type === 'strong') return <strong key={key}>{renderInline(node.children, locale, key)}</strong>;
    if (node.type === 'em') return <em key={key}>{renderInline(node.children, locale, key)}</em>;
    const children = renderInline(node.children, locale, key);
    if (node.external) {
      return (
        <a key={key} href={node.href} rel="noopener noreferrer">
          {children}
        </a>
      );
    }
    if (node.href.startsWith('#')) return <a key={key} href={node.href}>{children}</a>;
    const href = resolveArticleInternalHref(node.href, locale);
    return <Link key={key} href={href}>{children}</Link>;
  });
}

function renderBlock(block: Block, locale: LocalArticleLocale, key: string): ReactNode {
  if (block.type === 'p') return <p key={key}>{renderInline(block.children, locale, key)}</p>;
  if (block.type === 'h3') return <h3 key={key}>{block.text}</h3>;
  if (block.type === 'ul' || block.type === 'ol') {
    const Tag = block.type === 'ul' ? 'ul' : 'ol';
    return (
      <Tag key={key}>
        {block.items.map((item, idx) => (
          <li key={`${key}-${idx}`}>{renderInline(item, locale, `${key}-${idx}`)}</li>
        ))}
      </Tag>
    );
  }
  return (
    <div key={key} style={{ overflowX: 'auto', marginBottom: 16 }}>
      <table>
        {block.header && (
          <thead>
            <tr>
              {block.header.map((cell, idx) => (
                <th key={idx}>{renderInline(cell, locale, `${key}-h-${idx}`)}</th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {block.rows.map((row, rIdx) => (
            <tr key={rIdx}>
              {row.map((cell, cIdx) => (
                <td key={cIdx}>{renderInline(cell, locale, `${key}-${rIdx}-${cIdx}`)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function LocalArticlesListView({
  locale,
  articles,
}: {
  locale: LocalArticleLocale;
  articles: LocalArticleSummary[];
}) {
  const c = COPY[locale];
  return (
    <main className="container" style={{ paddingTop: 32, paddingBottom: 72 }}>
      <header style={{ maxWidth: 720, marginBottom: 32 }}>
        <h1 style={{ fontSize: 'clamp(28px, 5vw, 40px)', margin: '0 0 12px' }}>{c.listTitle}</h1>
        <p style={{ margin: 0, color: 'var(--ink-2)' }}>{c.listIntro}</p>
      </header>

      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))' }}>
        {articles.map((article) => (
          <article
            key={article.slug}
            className="card"
            style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', padding: 20, gap: 12 }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, fontSize: 13, color: 'var(--ink-2)' }}>
                {article.categoryKey ? <span>{categoryLabel(article.categoryKey, locale)}</span> : <span />}
                <span>{c.minRead(article.readingMinutes)}</span>
              </div>
              <h2 style={{ fontSize: 20, margin: 0, lineHeight: 1.25 }}>
                <Link href={`/articles/${article.slug}`} style={{ textDecoration: 'none' }}>
                  {article.title}
                </Link>
              </h2>
              <p style={{ margin: 0, fontSize: 15, color: 'var(--ink-2)' }}>{article.excerpt}</p>
            </div>
            <div style={{ paddingTop: 4 }}>
              <Link
                href={`/articles/${article.slug}`}
                className="more"
                style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44 }}
              >
                {c.readGuide} →
              </Link>
            </div>
          </article>
        ))}
      </div>

      <section className="cta-band" style={{ marginTop: 48 }}>
        <div style={{ maxWidth: 620 }}>
          <h2 style={{ fontSize: 'clamp(22px, 3vw, 28px)', marginBottom: 8 }}>{c.ctaHeading}</h2>
          <p style={{ margin: 0 }}>{c.ctaBody}</p>
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
          <Link href="/contact" className="btn">
            {c.ctaPrimary}
          </Link>
        </div>
      </section>
    </main>
  );
}

export function LocalArticleDetailView({
  locale,
  article,
}: {
  locale: LocalArticleLocale;
  article: LocalArticle;
}) {
  const c = COPY[locale];
  const inquiryHref = article.categoryKey
    ? `/contact?product=${encodeURIComponent(article.categoryKey)}`
    : '/contact';
  const relatedKeys = article.relatedCategoryKeys.filter((k) =>
    categoryMeta.some((cat) => cat.key === k),
  );

  return (
    <main className="container category-prose" style={{ maxWidth: 'min(44rem, var(--container))', paddingTop: 24 }}>
      <nav aria-label="Breadcrumb" style={{ fontSize: 14, color: 'var(--ink-2)', marginBottom: 16 }}>
        <Link href="/">{c.home}</Link>
        <span aria-hidden="true"> / </span>
        <Link href="/articles">{c.articles}</Link>
      </nav>

      <h1>{article.title}</h1>

      <p style={{ fontSize: 14, color: 'var(--ink-2)', marginBottom: 20 }}>
        {article.categoryKey ? `${categoryLabel(article.categoryKey, locale)} · ` : ''}
        {c.minRead(article.readingMinutes)}
      </p>

      {article.lead.length > 0 && (
        <div className="lead">
          {article.lead.map((block, index) => renderBlock(block, locale, `lead-${index}`))}
        </div>
      )}

      {article.sections.map((section, sIdx) => (
        <section key={`s-${sIdx}`}>
          <h2>{section.heading}</h2>
          {section.blocks.map((block, bIdx) => renderBlock(block, locale, `s-${sIdx}-${bIdx}`))}
        </section>
      ))}

      {relatedKeys.length > 0 && (
        <aside
          aria-label={c.relatedHeading}
          style={{
            marginTop: 36,
            padding: 20,
            border: '1px solid var(--line)',
            borderRadius: 'var(--r-md)',
            background: 'var(--surface)',
          }}
        >
          <h2 style={{ fontSize: 20, margin: '0 0 12px' }}>{c.relatedHeading}</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            {relatedKeys.map((key) => (
              <Link
                key={key}
                href={categoryHref(locale, key)}
                className="btn ghost sm"
                style={{ textDecoration: 'none' }}
              >
                {categoryLabel(key, locale)}
              </Link>
            ))}
          </div>
        </aside>
      )}

      <section
        aria-label={c.ctaHeading}
        style={{
          marginTop: 28,
          padding: 24,
          border: '1.5px solid var(--line)',
          borderRadius: 'var(--r-md)',
          background: 'var(--surface)',
        }}
      >
        <h2 style={{ fontSize: 22, margin: '0 0 8px' }}>{c.ctaHeading}</h2>
        <p style={{ margin: '0 0 16px', color: 'var(--ink-2)' }}>{c.ctaBody}</p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
          <Link href={inquiryHref} className="btn" style={{ textDecoration: 'none' }}>
            {c.ctaPrimary}
          </Link>
          <Link
            href={article.categoryKey ? `/products#${encodeURIComponent(article.categoryKey)}` : '/products'}
            className="btn ghost"
            style={{ textDecoration: 'none' }}
          >
            {c.ctaSecondary}
          </Link>
          <Link href="/articles" className="btn ghost" style={{ textDecoration: 'none' }}>
            {c.allArticles}
          </Link>
        </div>
      </section>
    </main>
  );
}
