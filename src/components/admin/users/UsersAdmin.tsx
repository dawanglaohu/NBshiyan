'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorText } from '@/components/admin/format';
import { commitAndReveal } from '@/components/admin/reveal-error';
import EnrollLinkPanel from './EnrollLinkPanel';
import { ISSUE_ERROR_TEXT, panelReducer, submitCreate, type PanelState } from '@/lib/admin/enroll-link';
import AdminTime from '@/components/admin/AdminTime';
import dynamic from 'next/dynamic';
import type { ReauthRateLimit } from '@/components/admin/account/ReauthDialog';
import { Button, Input, Select, Status } from '@/components/ui';
import { authorizeAccountRecovery } from '@/lib/client/account';
import { adaptApiError, type ClientLocale } from '@/lib/client/api-errors';
import { RecoveryAuthorizationRequestSchema } from '@/lib/contracts/recovery';
import { CLIENT_DEADLINE_MS } from '@/lib/client/api';
import { AUTH_ROUTES } from '@/lib/navigation/routes';
import { flushSync } from 'react-dom';
import enMessages from '../../../../messages/en.json';
import ruMessages from '../../../../messages/ru.json';
import RecoveryPermitResult, { type RecoveryResult } from './RecoveryPermitResult';

type Role = 'ADMIN' | 'SALES' | 'EDITOR';
type U = { id: string; email: string; name: string; role: Role; disabled: boolean; totpEnabled: boolean; locked: boolean; createdAt: string; lastLoginAt: string | null };
const ROLES: Role[] = ['ADMIN', 'SALES', 'EDITOR'];
const ERR: Record<string, string> = {
  cannot_modify_self: '不能修改自己的账号（停用、降级请让另一位管理员操作）。',
  last_admin: '至少要保留一个有效的管理员。',
  email_taken: '这个邮箱已经有账号了。',
  weak_password: '初始密码至少 12 位，且不能和邮箱相同。',
  invalid: '输入不正确，请检查。',
  ...ISSUE_ERROR_TEXT, // #347 site_url_invalid：按接口分文案，不显示错误码
};
/** 只查自身属性。未知码和 constructor / toString / __proto__ 走 errorText，最后落到通用句。 */
export function userAdminMessage(code: string): string {
  return Object.prototype.hasOwnProperty.call(ERR, code) ? ERR[code] : errorText(code, '操作失败');
}
const msg = userAdminMessage;

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api/admin/users${path}`, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...init });
  if (!res.ok) throw new Error(((await res.json().catch(() => ({}))) as { error?: string }).error || `http_${res.status}`);
  return res.json() as Promise<T>;
}

// Include the client request deadline before allowing a new verification after an ambiguous write.
const UNKNOWN_PERMIT_WAIT_MS = 15 * 60_000 + CLIENT_DEADLINE_MS;
const ReauthDialog = dynamic(() => import('@/components/admin/account/ReauthDialog'));

export default function UsersAdmin({ selfId, locale = 'en' }: { selfId?: string; locale?: ClientLocale } = {}) {
  const copy = (locale === 'ru' ? ruMessages : enMessages).AdminTargetRecovery;
  const [items, setItems] = useState<U[]>();
  const [err, setErr] = useState('');
  const errRef = useRef<HTMLParagraphElement>(null);
  const showErr = (code: string) => commitAndReveal(errRef, () => setErr(msg(code)));
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ email: '', name: '', role: 'SALES' as Role, password: '' });
  const [linkPanel, setLinkPanel] = useState<PanelState>(null);
  // 失败（含 site_url_invalid）时不清表单：填的值和初始密码都保留
  const create = () => run(() => submitCreate((f) => api<unknown>('', { method: 'POST', body: JSON.stringify(f) }), form, {
    onIssued: (issued) => setLinkPanel((s) => panelReducer(s, { type: 'issued', issued, email: form.email })),
    onCreated: () => setForm({ email: '', name: '', role: 'SALES', password: '' }),
  }));

  const load = useCallback(async () => {
    const data = await api<{ items: U[] }>('?all=1');
    setItems(data.items);
  }, []);
  useEffect(() => { load().catch((e: Error) => showErr(e.message)); }, [load]);

  const [success, setSuccess] = useState('');
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(''); setSuccess('');
    try { await fn(); await load(); setSuccess('账号列表已更新'); } catch (e) { showErr((e as Error).message); } finally { setBusy(false); }
  };
  const patch = (id: string, body: Record<string, unknown>) => run(() => api(`/${id}`, { method: 'PATCH', body: JSON.stringify(body) }));
  const [target, setTarget] = useState<U>();
  const [result, setResult] = useState<RecoveryResult>();
  const [rateLimit, setRateLimit] = useState<ReauthRateLimit | null>(null);
  const recoveryTrigger = useRef<HTMLButtonElement>(null);
  const pending = useRef(new Map<string, number>());

  useEffect(() => {
    if (!result || !('permit' in result)) return;
    const deadline = Date.parse(result.permit.expiresAt);
    const expire = () => setResult((current) => current === result ? { email: result.email, expired: true } : current);
    const check = () => { if (Date.now() >= deadline) expire(); };
    const timer = window.setTimeout(expire, Math.max(0, deadline - Date.now()));
    document.addEventListener('visibilitychange', check);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', check);
    };
  }, [result]);

  useEffect(() => {
    const clear = () => flushSync(() => setResult(undefined));
    window.addEventListener('pagehide', clear);
    return () => window.removeEventListener('pagehide', clear);
  }, []);

  function pendingKey(id: string) {
    return `admin.recovery.pending:${selfId}:${id}`;
  }

  function rememberPending(id: string, until?: number) {
    try {
      if (until === undefined) sessionStorage.removeItem(pendingKey(id));
      else sessionStorage.setItem(pendingKey(id), String(until));
    } catch {
      // Storage can be blocked. Keep the current view protected in memory.
    }
    if (until === undefined) pending.current.delete(id);
    else pending.current.set(id, until);
  }

  function openRecovery(user: U, trigger: HTMLButtonElement) {
    recoveryTrigger.current = trigger;
    const key = pendingKey(user.id);
    let until = pending.current.get(user.id) ?? 0;
    try {
      until = Math.max(until, Number(sessionStorage.getItem(key)) || 0);
    } catch {
      // Use the in-memory deadline when session storage is unavailable.
    }
    if (until > Date.now()) {
      setResult({ email: user.email, until });
      return;
    }
    rememberPending(user.id);
    setResult(undefined);
    setTarget(user);
  }

  function dismissResult() {
    setResult(undefined);
    recoveryTrigger.current?.focus();
  }

  async function issuePermit(user: U, actionGrant: string, signal: AbortSignal, formData: FormData) {
    const request = RecoveryAuthorizationRequestSchema.safeParse({
      targetUserId: user.id, reason: formData.get('reason'), actionGrant,
    });
    if (!request.success) {
      return { ...adaptApiError({ kind: 'http', status: 400, body: { error: 'invalid' }, locale }), text: copy.reasonInvalid };
    }

    const until = Date.now() + UNKNOWN_PERMIT_WAIT_MS;
    rememberPending(user.id, until);
    const response = await authorizeAccountRecovery(request.data, { locale, signal });
    if (signal.aborted) return;
    if (response.ok) {
      rememberPending(user.id);
      setResult({ email: user.email, permit: response.data });
      setTarget(undefined);
      return;
    }
    const status = response.status;
    if (response.action === 'unconfirmed' || status === 408
      || (status !== undefined && (status >= 500 || (status >= 200 && status < 300)))) {
      setResult({ email: user.email, until });
      setTarget(undefined);
      return;
    }
    rememberPending(user.id);
    return response;
  }

  return (
    <div className="st-users">
      <h1>账号权限</h1>
      {err && <p ref={errRef} tabIndex={-1} role="alert" className="adm-msg err">{err}</p>}
      {success && !err && <Status tone="success" prefix="已保存">{success}</Status>}
      {result && <RecoveryPermitResult locale={locale} result={result} onDismiss={dismissResult} onReadStatus={() => load().catch((e: Error) => showErr(e.message))} />}
      {linkPanel && <EnrollLinkPanel issued={linkPanel.issued} email={linkPanel.email} onDismiss={() => setLinkPanel((s) => panelReducer(s, { type: 'dismiss' }))} />}
      <form className="adm-card adm-user-form" onSubmit={(e) => { e.preventDefault(); create(); }}>
        <h2>新建账号</h2>
        <div className="st-create-fields">
          <Input label="邮箱" type="email" required maxLength={200} autoComplete="off" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <Input label="姓名" required maxLength={100} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Select label="角色" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</Select>
          <Input label="初始密码" type="password" required minLength={12} maxLength={200} autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        </div>
        <Button type="submit" disabled={busy}>创建</Button>
        <p className="adm-sub">创建后会生成一次性绑定链接，只显示一次。请把初始密码和绑定链接分开私下发给本人，对方打开链接后用邮箱和初始密码绑定 2FA。</p>
      </form>
      <div className="adm-table-wrap" role="region" aria-label="账号列表" tabIndex={0}>
      <table className="adm-card" aria-label="账号权限">
        <thead><tr><th>邮箱</th><th>姓名</th><th>角色</th><th>状态</th><th>最近登录</th><th>操作</th></tr></thead>
        <tbody>
          {!items?.length && <tr><td colSpan={6}>
            <Status tone={err ? 'error' : items ? 'empty' : 'loading'} prefix={err ? '账号列表读取失败' : items ? '暂无账号' : '加载中…'}>{null}</Status>
          </td></tr>}
          {items?.map((u) => (
            <tr key={u.id}>
              <td>{u.email}</td><td>{u.name}</td>
              <td><select aria-label={`${u.email} 的角色`} value={u.role} disabled={busy} onChange={(e) => patch(u.id, { role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
              <td>
                {u.disabled ? '已停用' : u.locked ? '已锁定' : !u.totpEnabled ? '待绑定 2FA' : '正常'}
                {!u.disabled && !u.totpEnabled && <><br /><span className="adm-sub">等本人打开绑定链接</span></>}
              </td>
              <td>{u.lastLoginAt ? <AdminTime iso={u.lastLoginAt} /> : '—'}</td>
              <td><div className="st-row-actions">
                <button className="adm-btn" disabled={busy} onClick={() => { if (u.disabled || confirm(`停用 ${u.email}？对方会立即退出登录。`)) patch(u.id, { disabled: !u.disabled }); }}>{u.disabled ? '启用' : '停用'}</button>
                {u.locked && <button className="adm-btn" disabled={busy} onClick={() => patch(u.id, { unlock: true })}>解锁</button>}
                {selfId && u.id !== selfId && (
                  <Button className="adm-recovery-authorize" lang={locale} variant="secondary" disabled={busy}
                    data-testid={`user-authorize-recovery-${u.id}`} onClick={(event) => openRecovery(u, event.currentTarget)}>
                    {copy.authorize}
                  </Button>
                )}
              </div></td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {target && (
        <ReauthDialog key={target.id} locale={locale} purpose="RECOVERY_AUTHORIZE" targetId={target.id}
          description={copy.description.replace('{account}', () => target.email)} onClose={() => setTarget(undefined)}
          rateLimit={rateLimit} onRateLimitChange={setRateLimit}
          onSessionLost={() => {
            setTarget(undefined);
            setResult(undefined);
            window.location.replace(AUTH_ROUTES.login.path);
          }}
          fields={<Input name="reason" label={copy.reason} required maxLength={500} pattern=".*\S.*"
            autoComplete="off" data-testid="recovery-authorization-reason" />}
          onConfirm={(grant, signal, formData) => issuePermit(target, grant, signal, formData)} />
      )}
    </div>
  );
}
