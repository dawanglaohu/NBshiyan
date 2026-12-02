'use client';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { commitAndReveal } from '@/components/admin/reveal-error';
import {
  afterConfirm, afterEnroll, afterVoid, canFinish, codeCheck, CONFIRM_PATH, ENROLL_PATH, ENROLL_RESTART, ENROLL_VOID_FOOT, ENROLL_VOID_HINT, ENROLL_VOID_TEXT, errorText, isVoidCode, groupSecret, inProgress, INITIAL, isCompleteCode,
  KEEP_PAGE_HINT, ENROLL_CREDENTIALS_HINT, normalizeCode, parseSecret, postEnroll, recoveryFilename, recoveryTxt, SIGNIN_HREF, STEPS, stepStatus,
  takeEnrollToken, waitLeft, type EnrollResult, type EnrollState, type Step,
} from '@/lib/admin/enroll';
import { qrSvgDataUrl } from '@/lib/admin/enroll-qr';

const LEAVE_WARNING = '尚未完成绑定';
const TITLES: Record<Step, string> = { 1: '绑定两步验证', 2: '扫码并确认', 3: '保存恢复码' };

export default function EnrollWizard() {
  const [s, setS] = useState<EnrollState>(INITIAL);
  const [enrollToken, setEnrollToken] = useState('');
  const [tokenReady, setTokenReady] = useState(false);
  const [confirmationUnknown, setConfirmationUnknown] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [code, setCode] = useState('');
  const [error, setError] = useState<{ code: string; at: 'top' | 'code' } | null>(null);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const heading = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);
  const leaving = useRef(false);
  const tokenRead = useRef(false);
  const activeRequest = useRef<AbortController | null>(null);
  const downloadUrl = useRef<string | null>(null);
  const pwInput = useRef<HTMLInputElement>(null);
  const topRef = useRef<HTMLDivElement>(null);
  const codeRef = useRef<HTMLParagraphElement>(null);
  const showError = (code: string, at: 'top' | 'code') => {
    commitAndReveal(at === 'code' ? codeRef : topRef, () => setError({ code, at }));
  };
  const focusPw = useRef(false);

  // Strict Mode 会重跑 effect。每个文档只导入一次，避免用已清理的地址覆盖内存令牌。
  useLayoutEffect(() => {
    if (tokenRead.current) return;
    tokenRead.current = true;
    const { token, cleanUrl } = takeEnrollToken(window.location);
    if (cleanUrl !== null) window.history.replaceState(window.history.state, '', cleanUrl);
    if (token !== null) setEnrollToken(token);
    setTokenReady(true);
  }, []);
  const withToken = (body: Record<string, string>) => ({ ...body, token: enrollToken.trim() });
  const submit = async <T,>(send: (request: typeof fetch) => Promise<EnrollResult<T>>) => {
    if (activeRequest.current || !enrollToken.trim()) return null;
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy(true);
    setError(null);
    const result = await send((url, init) => fetch(url, { ...init, signal: controller.signal }));
    if (activeRequest.current !== controller) return null;
    activeRequest.current = null;
    setBusy(false);
    return result;
  };

  const secret = useMemo(() => parseSecret(s.otpauthUri), [s.otpauthUri]);
  const qr = useMemo(() => (s.otpauthUri ? qrSvgDataUrl(s.otpauthUri) : null), [s.otpauthUri]);

  const wipe = useCallback(() => { setPassword(''); setCode(''); setS(INITIAL); }, []);
  const discardTransientResources = useCallback(() => {
    activeRequest.current?.abort();
    activeRequest.current = null;
    if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current);
    downloadUrl.current = null;
  }, []);
  const endEnrollment = useCallback(() => {
    discardTransientResources();
    setConfirmationUnknown(false);
    setEnrollToken('');
    focusPw.current = false;
    setEmail('');
    setShowPw(false);
    setError(null);
    setStatus('');
    setBusy(false);
    wipe();
  }, [discardTransientResources, wipe]);

  // 每一步切换后焦点移到该步标题（首次进入页面不抢焦点）
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    heading.current?.focus();
  }, [s.step, confirmationUnknown]);

  // 绑定进行中离开页面要提醒（点「去登录」除外）。
  const enrolling = inProgress(s);
  useEffect(() => {
    if (!enrolling) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (leaving.current) return;
      e.preventDefault(); e.returnValue = LEAVE_WARNING; return LEAVE_WARNING;
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [enrolling]);
  useLayoutEffect(() => {
    // 返回/前进缓存可能保留整个文档。冻结前同步移除秘密及其 DOM。
    const onPageHide = () => flushSync(endEnrollment);
    window.addEventListener('pagehide', onPageHide);
    return () => {
      window.removeEventListener('pagehide', onPageHide);
      discardTransientResources();
    };
  }, [discardTransientResources, endEnrollment]);

  // 密码已清空、不再明文之后，焦点回到密码框（错误条的聚焦不能留在那里）。
  useEffect(() => {
    if (!focusPw.current || error?.code !== 'bad_credentials' || password !== '' || showPw) return;
    focusPw.current = false;
    pwInput.current?.focus();
  }, [error, password, showPw]);

  // 第 3 步：确认后 30 秒倒计时（确认用掉的码登录时再用会失败并计入锁定次数）
  const left = Math.ceil(waitLeft(s, now) / 1000);
  // 验证码框下方的红字：超过 6 位时提示「请输入 6 位数字验证码」，优先于接口返回的验证码错误；不足 6 位不提示
  const codeLen = codeCheck(code);
  const codeErr = codeLen === 'long' ? 'code_incomplete' : error?.at === 'code' ? error.code : null;
  useEffect(() => {
    if (s.step !== 3 || s.confirmedAt === null) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [s.step, s.confirmedAt]);
  const ready = canFinish(s, now);
  const waitDone = s.step === 3 && left === 0;
  useEffect(() => { if (waitDone) setStatus('已过 30 秒，可以用下一个验证码登录了。'); }, [waitDone]);

  const say = (m: string) => { setStatus(''); requestAnimationFrame(() => setStatus(m)); };

  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await submit((request) =>
      postEnroll<{ otpauthUri: string }>(ENROLL_PATH, withToken({ email: email.trim(), password }), request),
    );
    if (!r) return;
    if (!r.ok) {
      // 401 统一文案：保留邮箱、清空密码，焦点回到密码框。错误条会先聚焦，所以随后再放回密码框。
      if (r.code === 'bad_credentials') { setPassword(''); setShowPw(false); focusPw.current = true; }
      showError(r.code, 'top');
      if (r.code === 'bad_credentials') pwInput.current?.focus();
      return;
    }
    if (!parseSecret(r.data.otpauthUri)) { showError('unknown', 'top'); return; }
    setShowPw(false);
    setS((p) => afterEnroll(p, r.data.otpauthUri));
  };

  const confirm = async (e: React.FormEvent) => {
    e.preventDefault();
    // 不是正好 6 位数字就不发请求（按钮已禁用；这里再挡一次回车提交）
    if (codeCheck(code) !== 'ok' || !isCompleteCode(code)) return;
    const r = await submit((request) =>
      postEnroll<{ recoveryCodes: string[] }>(CONFIRM_PATH, withToken({ email: email.trim(), password, totp: code }), request),
    );
    if (!r) return;
    if ((!r.ok && r.code === 'confirm_unconfirmed') ||
        (r.ok && (!Array.isArray(r.data.recoveryCodes) || !r.data.recoveryCodes.length ||
          !r.data.recoveryCodes.every((value) => typeof value === 'string' && value.trim())))) {
      endEnrollment();
      setConfirmationUnknown(true);
      return;
    }
    // 出错不清空输入框；验证码类错误显示在输入框下方，其他在顶部
    // #350 失败过多、绑定作废：清掉验证码和二维码，只留「重新开始绑定」（错误码待后端定，见 ENROLL_VOID_CODES）
    if (!r.ok && isVoidCode(r.code)) { setCode(''); setS((p) => afterVoid(p)); return; }
    if (!r.ok) { showError(r.code, r.code === 'bad_totp' || r.code === 'invalid' ? 'code' : 'top'); return; }
    const t = Date.now();
    setPassword(''); setCode(''); setNow(t);
    setEnrollToken('');
    setS((p) => afterConfirm(p, r.data.recoveryCodes, t));
  };

  const copy = async (text: string, okMsg: string) => {
    try { await navigator.clipboard.writeText(text); say(okMsg); } catch { say('复制失败，请手动选中后复制'); }
  };

  const download = () => {
    if (!s.recoveryCodes) return;
    if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current);
    const url = URL.createObjectURL(new Blob([recoveryTxt(s.recoveryCodes)], { type: 'text/plain;charset=utf-8' }));
    downloadUrl.current = url;
    const a = document.createElement('a');
    a.href = url; a.download = recoveryFilename; a.rel = 'noopener';
    document.body.appendChild(a); a.click(); a.remove();
    // 延后释放：同步 revoke 在个别浏览器里会让下载失败（与 MailParts 一致）
    setTimeout(() => {
      if (downloadUrl.current !== url) return;
      URL.revokeObjectURL(url);
      downloadUrl.current = null;
    }, 10_000);
    say('已下载恢复码文件');
  };

  // 重新开始：回到第 1 步，清空内存里的邮箱、密码和验证码
  const restart = () => { setError(null); setShowPw(false); wipe(); setEmail(''); };

  // 去登录：回跳地址写死（SIGNIN_HREF），先清掉内存里的密码、密钥和恢复码
  const goSignin = (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (!ready) { e.preventDefault(); return; }
    leaving.current = true;
    endEnrollment();
  };

  const topErr = error?.at === 'top' ? <div ref={topRef} tabIndex={-1} className="en-err" role="alert">{errorText(error.code)}</div> : null;
  if (!tokenReady) return <main className="en-wrap"><div className="en-card" aria-busy="true" /></main>;
  if (confirmationUnknown) return (
    <main className="en-wrap">
      <div className="en-card">
        <h1 ref={heading} tabIndex={-1}>绑定结果待核实</h1>
        <p>请等待身份验证器显示下一个验证码，再用邮箱、密码和新验证码登录，核实绑定结果。</p>
        <p>登录成功后，如需新的恢复码，请重新验证本人身份并更换验证器。</p>
        <a className="en-btn" href={SIGNIN_HREF}>去登录核实绑定</a>
      </div>
    </main>
  );
  const keepHint = enrollToken && s.step < 3 && !s.voided ? <p className="en-keep" data-testid="enroll-keep-hint">{KEEP_PAGE_HINT}</p> : null;
  return (
    <main className="en-wrap">
      <div className="en-card">
        <ol className="en-steps" aria-label="绑定进度">
          {STEPS.map((label, i) => {
            const st = stepStatus(s.step, (i + 1) as Step);
            return (
              <li key={label} className={st === 'done' ? 'done' : st === 'current' ? 'cur' : ''} aria-current={st === 'current' ? 'step' : undefined}>
                <i aria-hidden="true">{st === 'done' ? '✓' : i + 1}</i>
                <span>{label}<span className="sr-only">{st === 'done' ? '（已完成）' : st === 'current' ? '（当前步骤）' : '（未开始）'}</span></span>
              </li>
            );
          })}
        </ol>

        <h1 ref={heading} tabIndex={-1}>{TITLES[s.step]}</h1>
        <p role="status" aria-live="polite" className="sr-only">{status}</p>

        {s.step === 1 && (
          <form onSubmit={start}>
            {keepHint}
            <p className="en-lead">{ENROLL_CREDENTIALS_HINT}</p>
            {topErr}
            <div className="en-f">
              <label htmlFor="en-token">绑定令牌</label>
              <input id="en-token" type="password" required readOnly={busy} maxLength={200} autoComplete="off" value={enrollToken} onChange={(e) => setEnrollToken(e.target.value)} />
            </div>
            <div className="en-f">
              <label htmlFor="en-email">邮箱</label>
              <input id="en-email" type="email" name="username" required readOnly={busy} maxLength={200} autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="en-f">
              <label htmlFor="en-pw">初始密码</label>
              <div className="en-pw">
                <input ref={pwInput} id="en-pw" type={showPw ? 'text' : 'password'} name="password" required readOnly={busy} maxLength={200} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" className="en-link" aria-pressed={showPw} aria-controls="en-pw" aria-label={showPw ? '隐藏密码' : '显示密码'} onClick={() => setShowPw((v) => !v)}>{showPw ? '隐藏' : '显示'}</button>
              </div>
            </div>
            <button className="en-btn" type="submit" disabled={busy}>{busy ? '验证中…' : '继续'}</button>
            <p className="en-foot">已经绑定过？<a href={SIGNIN_HREF}>去登录</a></p>
          </form>
        )}

        {s.step === 2 && s.voided && (
          <div>
            <div className="en-err" role="alert">{ENROLL_VOID_TEXT}</div>
            <p className="en-lead">{ENROLL_VOID_HINT}</p>
            <button className="en-btn" type="button" onClick={restart}>{ENROLL_RESTART}</button>
            <p className="en-foot">{ENROLL_VOID_FOOT}</p>
          </div>
        )}

        {s.step === 2 && !s.voided && qr && secret && (
          <form onSubmit={confirm}>
            {keepHint}
            <p className="en-lead">用手机上的身份验证器 App 扫描下方二维码，然后输入 App 显示的 6 位验证码。</p>
            {topErr}
            <div className="en-qr">
              {/* eslint-disable-next-line @next/next/no-img-element -- 本地生成的 data URL，不需要图片优化 */}
              <img className="qr" src={qr} width={216} height={216} alt="绑定用二维码（本地生成）" />
              <div className="en-key">
                <details>
                  <summary>无法扫码？显示密钥</summary>
                  <p className="en-keytxt"><code aria-label="密钥">{groupSecret(secret)}</code></p>
                  <button className="en-btn ghost sm" type="button" onClick={() => copy(secret, '已复制密钥')}>复制密钥</button>
                  <p className="en-hint">手动添加时选择「基于时间」，账号名填你的邮箱。</p>
                </details>
              </div>
            </div>
            <div className="en-f">
              <label htmlFor="en-otp">6 位验证码</label>
              <input
                id="en-otp" className="en-otp" type="text" name="totp" inputMode="numeric" autoComplete="one-time-code" required
                value={code} aria-invalid={codeErr ? true : undefined}
                aria-describedby={codeErr ? 'en-otp-e en-otp-h' : 'en-otp-h'}
                onChange={(e) => setCode(normalizeCode(e.target.value))}
                onPaste={(e) => { e.preventDefault(); setCode(normalizeCode(e.clipboardData.getData('text'))); }}
              />
              {codeErr && <p ref={codeRef} tabIndex={-1} className="en-ferr" id="en-otp-e" role="alert">{errorText(codeErr)}</p>}
              <p className="en-hint" id="en-otp-h">每个验证码只能用一次。刚用过或刚报错，请等 App 换下一个码（约 30 秒）再输入。</p>
            </div>
            <button className="en-btn" type="submit" disabled={busy || codeLen !== 'ok'}>{busy ? '确认中…' : '确认绑定'}</button>
            <p className="en-foot">二维码只在本页显示，请勿截图分享。离开后，请等待本次绑定窗口结束，再输入令牌或重新打开绑定链接。</p>
          </form>
        )}

        {s.step === 3 && s.recoveryCodes && (
          <div>
            <p className="en-lead">两步验证已开启。无法使用验证器时，恢复码用于账号恢复。<b>这些码只显示这一次</b>，请保存到安全的地方。</p>
            <ol className="en-codes" aria-label="10 个恢复码">{s.recoveryCodes.map((c) => <li key={c}><code>{c}</code></li>)}</ol>
            <div className="en-row">
              <button className="en-btn ghost" type="button" onClick={() => copy(s.recoveryCodes!.join('\n'), '已复制全部恢复码')}>复制全部</button>
              <button className="en-btn ghost" type="button" onClick={download}>下载 .txt</button>
            </div>
            <label className="en-chk"><input type="checkbox" checked={s.saved} onChange={(e) => { const saved = e.target.checked; setS((p) => ({ ...p, saved })); }} /> 我已保存恢复码</label>
            <p className="en-wait" id="en-wait">
              <b>请等待下一个验证码（约 30 秒）再登录。</b>
              <span>刚才确认绑定用掉的验证码不能再用来登录，重复使用会登录失败并计入账号锁定次数。</span>
              {left > 0 && <span className="en-count">还需等待 {left} 秒。</span>}
            </p>
            <a className="en-btn" href={SIGNIN_HREF} aria-disabled={ready ? undefined : true} aria-describedby={ready ? 'en-wait' : 'en-wait en-go-h'} onClick={goSignin}>去登录</a>
            {!ready && <p className="en-hint en-center" id="en-go-h">{!s.saved ? '勾选「我已保存恢复码」后才能继续' : `${left} 秒后可以去登录`}</p>}
          </div>
        )}
      </div>
    </main>
  );
}
