/**
 * 登录后回跳地址只允许站内相对路径（#91）：以单个 '/' 开头，不能是 '//'、'/\'，不含控制字符或反斜杠。
 * 不合法一律回落到 fallback，防止开放重定向。
 */
export function safeCallbackPath(raw: string | null | undefined, fallback = '/admin'): string {
  if (typeof raw !== 'string' || raw.length === 0 || raw.length > 2048) return fallback;
  if (!raw.startsWith('/') || raw.startsWith('//')) return fallback;
  if (/[\\\u0000-\u001f\u007f]/.test(raw)) return fallback;
  try {
    const base = 'https://admin.invalid';
    const u = new URL(raw, base);
    if (u.origin !== base) return fallback;
    return u.pathname + u.search;
  } catch { return fallback; }
}

const ADMIN_CALLBACK_FALLBACK = '/admin/inquiries';

/** 绝对地址只认配置里的源。APP_ORIGIN 有值时只用它，解析失败也不改看 AUTH_URL。两者都没有或解析失败时，绝对地址一律拒绝。 */
function configuredCallbackOrigin(): string | null {
  const app = process.env.APP_ORIGIN;
  const chosen = typeof app === 'string' && app.length > 0 ? app : process.env.AUTH_URL;
  if (typeof chosen !== 'string' || chosen.length === 0) return null;
  try {
    return new URL(chosen).origin;
  } catch {
    return null;
  }
}

/**
 * 同源绝对地址收成 pathname + search（丢掉 hash）。
 * 源只来自 APP_ORIGIN / AUTH_URL，不读 Host 或 X-Forwarded-*。
 * 不是绝对地址时原样返回，交给后面的站内规则。
 */
function relativeAdminCallback(raw: string | null | undefined): string | null | undefined {
  if (typeof raw !== 'string' || !/^[a-z][a-z0-9+.-]*:/i.test(raw)) return raw;
  const origin = configuredCallbackOrigin();
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (!origin || parsed.origin !== origin || /%2f|%5c|%2e/i.test(raw)) return null;
  return parsed.pathname + parsed.search;
}

/**
 * 登录后只回到后台。绝对地址先收成同源路径，再按站内路径规范化，并拒绝 %2f / %5c / %2e。
 * 规范化结果必须正好是 /admin，或落在 /admin/ 下面。其余回到询盘列表。
 * 对已经规范化的结果再调用一次，结果不变。
 */
export function adminCallbackPath(raw: string | null | undefined): string {
  const candidate = relativeAdminCallback(raw);
  const normalized = safeCallbackPath(candidate, ADMIN_CALLBACK_FALLBACK);
  if (typeof candidate === 'string' && /%2f|%5c|%2e/i.test(candidate)) return ADMIN_CALLBACK_FALLBACK;
  const path = normalized.split('?')[0] ?? normalized;
  if (path !== '/admin' && !path.startsWith('/admin/')) return ADMIN_CALLBACK_FALLBACK;
  return normalized;
}

/** 后台页面、绑定页和会话失效后的回跳都进自定义登录页，不再经过 /api/auth/signin。 */
export function adminLoginHref(path: string | null | undefined): string {
  return `/admin-login?callbackUrl=${encodeURIComponent(adminCallbackPath(path))}`;
}

export const LOGIN_DEFAULT_CALLBACK = '/admin/stats';
export type LoginRole = 'ADMIN' | 'SALES' | 'EDITOR';
export type AdminLoginLocale = 'en' | 'ru';

/**
 * 唯一登录页按角色可见性核对的已开放后台路由前缀（与服务端 layout-gate 角色范围对齐，排除未上线或关闭门禁路径）。
 * 只做登录后客户端/重定向目标过滤，不替代服务端页面与 API 的独立鉴权。
 */
export const LOGIN_ROUTE_ROLES: Readonly<Record<string, readonly LoginRole[]>> = {
  '/admin/stats': ['ADMIN', 'EDITOR', 'SALES'],
  '/admin/account': ['ADMIN', 'EDITOR', 'SALES'],
  '/admin/inquiries': ['ADMIN', 'SALES'],
  '/admin/chat': ['ADMIN', 'SALES'],
  '/admin/models': ['ADMIN', 'EDITOR'],
  '/admin/specs': ['ADMIN', 'EDITOR'],
  '/admin/settings': ['ADMIN'],
  '/admin/users': ['ADMIN'],
};

/**
 * 新登录流程的站内后台回跳规范化：
 * 空值、默认 /admin、跨源地址、编码路径穿越、非 /admin/ 路径及关闭门禁的 /admin/mail 一律归一到 /admin/stats。
 */
export function loginCallbackPath(raw: string | null | undefined): string {
  const candidate = relativeAdminCallback(raw);
  if (typeof candidate !== 'string' || /%2f|%5c|%2e/i.test(candidate)) return LOGIN_DEFAULT_CALLBACK;
  const normalized = safeCallbackPath(candidate, '');
  if (!normalized) return LOGIN_DEFAULT_CALLBACK;
  const cleanPath = (normalized.split('?')[0] ?? '').replace(/\/+$/, '') || '/';
  if (cleanPath === '/admin' || !cleanPath.startsWith('/admin/')) return LOGIN_DEFAULT_CALLBACK;
  if (cleanPath === '/admin/mail' || cleanPath.startsWith('/admin/mail/')) return LOGIN_DEFAULT_CALLBACK;
  return normalized;
}

export function rolesForLoginCallback(rawPath: string | null | undefined): readonly LoginRole[] {
  if (typeof rawPath !== 'string') return [];
  const cleanPath = (rawPath.split('?')[0] ?? '').replace(/\/+$/, '') || '/';
  let best: string | null = null;
  for (const key of Object.keys(LOGIN_ROUTE_ROLES)) {
    const hit = cleanPath === key || cleanPath.startsWith(`${key}/`);
    if (hit && (!best || key.length > best.length)) best = key;
  }
  return best ? LOGIN_ROUTE_ROLES[best] : [];
}

/** 登录成功后结合服务端 GET /api/admin/account 返回的权威角色裁剪回跳，无当前角色权限的路径回落到 /admin/stats（E-96）。 */
export function resolveLoginRedirectPath(raw: string | null | undefined, role: string | null | undefined): string {
  const target = loginCallbackPath(raw);
  if (typeof role !== 'string' || !role) return LOGIN_DEFAULT_CALLBACK;
  const allowed = rolesForLoginCallback(target);
  return (allowed as readonly string[]).includes(role) ? target : LOGIN_DEFAULT_CALLBACK;
}

/**
 * Auth.js callbacks.redirect 安全同源重定向：
 * 保留 /admin-login、/admin-enroll、/admin-recovery 与 /api/auth/* 的错误/退出跳转；
 * 其余登录成功目标跨源、非后台或默认 /admin 统一收口到同源 /admin/stats。
 */
export function authRedirectUrl(url: string, baseUrl: string): string {
  let baseOrigin: string;
  try {
    baseOrigin = new URL(baseUrl).origin;
  } catch {
    return LOGIN_DEFAULT_CALLBACK;
  }
  const fallback = `${baseOrigin}${LOGIN_DEFAULT_CALLBACK}`;
  if (typeof url !== 'string' || url.length === 0 || url.length > 2048) return fallback;
  if (url.startsWith('//') || /[\\\u0000-\u001f\u007f]/.test(url) || /%2f|%5c|%2e/i.test(url)) return fallback;
  let parsed: URL;
  try {
    parsed = new URL(url, baseOrigin);
  } catch {
    return fallback;
  }
  if (parsed.origin !== baseOrigin) return fallback;
  if (
    parsed.pathname === '/admin-login'
    || parsed.pathname === '/admin-enroll'
    || parsed.pathname === '/admin-recovery'
    || parsed.pathname.startsWith('/api/auth/')
  ) {
    return `${baseOrigin}${parsed.pathname}${parsed.search}`;
  }
  return `${baseOrigin}${loginCallbackPath(`${parsed.pathname}${parsed.search}`)}`;
}

/** 解析 /admin-login 展示语言：优先采用公开站点 NEXT_LOCALE cookie（en/ru），其次按 Accept-Language 在 en/ru 间选择，默认 en。 */
export function resolveAdminLoginLocale(
  cookieLocale: string | null | undefined,
  acceptLanguage: string | null | undefined,
): AdminLoginLocale {
  const normalizedCookie = cookieLocale?.trim().toLowerCase();
  if (normalizedCookie === 'ru') return 'ru';
  if (normalizedCookie === 'en') return 'en';
  if (!acceptLanguage) return 'en';
  const ranked: { lang: AdminLoginLocale; q: number; index: number }[] = [];
  for (const [index, part] of acceptLanguage.split(',').entries()) {
    const [rawTag, ...params] = part.split(';');
    const tag = rawTag?.trim().toLowerCase() ?? '';
    if (!tag || tag === '*') continue;
    let q = 1;
    for (const param of params) {
      const [key, value] = param.split('=');
      if (key?.trim().toLowerCase() !== 'q') continue;
      const parsed = Number(value);
      if (Number.isFinite(parsed)) q = parsed;
    }
    if (!(q > 0)) continue;
    const lang: AdminLoginLocale | null = tag.startsWith('ru') ? 'ru' : tag.startsWith('en') ? 'en' : null;
    if (lang) ranked.push({ lang, q, index });
  }
  ranked.sort((left, right) => (right.q - left.q) || (left.index - right.index));
  return ranked[0]?.lang ?? 'en';
}
