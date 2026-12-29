import type { AccountRole } from '@/lib/contracts/account';

/** Public routes this layer registers. Later tasks append their own entries to this table. */
export const PUBLIC_ROUTES = {
  home: { id: 'home', path: '/', entryId: 'home-link' },
  products: { id: 'products', path: '/products', entryId: 'products-link' },
  articles: { id: 'articles', path: '/articles', entryId: 'articles-link' },
  boxCalculator: { id: 'box-calculator', path: '/tools/box-calculator', entryId: 'box-calculator-link' },
  contact: { id: 'contact', path: '/contact', entryId: 'contact-link' },
  about: { id: 'about', path: '/about', entryId: 'about-link' },
  privacy: { id: 'privacy', path: '/privacy', entryId: 'privacy-link' },
} as const;

export type PublicRouteId = keyof typeof PUBLIC_ROUTES;

/** Admin routes registered by this layer; display hint only, never authorization. */
export const INQUIRY_INBOX = '/admin/inquiries';
export const INQUIRY_HISTORY = INQUIRY_INBOX + '?view=history';

const INQUIRY_FILTERS = ['status', 'q', 'from', 'to', 'product', 'assignee', 'page', 'anon'];

/** Preserve bookmarks for the previous filtered list, even without an explicit history tab. */
export function isInquiryHistory(query: Pick<URLSearchParams, 'has' | 'get'>) {
  return query.get('view') === 'history' ||
    (!query.has('conversation') && INQUIRY_FILTERS.some((field) => query.has(field)));
}

export const ADMIN_ROUTES = {
  account: {
    id: 'admin-account',
    path: '/admin/account',
    entryId: 'admin-account-link',
    roles: ['ADMIN', 'SALES', 'EDITOR'] as const,
  },
  devices: {
    id: 'admin-account-devices',
    path: '/admin/account/devices',
    entryId: 'account-devices-link',
    roles: ['ADMIN', 'SALES', 'EDITOR'] as const,
  },
  chat: {
    id: 'admin-chat',
    path: '/admin/chat',
    entryId: 'admin-chat-link',
    roles: ['ADMIN', 'SALES'] as const,
  },
  stats: {
    id: 'admin-stats',
    path: '/admin/stats',
    entryId: 'stats-link',
    roles: ['ADMIN', 'SALES', 'EDITOR'] as const,
  },
} as const;

export type AdminRouteId = keyof typeof ADMIN_ROUTES;

/**
 * 当前已上线且可供登录后回跳进入的后台路由及其允许角色（与服务端 layout-gate 对齐，不含未交付或关闭页面）。
 * 仅用于登录后跳转目标筛选，不替代服务端页面与 API 的独立鉴权。
 */
export const DELIVERED_ADMIN_ROUTE_ROLES: Readonly<Record<string, readonly AccountRole[]>> = {
  [ADMIN_ROUTES.account.path]: ADMIN_ROUTES.account.roles,
  [ADMIN_ROUTES.devices.path]: ADMIN_ROUTES.devices.roles,
  [ADMIN_ROUTES.chat.path]: ADMIN_ROUTES.chat.roles,
  '/admin/stats': ['ADMIN', 'EDITOR', 'SALES'],
  '/admin/inquiries': ['ADMIN', 'SALES'],
  '/admin/models': ['ADMIN', 'EDITOR'],
  '/admin/specs': ['ADMIN', 'EDITOR'],
  '/admin/settings': ['ADMIN'],
  '/admin/users': ['ADMIN'],
};

/** Independent authentication routes linked from the public site and sign-in form. */
export const AUTH_ROUTES = {
  login: {
    id: 'admin-login',
    path: '/admin-login',
    entryId: 'footer-admin-login',
  },
  enroll: {
    id: 'admin-enroll',
    path: '/admin-enroll',
    entryId: 'login-enroll',
  },
  recovery: {
    id: 'admin-recovery',
    path: '/admin-recovery',
    entryId: 'login-recovery',
  },
} as const;

export type AuthRouteId = keyof typeof AUTH_ROUTES;
