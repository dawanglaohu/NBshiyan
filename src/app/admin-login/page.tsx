import { cookies, headers } from 'next/headers';
import LoginForm from '@/components/admin/auth/LoginForm';
import { loginCallbackPath, resolveAdminLoginLocale } from '@/lib/admin/safe-callback';

export const dynamic = 'force-dynamic';

async function currentLoginLocale() {
  try {
    const [cookieStore, requestHeaders] = await Promise.all([cookies(), headers()]);
    return resolveAdminLoginLocale(cookieStore.get('NEXT_LOCALE')?.value, requestHeaders.get('accept-language'));
  } catch {
    return 'en' as const;
  }
}

/** 地址栏里的 error/code 只决定是否显示通用登录失败提示，不切换登录方式、不回显内部错误码。 */
export default async function AdminLoginPage({
  searchParams,
}: {
  searchParams: Promise<{ callbackUrl?: string; mode?: string | string[]; error?: string; code?: string }>;
}) {
  const [params, initialLang] = await Promise.all([searchParams, currentLoginLocale()]);
  const callbackUrl = loginCallbackPath(params.callbackUrl);
  const urlError = Boolean(params.error || params.code);
  return <LoginForm callbackUrl={callbackUrl} urlError={urlError} initialLang={initialLang} initialMode={params.mode === 'password' ? 'password' : 'totp'} />;
}
