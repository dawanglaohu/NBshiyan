import { cookies, headers } from 'next/headers';
import { resolveAdminLoginLocale } from '@/lib/admin/safe-callback';
import { enforceAdminPage } from '@/lib/server/admin/page-access';
import { checkAdminSession } from '@/lib/server/admin/guard';
import UsersAdmin from '@/components/admin/users/UsersAdmin';
// #347 绑定链接面板的离开确认复用站点设置的 ConfirmDialog，需要它的 .st-mask / .st-dialog 样式
import '@/components/admin/settings/settings.css';
import './recovery.css';

// 账号管理只给 ADMIN。layout 已按路由拦截，这里再做一次页面自己的服务端检查：未登录→登录页，停用/角色不符→404；数据接口另有 requireAdmin(['ADMIN'])
export const dynamic = 'force-dynamic';

export default async function Page() {
  const gate = await enforceAdminPage(['ADMIN'], '/admin/users');
  if (!gate.ok) return gate.notice;
  const [session, cookieStore, requestHeaders] = await Promise.all([checkAdminSession(['ADMIN']), cookies(), headers()]);
  const locale = resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  return <UsersAdmin selfId={session.ok ? session.user.id : undefined} locale={locale} />;
}
