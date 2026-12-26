'use client';
import Link from 'next/link';
import { INQUIRY_HISTORY } from '@/lib/navigation/routes';
import { useEffect, useRef, useState } from 'react';
import { adminApi, REVIEW_THRESHOLD, SOURCE_LABEL, STATUS_LABEL, type AdminUser, type InquiryDetail, type InquiryStatus } from '@/lib/admin/api';
import InquiryNotFound from './InquiryNotFound';
import MailThread from './mail/MailThread';
import { mailEnabled } from '@/lib/admin/mail/api';
import { MailOffNote, useMailGate } from './mail/MailGate';
import { showSendEntry } from '@/lib/admin/mail/gate';
import StatusBadge from './StatusBadge';
import { AnonTag, DeletedBody, AnonConflictNotice, anonymizedNotice, detailControls, isAnonConflict, isAnonymized, piiField, LockedStatus, statusConflictText } from './anonymized';
import { errorText, loginHref, fmtDate, productName } from './format';
import { commitAndReveal } from './reveal-error';
import AdminTime from './AdminTime';
import InquiryHistory from './InquiryHistory';

/** 去掉所有 HTML 标签，只显示纯文本 */
// 服务端存的是转义后的 HTML（换行为 <br>）：先还原换行、去标签，再解码实体，整体按纯文本显示
const plain = (html: string) => html.replace(/<br\s*\/?>/gi, '\n').replace(/<\/p>\s*<p[^>]*>/gi, '\n').replace(/<[^>]*>/g, '')
  .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#(\d+);/g, (_, n: string) => String.fromCharCode(Number(n))).replace(/&#39;|&apos;/g, "'").replace(/&amp;/g, '&');
const URL_RE = /(https?:\/\/[^\s<>"]+)/g;
/** 链接一律显示为完整纯文本网址、不可点击（PRD 第 9 节 / #85） */
function PlainText({ text }: { text: string }) {
  return <>{text.split(URL_RE).map((part, i) => (i % 2 ? <span key={i} className="adm-url">{part}</span> : part))}</>;
}
const LANG = { en: '英语', ru: '俄语' } as const;
const draftKey = (id: string) => `pj-admin-draft:${id}`;

/** role：当前登录账号的角色，由服务端页面从会话里读出后传入（#225） */
export default function InquiryDetailView({ id, role }: { id: string; role?: string }) {
  const [inq, setInq] = useState<InquiryDetail | null>();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [body, setBody] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string>();
  const errRef = useRef<HTMLParagraphElement>(null);
  const showErr = (code: string) => commitAndReveal(errRef, () => setErr(code));
  const [saved, setSaved] = useState(false);
  const [logoUrl, setLogoUrl] = useState<string>();
  const [logoErr, setLogoErr] = useState(false);
  // #74：服务端邮件开关（AdminShell 进入后台时 GET /api/admin/mail/config）。404 = 关闭 → 一开始就不显示任何发信入口
  const gate = useMailGate();
  const mailOff = gate.state === 'off';
  const canSend = showSendEntry(gate);
  /** 邮件开关打开时旧往来记录合并进 MailThread；关闭时仍在这里显示 */
  const threadMode = mailEnabled && !mailOff;
  // #331：回复、改状态、改分配之后让「操作历史」重新拉第一页（不轮询）
  const [historyKey, setHistoryKey] = useState(0);
  const refreshHistory = () => setHistoryKey((k) => k + 1);

  useEffect(() => {
    adminApi.getInquiry(id).then(setInq).catch((e) => showErr(String(e.message ?? e)));
    adminApi.listUsers().then(setUsers).catch(() => {});
    setBody(localStorage.getItem(draftKey(id)) ?? '');
  }, [id]);
  // Logo 预览走鉴权接口 GET /api/admin/uploads/:id（mock 模式下为示例图）
  useEffect(() => {
    if (!inq?.logoUploadId) return;
    let url: string | undefined; let live = true;
    adminApi.logoPreview(inq.logoUploadId).then((u) => { url = u; if (live) setLogoUrl(u); }).catch(() => live && setLogoErr(true));
    return () => { live = false; if (url?.startsWith('blob:')) URL.revokeObjectURL(url); };
  }, [inq?.logoUploadId]);

  // 改状态 409 anonymized（与回复同一个码）：提示「内容已删除，无法更改状态」并重新拉详情（随后渲染置灰的下拉框）
  const [statusErr, setStatusErr] = useState<string>();
  const changeStatus = async (status: InquiryStatus) => {
    setBusy(true); setErr(undefined); setStatusErr(undefined);
    try { await adminApi.updateInquiry(id, { status }); }
    catch (e) { const code = String((e as Error).message ?? e); const t = statusConflictText(code); if (t) setStatusErr(t); else showErr(code); }
    finally { try { setInq(await adminApi.getInquiry(id)); } catch { /* 保留原数据 */ } setBusy(false); refreshHistory(); }
  };
  /** history：操作完成后（成功或失败都）刷新操作历史第一页；加备注不进时间线，传 false */
  const run = async (fn: () => Promise<unknown>, history = true) => {
    setBusy(true); setErr(undefined);
    try { await fn(); setInq(await adminApi.getInquiry(id)); } catch (e) { showErr(String((e as Error).message ?? e)); } finally { setBusy(false); if (history) refreshHistory(); }
  };

  // #225：只有当前登录的 ADMIN 能改分配；SALES 看不到下拉框，只显示负责人名字（服务端改分配仍返回 403）
  // 早返回（loading / error / notfound）也用 M3-T21 命名域包一层，让 11 节视觉覆盖到这些状态；
  // 不改文案、role、ref 与业务分支，只加一个作用域 wrapper。
  if (inq === undefined) {
    return <div className="inq-state" data-testid="inq-state-scope">
      {err
        ? <p ref={errRef} tabIndex={-1} className="muted" role="alert">{errorText(err)} <Link href={INQUIRY_HISTORY}>返回列表</Link></p>
        : <p className="muted">加载中…</p>}
    </div>;
  }
  if (inq === null) return <div className="inq-state" data-testid="inq-state-scope"><InquiryNotFound /></div>;
  const c = inq.contact;
  const anon = isAnonymized(inq);
  // 已匿名化：回复区、分配下拉框直接隐藏（服务端另有 409 拦截）
  const ctl = detailControls(inq, role);
  const who: React.ReactNode = anon ? <AnonTag /> : c.name;
  const score = inq.trustScore;
  // 11 节：不使用 conic-gradient / 环形图 / 渐变；可信度用「数值 + 文字标签 + 原因列表」表达，
  // 数值、标签与 aria-label 一律保留，不因去环图而消失。
  const trustState = score < REVIEW_THRESHOLD ? 'review' : score < 70 ? 'warn' : 'ok';
  const sendAndFollow = () => run(async () => {
    await adminApi.reply(inq.id, { subject: `Re: ${inq.ref}`, body });
    if (inq.status === 'NEW') await adminApi.updateInquiry(inq.id, { status: 'FOLLOWING' });
    localStorage.removeItem(draftKey(inq.id)); setBody('');
  });

  return (
    <div className="inq-detail" data-testid="inq-detail-scope">
      <div className="adm-crumb"><Link href={INQUIRY_HISTORY}>询盘</Link> / {inq.ref}</div>
      <div className="adm-hd">
        <h1>{anon ? `询盘 ${inq.ref}` : c.company ?? c.name}</h1>
        <StatusBadge status={inq.status} />
        {!anon && score < REVIEW_THRESHOLD && <span className="badge REVIEW">待核实</span>}
        <span className="muted">{c.region} · <AdminTime iso={inq.createdAt} /></span>
        <span className="sp" />
        {ctl.statusEditable ? <label className="muted">状态：<select value={inq.status} disabled={busy} onChange={(e) => changeStatus(e.target.value as InquiryStatus)} aria-label="状态">
          {(Object.keys(STATUS_LABEL) as InquiryStatus[]).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </select></label> : <LockedStatus label={STATUS_LABEL[inq.status]} />}
        {ctl.showAssign ? (
          <label className="muted">负责人：<select value={inq.assignee?.id ?? ''} disabled={busy} onChange={(e) => run(() => adminApi.updateInquiry(inq.id, { assigneeId: e.target.value || null }))} aria-label="负责人">
            <option value="">未分配</option>
            {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select></label>
        ) : ctl.showAssigneeText ? <span className="muted" data-testid="assignee-text">负责人：{inq.assignee?.name ?? '未分配'}</span> : null}
        {ctl.showInvalidate && <button type="button" className="adm-btn sq" disabled={busy || inq.status === 'INVALID'}
          onClick={() => { if (confirm('确定标记为无效询盘？')) run(() => adminApi.updateInquiry(inq.id, { status: 'INVALID' })); }}>标记无效</button>}
      </div>
      {inq.anonymizedAt && <p data-testid="anon-notice" style={{ color: 'var(--ink-2)', margin: '0 0 12px' }}>{anonymizedNotice(inq.anonymizedAt, fmtDate)}</p>}
      {statusErr && <p data-testid="status-conflict" role="status" style={{ color: 'var(--ink-2)', margin: '0 0 12px' }}>{statusErr}</p>}
      {isAnonConflict(err) && <AnonConflictNotice />}
      {err && !isAnonConflict(err) && <p ref={errRef} tabIndex={-1} className="warn" role="alert">{errorText(err, '操作失败')}{err === 'unauthorized' && <> <a href={loginHref()}>去登录</a></>}</p>}

      <div className="adm-g2">
        <div>
          <section className="adm-sec">
            <h2>{threadMode ? '询盘留言' : <>往来记录 <span className="muted">{inq.messages.length + (inq.message ? 1 : 0)} 条</span></>}</h2>
            {inq.message && (
              <div className="adm-msg2 INBOUND"><div className="meta">客户 · {who} · <AdminTime iso={inq.createdAt} /></div>
                <div style={{ whiteSpace: 'pre-wrap' }}>{anon ? <DeletedBody /> : <PlainText text={inq.message} />}</div></div>)}
            {/* #74：开启邮件功能后，旧 InquiryMessage 由 8.3 接口以 source:"legacy" 合并进下面的 MailThread，这里不再重复显示 */}
            {!threadMode && inq.messages.map((m) => (
              <div key={m.id} className={`adm-msg2 ${m.direction}`}>
                <div className="meta">{m.direction === 'INBOUND' ? <>客户 · {who}</> : `我们${m.author ? ` · ${m.author}` : ''}`} · <AdminTime iso={m.createdAt} /> · {anon ? <AnonTag /> : m.subject}</div>
                <div style={{ whiteSpace: 'pre-wrap' }}>{anon ? <DeletedBody /> : <PlainText text={plain(m.bodyHtml)} />}</div>
              </div>))}
            {!inq.message && (threadMode || inq.messages.length === 0) && <EmptyNote />}
            {/* 附件区整体不显示：后端暂无附件接口（#85），有了再按扫描状态加回 */}
          </section>

          {mailOff && !anon && <MailOffNote />}
          {mailEnabled && canSend && <MailThread inquiryId={inq.id} recipient={anon ? '' : `${c.name} <${c.email}>`}
            onSendAccepted={inq.status === 'NEW' ? () => run(() => adminApi.updateInquiry(inq.id, { status: 'FOLLOWING' })) : refreshHistory}
            onAnonymized={() => { void adminApi.getInquiry(id).then(setInq).catch(() => {}); }} />}
          {ctl.showReply && !mailEnabled && canSend && <section className="adm-sec">
            <h2>回复客户 <span className="muted">将以{LANG[inq.locale]}发送</span></h2>
            <textarea rows={5} style={{ width: '100%' }} value={body} onChange={(e) => { setBody(e.target.value); setSaved(false); }} aria-label="回复内容"
              placeholder={inq.locale === 'ru' ? `Здравствуйте, ${c.name}!` : `Dear ${c.name.split(' ')[0]}, thank you for…`} />
            <div className="adm-row" style={{ marginTop: 8 }}>
              <select aria-label="插入模板" value="" onChange={(e) => { if (e.target.value) setBody((b) => b + e.target.value); }}>
                <option value="">插入模板 ▾</option>
                <option value={inq.locale === 'ru' ? 'Спасибо за запрос. Коммерческое предложение во вложении.\n' : 'Thanks for your inquiry. Please find our quotation attached.\n'}>报价单</option>
                <option value={inq.locale === 'ru' ? 'Уточните, пожалуйста, размеры и материал.\n' : 'Could you confirm the dimensions and material?\n'}>确认规格</option>
              </select>
              <button type="button" className="adm-btn sq" disabled title="附件上传接口待后端提供">📎 附件</button>
              <div className="adm-reply-actions">
              <button type="button" className="adm-btn sq" disabled={!body.trim()} onClick={() => { localStorage.setItem(draftKey(inq.id), body); setSaved(true); }}>{saved ? '草稿已保存' : '保存草稿'}</button>
              <button type="button" className="adm-btn primary sq" disabled={busy || !body.trim()} onClick={sendAndFollow}>
                {inq.status === 'NEW' ? '发送并改为“跟进中”' : '发送'}
              </button>
              </div>
            </div>
          </section>}

          <section className="adm-sec">
            <h2>内部备注 <span className="muted">{anon ? '只读' : '仅团队可见'}</span></h2>
            {anon && inq.notes.length === 0 && <EmptyNote />}
            {inq.notes.map((n) => <p key={n.id} style={{ margin: '0 0 8px' }}><b>{n.author}</b> <AdminTime iso={n.createdAt} className="muted" /><br />{anon ? <DeletedBody /> : n.body}</p>)}
            {!anon && <form onSubmit={(e) => { e.preventDefault(); if (note.trim()) run(async () => { await adminApi.addNote(inq.id, note.trim()); setNote(''); }, false); }}>
              <textarea rows={2} style={{ width: '100%' }} value={note} onChange={(e) => setNote(e.target.value)} placeholder="@同事 …" aria-label="内部备注" />
              <button className="adm-btn sq" disabled={busy || !note.trim()} style={{ marginTop: 6 }}>添加备注</button>
            </form>}
          </section>

          <InquiryHistory inquiryId={inq.id} refreshKey={historyKey} />
        </div>

        <aside>
          {ctl.showTrust && <section className="adm-sec inq-trust-card">
            <h2>可信度</h2>
            <div className="adm-row inq-trust-row" style={{ alignItems: 'flex-start', gap: 12 }}>
              <span className="inq-trust-score" data-testid="trust-score" data-state={trustState} aria-label={`可信度 ${score}`}>
                <b>{score}</b><small>/100</small>
              </span>
              <ul className="adm-chk inq-trust-reasons">
                {inq.trustReasons.map((r, i) => <li key={i} data-delta={r.delta >= 0 ? 'plus' : 'minus'}>{r.delta >= 0 ? '✓' : '−'} {r.label}</li>)}
              </ul>
            </div>
          </section>}
          <section className="adm-sec">
            <h2>客户信息</h2>
            <dl className="adm-kv">
              <dt>联系人</dt><dd>{piiField(inq, c.name)}</dd>
              <dt>邮箱</dt><dd>{piiField(inq, c.email)}</dd>
              {(anon || c.company) && (<><dt>公司</dt><dd>{piiField(inq, c.company)}</dd></>)}
              {(anon || c.phone) && (<><dt>电话</dt><dd>{piiField(inq, c.phone)}</dd></>)}
              <dt>国家</dt><dd>{c.region} · 回复用{LANG[inq.locale]}{!anon && inq.ipCountry && inq.ipCountry !== c.region ? <span className="warn">（IP 国家 {inq.ipCountry}）</span> : null}</dd>
              <dt>来源</dt><dd>{SOURCE_LABEL[inq.source]}{inq.attribution?.page && <> · <span className="adm-url">{inq.attribution.page}</span></>}</dd>
              {inq.attribution?.utm && (<><dt>关键词</dt><dd>{Object.entries(inq.attribution.utm).map(([k, v]) => `${k}=${v}`).join(' · ')}</dd></>)}
            </dl>
          </section>
          <section className="adm-sec">
            <h2>产品明细 <span className="muted">{inq.items.length} 项</span></h2>
            {inq.items.map((it, i) => (
              <div key={i} className="adm-prod">
                {inq.logoUploadId && i === 0 ? (logoUrl
                  // eslint-disable-next-line @next/next/no-img-element -- 鉴权接口返回的 blob，不走图片优化
                  ? <img className="adm-logo2" src={logoUrl} alt="客户 Logo" onError={() => { setLogoUrl(undefined); setLogoErr(true); }} />
                  : <span className="adm-logo2">{logoErr ? 'Logo 加载失败' : 'Logo…'}</span>) : null}
                <div>
                  <b>{productName(it.productSlug)} · {it.quantity?.toLocaleString('en-US') ?? '—'} pcs</b>
                  <div className="muted">{it.config && Object.keys(it.config).length ? Object.values(it.config).map(String).join(' · ') : <span className="adm-empty-note">{NO_SPECS_TEXT}</span>}{inq.logoUploadId && i === 0 ? ' · 附 Logo' : ''}</div>
                  {it.designId && <div className="muted">定制方案 <a className="adm-url" href={`/${inq.locale}/s/${it.designId}`} target="_blank" rel="noopener noreferrer">/{inq.locale}/s/{it.designId}</a></div>}
                </div>
              </div>))}
          </section>
        </aside>
      </div>
    </div>
  );
}

/** #291：空卡片 / 空字段统一显示灰色「暂无记录」 */
const EMPTY_TEXT = '暂无记录';
/** #74 UX：产品没填规格时显示「未填写规格」（同样灰色）；「暂无记录」只用于空列表 */
const NO_SPECS_TEXT = '未填写规格';
function EmptyNote() { return <p className="adm-empty-note" data-testid="empty-note">{EMPTY_TEXT}</p>; }
