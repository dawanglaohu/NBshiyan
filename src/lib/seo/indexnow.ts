import { isProdEnvFrom } from '../site';
import { PUBLISHED_LOCALES } from '@/i18n/published-locales';
import { isCategoryLocaleLive } from './categoryPages';
// IndexNow 推送（Refs #74），使用全局参与端点 api.indexnow.org。
// 只在生产环境、并且 INDEXNOW_KEY 格式合法时启用；否则所有函数都是空操作。
// 端点写死；URL 只用 NEXT_PUBLIC_SITE_URL 拼接，绝不使用 webhook 里的主机名。
// 失败永远不抛出、不重试、不阻塞调用方：只记录错误类型，不记录密钥、URL 或响应内容。
import { UpstashStore, type RateLimitStore } from '@/lib/server/ratelimit';

export const INDEXNOW_KEY_RE = /^[a-zA-Z0-9-]{8,128}$/;
export const INDEXNOW_ENDPOINT = 'https://api.indexnow.org/indexnow';
export const DEDUPE_MS = 10 * 60_000;
export const TIMEOUT_MS = 5_000;
const MAX_URLS = 10_000;
const SLUG_RE = /^[a-z0-9-]{1,96}$/;
const LOCALES = PUBLISHED_LOCALES;
const PATH_RE = new RegExp(`^/(${LOCALES.join('|')})(/[a-z0-9-]+)*$`);

type Env = Record<string, string | undefined>;

/**
 * 去重存储：只用 Upstash（serverless 多实例下内存去重无效）。
 * 没配 Upstash 时返回 null，整个功能关闭；Upstash 出错时 fallback 一律返回 false（不推送、不重试）。
 */
export function indexNowDedupeStore(env: Env = process.env): RateLimitStore | null {
  const url = env.UPSTASH_REDIS_REST_URL, token = env.UPSTASH_REDIS_REST_TOKEN;
  if (env.RATE_LIMIT_STORE !== 'upstash' || !url?.startsWith('https://') || !token) return null;
  const s = new UpstashStore(url, token, 1500, 'indexnow:');
  // Upstash 出错时按「已推过」处理（不推送），和之前的行为一致
  return { hit: (k, l, w) => s.hit(k, l, w).catch(() => false), refund: (k, w) => s.refund(k, w).catch(() => {}) };
}

/** 返回可用的密钥；未设置、格式不对或不是生产环境时返回 null（功能整体关闭）。 */
export function activeIndexNowKey(env: Env = process.env): string | null {
  const key = env.INDEXNOW_KEY?.trim();
  if (!isProdEnvFrom(env) || !key || !INDEXNOW_KEY_RE.test(key)) return null;
  return key;
}

/**
 * 哪些 Sanity 类型的页面已经上线、可以推送。和 sitemap 保持一致：
 * - product：与 CATEGORY_PAGES_LIVE 一起打开，推送 /{locale}/products/{slug}（仅已上线语言）。
 * - article：双语文章路由已上线并纳入 sitemap，推送 /en/articles/{slug} 与 /ru/articles/{slug}。
 * - solution：仍由静态列表驱动、未接入 Sanity 详情，保持关闭。
 */
export const INDEXNOW_LIVE_TYPES: Record<string, { live: boolean; prefix: string }> = {
  product: { live: true, prefix: 'products' },
  solution: { live: false, prefix: 'solutions' },
  article: { live: true, prefix: 'articles' },
};

type SlugObj = { current?: unknown } | undefined;
export type SanityWebhookDoc = {
  _type?: unknown;
  slug?: { en?: SlugObj; ru?: SlugObj };
  seo?: { noindex?: unknown };
};

/**
 * Sanity 文档 → 需要推送的相对路径。noindex、未上线类型、slug 不合法的一律不推。
 * fix1 口径：品类页（prefix=products）只上 en，因此不把未上线的 ru 路径推给搜索引擎；
 * 其他前缀与推送端点、去重、重试逻辑均不变。
 */
export function pathsForSanityDoc(doc: SanityWebhookDoc, live = INDEXNOW_LIVE_TYPES): string[] {
  const t = typeof doc?._type === 'string' ? live[doc._type] : undefined;
  if (!t?.live || doc.seo?.noindex === true) return [];
  return LOCALES.flatMap((l) => {
    if (t.prefix === 'products' && !isCategoryLocaleLive(l)) return [];
    const s = doc.slug?.[l]?.current;
    return typeof s === 'string' && SLUG_RE.test(s) ? [`/${l}/${t.prefix}/${s}`] : [];
  });
}

/** 3D 模型上架后，3D 展示页 /products 的内容变了。 */
export function pathsForModelPublish(): string[] {
  return LOCALES.map((l) => `/${l}/products`);
}

function decodeBasicXmlEntities(input: string): string {
  return input
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'");
}

/**
 * 从 sitemap.xml 提取合法站内相对路径（已去重、保持出现顺序、最多 MAX_URLS 条）：
 * - siteUrl 必须是合法 https URL；
 * - 仅接受 <loc> 中与 siteUrl 同 origin、无 userinfo / query / hash / 反斜杠 / 路径遍历且匹配 PATH_RE 的站内路径；
 * - 自动忽略 XML 注释、非本站域名、未发布语言及管理/接口路径。
 */
export function extractSitemapPaths(xml: string, siteUrl: string): string[] {
  if (!xml || !siteUrl) return [];
  let site: URL;
  try {
    site = new URL(siteUrl.trim());
    if (site.protocol !== 'https:' || site.username || site.password) return [];
  } catch {
    return [];
  }

  const stripped = xml.replace(/<!--[\s\S]*?-->/g, '');
  const locRe = /<loc>\s*(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?\s*<\/loc>/gi;
  const seen = new Set<string>();
  const paths: string[] = [];

  for (const match of stripped.matchAll(locRe)) {
    const raw = decodeBasicXmlEntities(match[1].trim());
    if (!raw || raw.includes('\\') || raw.includes('..')) continue;
    let parsed: URL;
    try {
      parsed = new URL(raw);
    } catch {
      continue;
    }
    if (
      parsed.protocol !== 'https:' ||
      parsed.origin !== site.origin ||
      parsed.username ||
      parsed.password ||
      parsed.search ||
      parsed.hash
    ) {
      continue;
    }
    const normalizedPath = parsed.pathname.length > 1 ? parsed.pathname.replace(/\/+$/, '') : parsed.pathname;
    if (!PATH_RE.test(normalizedPath)) continue;
    if (seen.has(normalizedPath)) continue;
    seen.add(normalizedPath);
    paths.push(normalizedPath);
    if (paths.length >= MAX_URLS) break;
  }

  return paths;
}

export type IndexNowDeps = {
  env?: Env;
  store?: RateLimitStore;
  fetchImpl?: typeof fetch;
  siteUrl?: string;
  log?: (msg: string) => void;
  /** Request deadline override; defaults to TIMEOUT_MS. */
  timeoutMs?: number;
};

/** 去重（同一 URL 10 分钟内只推一次）后合并成一个 POST。永不抛出。返回实际推送的 URL 数。 */
export async function submitIndexNow(paths: string[], deps: IndexNowDeps = {}): Promise<number> {
  const log = deps.log ?? ((m: string) => console.error(m));
  try {
    const env = deps.env ?? process.env;
    const key = activeIndexNowKey(env);
    if (!key || !paths.length) return 0;
    const site = (deps.siteUrl ?? env.NEXT_PUBLIC_SITE_URL ?? '').replace(/\/$/, '');
    let host: string;
    try {
      const u = new URL(site);
      if (u.protocol !== 'https:') return 0;
      host = u.host;
    } catch { return 0; }
    const store = deps.store ?? indexNowDedupeStore(env);
    if (!store) return 0;
    const urls: string[] = [];
    for (const p of [...new Set(paths)]) {
      if (!PATH_RE.test(p)) continue;
      const url = `${site}${p}`;
      if (new URL(url).host !== host) continue;
      if (await store.hit(url, 1, DEDUPE_MS)) urls.push(url);
      if (urls.length >= MAX_URLS) break;
    }
    if (!urls.length) return 0;
    const res = await (deps.fetchImpl ?? fetch)(INDEXNOW_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
      body: JSON.stringify({ host, key, keyLocation: `${site}/${key}.txt`, urlList: urls }),
      signal: AbortSignal.timeout(deps.timeoutMs ?? TIMEOUT_MS),
      cache: 'no-store',
    });
    if (!res.ok) { log(`[indexnow] errorSummary=http_${res.status}`); return 0; }
    return urls.length;
  } catch (e) {
    log(`[indexnow] errorSummary=${(e as Error)?.name ?? 'Error'}`);
    return 0;
  }
}
