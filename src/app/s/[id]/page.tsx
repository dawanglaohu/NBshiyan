import type { Metadata } from 'next';
import { headers } from 'next/headers';
import { notFound, redirect } from 'next/navigation';
import { UnavailableNotice, unavailableTitle } from '@/app/[locale]/s/unavailable/notice';
import { canonicalFor, lookupDesignForPage } from '@/lib/server/designs';
import {
  buildDesignCategoryHref,
  localeFromAcceptLanguage,
  type SharedDesignLocale,
} from '@/lib/shared-design/resolve';

export const dynamic = 'force-dynamic';

type Props = { params: Promise<{ id: string }> };

const ROBOTS = { index: false, follow: false } as const;

const COPY: Record<
  SharedDesignLocale,
  { expiredTitle: string; expiredText: string; browse: string; quote: string }
> = {
  en: {
    expiredTitle: 'This design link has expired',
    expiredText: 'This shared design link is no longer active. Browse the category or request a fresh quote.',
    browse: 'Browse this category',
    quote: 'Request a Quote',
  },
  ru: {
    expiredTitle: 'Срок действия ссылки истёк',
    expiredText: 'Срок действия этой ссылки истёк. Вы можете перейти в категорию или запросить новый расчёт.',
    browse: 'Перейти к категории',
    quote: 'Запросить расчёт',
  },
};

async function preferredLocale(): Promise<SharedDesignLocale> {
  try {
    const h = await headers();
    return localeFromAcceptLanguage(h.get('accept-language'));
  } catch {
    return 'en';
  }
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const lang = await preferredLocale();
  const r = await lookupDesignForPage(id);
  if (r.state === 'unavailable') return { title: unavailableTitle(lang), robots: ROBOTS };
  if (r.state === 'missing') return { title: 'PackJoyU', robots: ROBOTS };
  const d = r.state === 'ok' ? r.design : r;
  return {
    title: lang === 'ru' ? 'Дизайн упаковки на заказ | PackJoyU' : 'Custom Packaging Design | PackJoyU',
    robots: ROBOTS,
    alternates: { canonical: canonicalFor(d) },
  };
}

/**
 * 无语言前缀的 3D 定制分享短链入口：/s/{id}。
 * - 过期（HTTP 410）和数据库不可用（HTTP 503）正常由 src/middleware.ts 经 HEAD /api/designs/:id 重写处理；
 * - 未过期有效方案自动重定向到带完整导航与 3D 预览的 /{locale}/s/{id}；
 * - 不存在返回 404；全状态严格保持 noindex, nofollow。
 */
export default async function ShortlinkEntryPage({ params }: Props) {
  const { id } = await params;
  const lang = await preferredLocale();
  const r = await lookupDesignForPage(id);

  if (r.state === 'unavailable') return <UnavailableNotice locale={lang} />;
  if (r.state === 'missing') notFound();

  if (r.state === 'expired') {
    const c = COPY[lang];
    const targetLocale = r.locale;
    const categoryHref = `/${targetLocale}${buildDesignCategoryHref(targetLocale, r.category)}`;
    return (
      <main
        className="container legal"
        data-design-state="expired"
        style={{ maxWidth: 720, paddingTop: 48, paddingBottom: 72, textAlign: 'center' }}
      >
        <h1>{c.expiredTitle}</h1>
        <p style={{ color: 'var(--ink-2)' }}>{c.expiredText}</p>
        <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap', marginTop: 24 }}>
          <a href={categoryHref} className="btn">
            {c.browse}
          </a>
          <a href={`/${lang}/contact`} className="btn ghost">
            {c.quote}
          </a>
        </div>
      </main>
    );
  }

  redirect(`/${r.design.locale}/s/${r.design.id}`);
}
