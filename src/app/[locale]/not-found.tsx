import { useLocale, useTranslations } from 'next-intl';
import { Link } from '@/i18n/navigation';
import { categoryMeta } from '@/lib/seo/categoryMeta';
import { categoryHref } from '@/lib/seo/categoryPages';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import type { Metadata } from 'next';
import { NotFoundTitle } from '@/components/NotFoundTitle';
import { isPublishedLocale } from '@/i18n/published-locales';

// 本地化 404（design/error-pages.html，#125/#195）：不重定向、不放搜索框。状态码仍由调用方 notFound() 给出 404。
// 品类入口走 categoryHref：CATEGORY_PAGES_LIVE 为 true 时链到品类页，为 false 时回退到 3D 目录锚点。
// 标题用 NotFound.meta.title，不继承首页 Meta.title。description 留空，不继承首页描述。
// 不要在这里写 robots。notFound() 会让 Next 插入唯一的 <meta name="robots" content="noindex">；
// 本文件再写 robots 会多出一个 meta。未写 follow 时爬虫按默认 follow 处理，品类链接仍可跟。
// 静态/ISR 路由（如 /[locale]/products/[slug]、/[locale]/articles/[slug]）触发 notFound() 时，
// Next.js 15 会提前并发调用本文件的 generateMetadata；必须先用路由 params.locale 写入 setRequestLocale，
// 否则 getTranslations('NotFound') 会回退调用 headers() 并在静态渲染期抛出 500。
export async function generateMetadata(props?: { params?: Promise<{ locale?: string }> }): Promise<Metadata> {
  const rawLocale = (await props?.params)?.locale;
  if (rawLocale && isPublishedLocale(rawLocale)) {
    setRequestLocale(rawLocale);
  }
  const t = await getTranslations('NotFound');
  return {
    title: t('meta.title'),
    description: null
  };
}

function NotFoundBody() {
  const t = useTranslations('NotFound');
  const names = useTranslations('Products.names');
  const locale = useLocale() as 'en' | 'ru';
  return (
    <main className="container nf">
      <p className="nf-code">{t('code')}</p>
      <svg width="120" height="96" viewBox="0 0 120 96" aria-hidden="true">
        <path d="M20 34 60 18l40 16v44L60 94 20 78Z" fill="#C49A6C" /><path d="M60 50v44L20 78V34Z" fill="#A77D50" />
        <path d="m20 34 40 16 40-16" fill="none" stroke="#8a6440" strokeWidth="2" /><path d="M60 50 76 30 100 34" fill="#d5ad80" />
        <circle cx="96" cy="14" r="9" fill="#FFD166" />
      </svg>
      <h1>{t('title')}</h1>
      <p className="nf-lead">{t('lead')}</p>
      <div className="nf-acts">
        <Link className="btn" href="/contact">{t('quote')}</Link>
        <Link className="btn ghost" href="/">{t('home')}</Link>
      </div>
      <h2>{t('browse')}</h2>
      <ul className="nf-grid">
        {categoryMeta.map((c) => (
          <li key={c.key}><Link href={categoryHref(locale, c.key)}><i aria-hidden="true" />{names(c.key)}</Link></li>
        ))}
      </ul>
    </main>
  );
}

export default function NotFound() {
  return (
    <>
      <NotFoundTitle />
      <NotFoundBody />
    </>
  );
}
