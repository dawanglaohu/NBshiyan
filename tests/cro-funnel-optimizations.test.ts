import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createHmac, randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import ts from 'typescript';
import { scoreInquiry, shouldSendAutoReceipt, REVIEW_THRESHOLD } from '../src/lib/server/trust';
import { createOperatorWriteService, validVisitorNotificationEmail } from '../src/lib/server/chat/operator-write';
import {
  buildVisitorResumeUrl,
  createNotificationMailer,
  notificationMailConfig,
  renderVisitorReplyNotification,
} from '../src/lib/server/chat/notification-mailer';
import {
  CHAT_THREAD_STORAGE_KEY,
  IDLE_EXTERNAL_THREAD_SYNC,
  NEW_CHAT_THREAD_DRAFT_KEY,
  clearRetainedChatRetry,
  doesRetryMatchConversation,
  getRetryConversationId,
  isChatOfflineNow,
  parseChatBusinessHours,
  persistChatDraftForConversation,
  readStoredConversationId,
  resolveFloatingThreadChange,
  restoreChatDraftForConversation,
  retainChatRetryInDraft,
  shouldSyncResumeConversation,
  writeStoredConversationId,
  type ChatDraftSnapshot,
} from '../src/components/chat/chat-storage';
import { readPublicContactChannels } from '../src/components/inquiry/contact-channels';
import { lintText } from '../scripts/lint-ru-yo.mjs';

const en = JSON.parse(readFileSync('messages/en.json', 'utf8'));
const ru = JSON.parse(readFileSync('messages/ru.json', 'utf8'));
const NOW = new Date('2026-12-28T06:00:00.000Z');

// ---------------------------------------------------------------------------
// 1. 聊天客服回复访客邮件提醒（脱敏、恢复链接、幂等、失败隔离）
// ---------------------------------------------------------------------------
test('validVisitorNotificationEmail 仅放行单个干净地址，拒绝匿名/显示名/CRLF', () => {
  assert.equal(validVisitorNotificationEmail(' buyer@company.com '), 'buyer@company.com');
  for (const bad of [
    null,
    undefined,
    '',
    '[deleted]',
    'deleted+abc@invalid.invalid',
    'Alice <alice@example.com>',
    'a@example.com, b@example.com',
    'a@example.com\r\nBcc: evil@example.com',
  ]) {
    assert.equal(validVisitorNotificationEmail(bad), null, String(bad));
  }
});

test('访客回复提醒邮件：生成安全恢复链接、双语合规且绝不含正文/token', () => {
  const cid = randomUUID();
  const enUrl = buildVisitorResumeUrl('https://geiom.com', cid, 'en');
  assert.equal(enUrl.origin, 'https://geiom.com');
  assert.equal(enUrl.pathname, '/en/contact');
  assert.equal(enUrl.searchParams.get('chat'), 'resume');
  assert.equal(enUrl.searchParams.get('conversation'), cid);

  const enMail = renderVisitorReplyNotification({ conversationId: cid, locale: 'en', receivedAt: NOW }, 'https://geiom.com');
  assert.match(enMail.subject, /replied to your chat/i);
  assert.ok(enMail.text.includes(enUrl.href));

  const ruMail = renderVisitorReplyNotification({ conversationId: cid, locale: 'ru', receivedAt: NOW }, 'https://geiom.com');
  assert.match(ruMail.subject, /ответил на ваше сообщение/i);
  assert.ok(ruMail.text.includes(`https://geiom.com/ru/contact?chat=resume&conversation=${cid}`));
  assert.deepEqual(lintText(`${ruMail.subject}\n${ruMail.text}`, 'chat-visitor-mail'), []);
  assert.doesNotMatch(ruMail.text, /(?<![\w-])email\b/);
});

test('createNotificationMailer 支持向访客发送提醒，非法地址返回 CHAT_LOCAL_INVALID 且不触碰 SMTP', async () => {
  const cfg = notificationMailConfig({
    SMTP_HOST: 'smtp.example.test',
    SMTP_PORT: '587',
    SMTP_USER: 'u',
    SMTP_PASS: 'p',
    MAIL_FROM: 'PackJoyU <no-reply@geiom.com>',
    NEXT_PUBLIC_SITE_URL: 'https://geiom.com',
    CHAT_NOTIFICATION_TO: 'ops@geiom.com',
    CONTACT_EMAIL: 'sales@geiom.com',
  });
  assert.ok(cfg);
  const sent: Array<Record<string, unknown>> = [];
  const mailer = createNotificationMailer(cfg, {
    createTransport: () => ({
      async sendMail(mail) {
        sent.push(mail as Record<string, unknown>);
      },
    }),
  });
  const cid = randomUUID();
  const ok = await mailer.send({
    stableMessageId: 'msg-1@chat.packjoyu',
    conversationId: cid,
    locale: 'ru',
    receivedAt: NOW,
    recipient: 'visitor',
    visitorEmail: 'buyer@yandex.ru',
  }, new AbortController().signal);
  assert.deepEqual(ok, { kind: 'sent' });
  assert.equal(sent.length, 1);
  assert.equal(sent[0].to, 'buyer@yandex.ru');
  assert.equal(sent[0].replyTo, 'sales@geiom.com');
  assert.equal(sent[0].messageId, 'msg-1@chat.packjoyu');
  assert.match(String(sent[0].text), new RegExp(`/ru/contact\\?chat=resume&conversation=${cid}`));

  const bad = await mailer.send({
    stableMessageId: 'msg-2@chat.packjoyu',
    conversationId: cid,
    locale: 'en',
    receivedAt: NOW,
    recipient: 'visitor',
    visitorEmail: 'deleted+123@invalid.invalid',
  }, new AbortController().signal);
  assert.deepEqual(bad, { kind: 'failed', code: 'CHAT_LOCAL_INVALID' });
  assert.equal(sent.length, 1);
});

test('operator-write：有访客邮箱时入队提醒；无邮箱/重放不入队；入队失败绝不影响消息落库与返回', async () => {
  const userId = randomUUID();
  const deviceId = randomUUID();
  const conversationId = randomUUID();
  const clientMessageId = randomUUID();
  const future = new Date(NOW.getTime() + 60 * 60_000);
  const retainUntil = new Date(NOW.getTime() + 90 * 86_400_000);
  const operator = {
    user: { id: userId, role: 'SALES' as const, sessionVersion: 1 },
    device: { id: deviceId },
  } as Parameters<ReturnType<typeof createOperatorWriteService>['reply']>[0];

  const secret = Buffer.alloc(32, 7);
  const replyHashKey = createHmac('sha256', secret).update('chat:operator-reply:v1').digest();
  const expectedPayloadHash = createHmac('sha256', replyHashKey)
    .update(JSON.stringify([conversationId, userId, clientMessageId, 'Hello buyer']))
    .digest('hex');

  function makeFakeDb(opts: { email: string | null; duplicate?: boolean }) {
    let seq = 1;
    const saved = {
      id: randomUUID(),
      conversationId,
      seq: 2,
      sender: 'OPERATOR' as const,
      authorId: userId,
      clientMessageId,
      payloadHash: expectedPayloadHash,
      bodyText: 'Hello buyer',
      createdAt: NOW,
    };
    const tx = {
      $queryRaw: async (strings: TemplateStringsArray) => {
        const sql = strings.join(' ');
        if (sql.includes('set_config')) return [{ statement_budget: '4000', lock_budget: '4000' }];
        if (sql.includes('FROM "User"')) {
          return [{ id: userId, role: 'SALES', disabled: false, lockedUntil: null, sessionVersion: 1, totpEnabled: true }];
        }
        if (sql.includes('FROM "AdminDeviceSession"')) {
          return [{ id: deviceId, userId, sessionVersion: 1, remembered: false, createdAt: NOW, lastActivityAt: NOW, absoluteExpiresAt: null, hardExpiresAt: future, revokedAt: null }];
        }
        if (sql.includes('FROM "ChatConversation"')) {
          return [{ status: 'OPEN', version: 1, anonymizedAt: null, retainUntil, email: opts.email }];
        }
        if (sql.includes('FROM "ChatMessage"')) {
          return opts.duplicate ? [saved] : [];
        }
        if (sql.includes('UPDATE "ChatConversation"')) {
          seq += 1;
          return [{ lastSeq: seq }];
        }
        return [];
      },
      $executeRaw: async () => 1,
    };
    return {
      saved,
      db: {
        $transaction: async <T>(work: (client: unknown) => Promise<T>) => work(tx),
      } as never,
    };
  }

  // 1) 有访客邮箱且非重放 → 入队 1 次
  const enqueued: Array<{ conversationId: string; messageId: string }> = [];
  const f1 = makeFakeDb({ email: 'buyer@example.com' });
  const svc1 = createOperatorWriteService({
    db: f1.db,
    clock: () => NOW,
    replyHashSecret: secret,
    enqueueVisitorNotification: async (input) => { enqueued.push({ conversationId: input.conversationId, messageId: input.messageId }); },
  });
  const r1 = await svc1.reply(operator, conversationId, { clientMessageId, bodyText: 'Hello buyer' });
  assert.equal(r1.duplicate, false);
  assert.equal(enqueued.length, 1);
  assert.equal(enqueued[0].conversationId, conversationId);
  assert.equal(enqueued[0].messageId, r1.message.id);

  // 2) 幂等重放（duplicate: true）→ 不重复入队
  const enqueuedDup: unknown[] = [];
  const fDup = makeFakeDb({ email: 'buyer@example.com', duplicate: true });
  const svcDup = createOperatorWriteService({
    db: fDup.db,
    clock: () => NOW,
    replyHashSecret: secret,
    enqueueVisitorNotification: async (input) => { enqueuedDup.push(input); },
  });
  const rDup = await svcDup.reply(operator, conversationId, { clientMessageId, bodyText: 'Hello buyer' });
  assert.equal(rDup.duplicate, true);
  assert.equal(enqueuedDup.length, 0);

  // 3) 无邮箱 → 不入队
  const enqueued2: unknown[] = [];
  const f2 = makeFakeDb({ email: null });
  const svc2 = createOperatorWriteService({
    db: f2.db,
    clock: () => NOW,
    replyHashSecret: secret,
    enqueueVisitorNotification: async (input) => { enqueued2.push(input); },
  });
  await svc2.reply(operator, conversationId, { clientMessageId, bodyText: 'Hello buyer' });
  assert.equal(enqueued2.length, 0);

  // 3) 入队抛错 → 消息落库与返回不受任何影响，日志不泄露邮箱
  const f3 = makeFakeDb({ email: 'secret-buyer@example.com' });
  const origError = console.error;
  const logged: string[] = [];
  console.error = (...args: unknown[]) => { logged.push(args.map(String).join(' ')); };
  try {
    const svc3 = createOperatorWriteService({
      db: f3.db,
      clock: () => NOW,
      replyHashSecret: secret,
      enqueueVisitorNotification: async () => { throw new Error('db connection dropped for secret-buyer@example.com'); },
    });
    const r3 = await svc3.reply(operator, conversationId, { clientMessageId, bodyText: 'Hello buyer' });
    assert.equal(r3.message.bodyText, 'Hello buyer');
    assert.equal(r3.duplicate, false);
    assert.equal(logged.length, 1);
    assert.equal(logged[0].includes('secret-buyer@example.com'), false);
  } finally {
    console.error = origError;
  }
});

// ---------------------------------------------------------------------------
// 2. 聊天会话共享存储与工作时段离线判定
// ---------------------------------------------------------------------------
test('chat-storage：共享 localStorage["pj-chat-conversation"] 读写与安全校验', () => {
  const map = new Map<string, string>();
  const store = {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => { map.set(k, v); },
    removeItem: (k: string) => { map.delete(k); },
  };
  const id = randomUUID();
  assert.equal(readStoredConversationId(store), null);
  writeStoredConversationId('bad id/with spaces!', null, store);
  assert.equal(map.has(CHAT_THREAD_STORAGE_KEY), false);
  writeStoredConversationId(id, null, store);
  assert.equal(readStoredConversationId(store), id);
  // previous 不匹配时不误删新会话
  writeStoredConversationId(null, randomUUID(), store);
  assert.equal(readStoredConversationId(store), id);
  writeStoredConversationId(null, id, store);
  assert.equal(readStoredConversationId(store), null);
});

test('chat-storage：工作时段解析与离线判断（未配置时绝不虚构离线）', () => {
  assert.equal(isChatOfflineNow(NOW, { navigatorOffline: false, forceOffline: '', businessHours: '' }), false);
  assert.equal(isChatOfflineNow(NOW, { navigatorOffline: true }), true);
  assert.equal(isChatOfflineNow(NOW, { navigatorOffline: false, forceOffline: '1' }), true);

  assert.ok(parseChatBusinessHours('UTC+8 09:00-18:00 Mon-Fri'));
  assert.equal(parseChatBusinessHours('invalid-spec'), null);
  // 2026-12-28 是周一：02:00 UTC = 10:00 UTC+8（工作时间内）
  assert.equal(isChatOfflineNow(new Date('2026-12-28T02:00:00Z'), { navigatorOffline: false, businessHours: 'UTC+8 09:00-18:00 Mon-Fri' }), false);
  // 12:00 UTC = 20:00 UTC+8（下班后）
  assert.equal(isChatOfflineNow(new Date('2026-12-28T12:00:00Z'), { navigatorOffline: false, businessHours: 'UTC+8 09:00-18:00 Mon-Fri' }), true);
  // 2026-12-27 是周日：02:00 UTC = 周日 10:00 UTC+8（周末离线）
  assert.equal(isChatOfflineNow(new Date('2026-12-27T02:00:00Z'), { navigatorOffline: false, businessHours: 'UTC+8 09:00-18:00 Mon-Fri' }), true);
});

// ---------------------------------------------------------------------------
// 3. 询盘风控防误杀（trust.ts + inquiries/route.ts）
// ---------------------------------------------------------------------------
test('trust.ts：免费邮箱+VPN跨区 IP 或正文 1 个正常 HTTPS 链接保留后台风险标记，但放行基础确认回执', () => {
  // 场景 A：俄区买家使用 mail.ru + VPN(NL)
  const vpnBuyer = scoreInquiry({
    email: 'ivan@mail.ru',
    region: 'RU',
    ipCountry: 'NL',
    name: 'Ivan',
    message: 'Need 2,000 rigid gift boxes.',
  });
  assert.ok(vpnBuyer.reasons.includes('free_mail'));
  assert.ok(vpnBuyer.reasons.includes('ip_region_mismatch'));
  assert.ok(vpnBuyer.score < REVIEW_THRESHOLD);
  assert.equal(vpnBuyer.allowAutoReceipt, true);

  // 场景 B：正文含 1 个正常 HTTPS 图纸/官网链接
  const singleLinkBuyer = scoreInquiry({
    email: 'anna@gmail.com',
    region: 'DE',
    ipCountry: 'US',
    name: 'Anna',
    message: 'Here is our dieline PDF on Google Drive: https://drive.google.com/file/d/12345/view',
  });
  assert.ok(singleLinkBuyer.reasons.includes('has_link'));
  assert.equal(singleLinkBuyer.reasons.includes('multi_link'), false);
  assert.equal(singleLinkBuyer.reasons.includes('non_https_link'), false);
  assert.ok(singleLinkBuyer.score < REVIEW_THRESHOLD);
  assert.equal(singleLinkBuyer.allowAutoReceipt, true);

  // 场景 C：正文里写了自己的邮箱地址（含句尾标点）不被误判为链接
  const withEmail = scoreInquiry({
    email: 'buyer@brand.de',
    company: 'Brand GmbH',
    region: 'DE',
    ipCountry: 'DE',
    message: 'Please CC procurement@brand.de or sales.team+rfq@sub.brand.co.uk.',
  });
  assert.equal(withEmail.reasons.includes('has_link'), false);
  assert.equal(withEmail.allowAutoReceipt, true);
});

test('trust.ts：多链接、非 HTTPS 链接、联系字段含链接、垃圾关键词仍拦截自动确认回执', () => {
  const multi = scoreInquiry({
    email: 'buyer@brand.com',
    company: 'Brand',
    region: 'US',
    ipCountry: 'US',
    message: 'See https://a.example.com and https://b.example.com',
  });
  assert.ok(multi.reasons.includes('multi_link'));
  assert.equal(multi.allowAutoReceipt, false);

  const httpLink = scoreInquiry({
    email: 'buyer@brand.com',
    region: 'US',
    message: 'Check http://cheap-deals.example.com',
  });
  assert.ok(httpLink.reasons.includes('non_https_link'));
  assert.equal(httpLink.allowAutoReceipt, false);

  const bareDomain = scoreInquiry({
    email: 'buyer@brand.com',
    region: 'US',
    message: 'Visit best-promo.xyz for offers',
  });
  assert.ok(bareDomain.reasons.includes('non_https_link'));
  assert.equal(bareDomain.allowAutoReceipt, false);

  const contactLink = scoreInquiry({
    email: 'buyer@brand.com',
    name: 'Visit spam.com',
    region: 'US',
    message: 'Hello',
  });
  assert.ok(contactLink.reasons.includes('contact_link'));
  assert.equal(contactLink.allowAutoReceipt, false);

  const spam = scoreInquiry({
    email: 'buyer@brand.com',
    company: 'Agency',
    region: 'US',
    ipCountry: 'US',
    message: 'We offer top SEO service and backlink packages for your site.',
  });
  assert.ok(spam.reasons.includes('spam_hints'));
  assert.equal(spam.allowAutoReceipt, false);
  assert.equal(shouldSendAutoReceipt(['spam_hints']), false);

  // 安全回归：带 userinfo(@) 的钓鱼链接绝不能被 stripEmails 当成普通邮箱剥离绕过
  const httpsUserinfo = scoreInquiry({
    email: 'buyer@brand.com',
    company: 'Brand GmbH',
    region: 'DE',
    ipCountry: 'DE',
    message: 'See https://packjoyu.com@evil.com/phish',
  });
  assert.ok(httpsUserinfo.reasons.includes('has_link'));
  assert.ok(httpsUserinfo.reasons.includes('non_https_link'));
  assert.ok(httpsUserinfo.score < REVIEW_THRESHOLD);
  assert.equal(httpsUserinfo.allowAutoReceipt, false);

  const httpUserinfo = scoreInquiry({
    email: 'buyer@brand.com',
    company: 'Brand GmbH',
    region: 'DE',
    ipCountry: 'DE',
    message: 'See http://user:pass@evil.com/phish',
  });
  assert.ok(httpUserinfo.reasons.includes('has_link'));
  assert.ok(httpUserinfo.reasons.includes('non_https_link'));
  assert.ok(httpUserinfo.score < REVIEW_THRESHOLD);
  assert.equal(httpUserinfo.allowAutoReceipt, false);

  const contactUserinfo = scoreInquiry({
    email: 'buyer@brand.com',
    company: 'Brand GmbH',
    name: 'https://user@evil.com/x',
    region: 'DE',
    ipCountry: 'DE',
    message: 'Hello',
  });
  assert.ok(contactUserinfo.reasons.includes('has_link'));
  assert.ok(contactUserinfo.reasons.includes('contact_link'));
  assert.ok(contactUserinfo.score < REVIEW_THRESHOLD);
  assert.equal(contactUserinfo.allowAutoReceipt, false);
});

// ---------------------------------------------------------------------------
// 4. 公开 B2B 直连通道安全解析（未配置时不显示假号）
// ---------------------------------------------------------------------------
test('contact-channels：未配置返回空数组，非法/注入值过滤，合法值生成安全链接', () => {
  assert.deepEqual(readPublicContactChannels({}), []);
  assert.deepEqual(readPublicContactChannels({
    NEXT_PUBLIC_CONTACT_EMAIL: 'javascript:alert(1)',
    NEXT_PUBLIC_CONTACT_WHATSAPP: '123',
    NEXT_PUBLIC_CONTACT_TELEGRAM: 'https://evil.example/packjoyu',
  }), []);

  const channels = readPublicContactChannels({
    NEXT_PUBLIC_CONTACT_EMAIL: 'sales@geiom.com',
    NEXT_PUBLIC_CONTACT_WHATSAPP: '+86 138 0000 1234',
    NEXT_PUBLIC_CONTACT_TELEGRAM: '@packjoyu_b2b',
  });
  assert.deepEqual(channels, [
    { kind: 'email', href: 'mailto:sales@geiom.com', display: 'sales@geiom.com' },
    { kind: 'whatsapp', href: 'https://wa.me/8613800001234', display: '+86 138 0000 1234' },
    { kind: 'telegram', href: 'https://t.me/packjoyu_b2b', display: '@packjoyu_b2b' },
  ]);

  // Codex P2 回归：api.whatsapp.com/send?phone=... 必须优先读取 phone 查询参数，不被非空 pathname("send") 覆盖
  assert.deepEqual(
    readPublicContactChannels({ NEXT_PUBLIC_CONTACT_WHATSAPP: 'https://api.whatsapp.com/send?phone=8613800001234' }),
    [{ kind: 'whatsapp', href: 'https://wa.me/8613800001234', display: '+8613800001234' }],
  );
  assert.deepEqual(
    readPublicContactChannels({ NEXT_PUBLIC_CONTACT_WHATSAPP: 'https://api.whatsapp.com/send/?phone=%2B86%20138-0000-1234&text=hello' }),
    [{ kind: 'whatsapp', href: 'https://wa.me/8613800001234', display: '+8613800001234' }],
  );
  assert.deepEqual(
    readPublicContactChannels({ NEXT_PUBLIC_CONTACT_WHATSAPP: 'https://wa.me/8613800001234' }),
    [{ kind: 'whatsapp', href: 'https://wa.me/8613800001234', display: '+8613800001234' }],
  );
  assert.deepEqual(
    readPublicContactChannels({ NEXT_PUBLIC_CONTACT_WHATSAPP: 'https://api.whatsapp.com/send' }),
    [],
  );
});

// ---------------------------------------------------------------------------
// 5. 页面/组件接线与双语 CRO 文案要求校验
// ---------------------------------------------------------------------------
test('页面与组件接线：11 品类对齐、Turnstile 10s 降级、报价双按钮、页脚并列 CTA、联系页侧栏与聊天会话统一', () => {
  const productsPage = readFileSync('src/app/[locale]/products/page.tsx', 'utf8');
  assert.match(productsPage, /from '@\/data\/categories'/);
  assert.doesNotMatch(productsPage, /from '@\/data\/products'/);

  const wizard = readFileSync('src/components/inquiry/InquiryWizard.tsx', 'utf8');
  assert.match(wizard, /from '@\/data\/categories'/);
  assert.match(wizard, /TURNSTILE_TIMEOUT_MS = 10_000/);
  assert.match(wizard, /data-testid="turnstile-fallback"/);
  assert.match(wizard, /k: '500', v: 500/);

  const fab = readFileSync('src/components/quote/FloatingActions.tsx', 'utf8');
  assert.match(fab, /href="\/contact\?from=quote"/);
  assert.match(fab, /data-testid="quote-email-cta"/);
  assert.match(fab, /testId="quote-chat-cta"/);

  const footer = readFileSync('src/components/layout/SiteFooter.tsx', 'utf8');
  assert.match(footer, /<ChatButton className="btn sm">/);
  assert.match(footer, /data-testid="footer-email-quote"/);

  const contact = readFileSync('src/app/[locale]/contact/page.tsx', 'utf8');
  assert.match(contact, /data-testid="contact-trust-sidebar"/);
  assert.match(contact, /readPublicContactChannels\(\)/);
  assert.match(contact, /data-testid="contact-capabilities"/);
  assert.match(contact, /data-testid="contact-process"/);

  const productChat = readFileSync('src/components/chat/ProductChatEntry.tsx', 'utf8');
  assert.match(productChat, /writeStoredConversationId/);
  assert.match(productChat, /dispatchChatThreadSync/);

  const contactChat = readFileSync('src/components/chat/ContactChatEntry.tsx', 'utf8');
  assert.match(contactChat, /CHAT_THREAD_SYNC_EVENT/);
  assert.match(contactChat, /params\.get\('chat'\) !== 'resume'/);

  const route = readFileSync('src/app/api/inquiries/route.ts', 'utf8');
  assert.match(route, /trust\.allowAutoReceipt/);
});

test('双语 CRO 文案：contact meta description 长度 70–160，俄语定位与行业用词修正', () => {
  assert.ok(en.Contact.metaDescription.length >= 70 && en.Contact.metaDescription.length <= 160, `en contact desc len=${en.Contact.metaDescription.length}`);
  assert.ok(ru.Contact.metaDescription.length >= 70 && ru.Contact.metaDescription.length <= 160, `ru contact desc len=${ru.Contact.metaDescription.length}`);
  assert.ok(ru.Meta.description.includes('производит и поставляет'));
  assert.equal(ru.Meta.description.includes('подбирает и поставляет'), false);
  assert.equal(ru.Products.names['color-boxes'], 'Картонные коробки с печатью');
  assert.ok(ru.Products.specs['paper-cups'][0].includes('4–22 oz (120–650 мл)'));
});

// ---------------------------------------------------------------------------
// 6. 回归测试：notification-repo 变异测试孤立转译加载 + 悬浮球会话切换与防覆盖
// ---------------------------------------------------------------------------
test('notification-repo 孤立转译到临时目录加载无 MODULE_NOT_FOUND（与 chat-notification-worker.db.test 一致）', () => {
  const req = createRequire(import.meta.url);
  const source = readFileSync(path.resolve('src/lib/server/chat/notification-repo.ts'), 'utf8');
  const rewritten = source
    .replace("'@prisma/client'", JSON.stringify(req.resolve('@prisma/client')))
    .replace("'../jobs/registry'", JSON.stringify(path.resolve('src/lib/server/jobs/registry.ts')))
    .replace("'./notification-policy'", JSON.stringify(path.resolve('src/lib/server/chat/notification-policy.ts')));
  const root = mkdtempSync(path.join(os.tmpdir(), 'nbshiyan-repo-iso-'));
  try {
    const out = ts.transpileModule(rewritten, {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    const cjsFile = path.join(root, 'notification-repo.cjs');
    writeFileSync(cjsFile, out);
    const mod = req(cjsFile) as { createNotificationRepo?: unknown };
    assert.equal(typeof mod.createNotificationRepo, 'function');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('chat-storage：悬浮容器已持有对话 A 时可安全切换至外部同步的新会话 B，且防止旧会话 A 覆盖 B', () => {
  const convA = randomUUID();
  const convB = randomUUID();
  const convC = randomUUID();

  // 1) 已持有对话 A 且 phase=ready，外部同步新对话 B → 必须触发切换
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convB,
      ignoredResumeId: null,
      currentConversationId: convA,
      inFlightResumeId: null,
      phase: 'ready',
    }),
    true,
  );

  // 2) 已经在对话 B 或正在拉取对话 B → 不重复触发（避免死循环与重复请求）
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convB,
      ignoredResumeId: null,
      currentConversationId: convB,
      inFlightResumeId: null,
      phase: 'ready',
    }),
    false,
  );
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convB,
      ignoredResumeId: null,
      currentConversationId: convA,
      inFlightResumeId: convB,
      phase: 'checking',
    }),
    false,
  );

  // 3) 正在拉取 B 时又切到 C → 立即触发切换以中止旧请求防竞态
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convC,
      ignoredResumeId: null,
      currentConversationId: convA,
      inFlightResumeId: convB,
      phase: 'checking',
    }),
    true,
  );

  // 4) 已忽略的目标会话、空目标或 idle（由常规 check 接管）→ false
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convB,
      ignoredResumeId: convB,
      currentConversationId: convA,
      inFlightResumeId: null,
      phase: 'ready',
    }),
    false,
  );
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: null,
      ignoredResumeId: null,
      currentConversationId: convA,
      inFlightResumeId: null,
      phase: 'ready',
    }),
    false,
  );
  assert.equal(
    shouldSyncResumeConversation({
      resumeConversationId: convB,
      ignoredResumeId: null,
      currentConversationId: null,
      inFlightResumeId: null,
      phase: 'idle',
    }),
    false,
  );

  // 5) 防止切换完成前旧会话 A 反向覆盖共享存储中的 B
  const pendingToB = { active: true, expectedId: convB, staleId: convA };
  const staleReport = resolveFloatingThreadChange({ incomingId: convA, pendingSync: pendingToB });
  assert.equal(staleReport.ignore, true);
  assert.deepEqual(staleReport.nextPendingSync, pendingToB);

  // 新会话 B 接管后放行并清理 pending 状态
  const syncedB = resolveFloatingThreadChange({ incomingId: convB, pendingSync: pendingToB });
  assert.equal(syncedB.ignore, false);
  assert.deepEqual(syncedB.nextPendingSync, IDLE_EXTERNAL_THREAD_SYNC);

  // 外部清空为 null 期间，旧会话 A 的陈旧上报同样被忽略
  const pendingToNull = { active: true, expectedId: null, staleId: convA };
  assert.equal(resolveFloatingThreadChange({ incomingId: convA, pendingSync: pendingToNull }).ignore, true);
  assert.equal(resolveFloatingThreadChange({ incomingId: null, pendingSync: pendingToNull }).ignore, false);

  // 用户在悬浮球新建全新会话 C 时放行
  const freshC = resolveFloatingThreadChange({ incomingId: convC, pendingSync: pendingToB });
  assert.equal(freshC.ignore, false);
  assert.deepEqual(freshC.nextPendingSync, IDLE_EXTERNAL_THREAD_SYNC);

  // 6) 组件源码接线校验
  const chatContainer = readFileSync('src/components/chat/ChatContainer.tsx', 'utf8');
  assert.match(chatContainer, /shouldSyncResumeConversation/);
  assert.match(chatContainer, /replace:\s*isSwitchingConversation/);
  assert.doesNotMatch(chatContainer, /&& !threadRef\.current\.conversation\s*\n\s*&& phase === 'ready'/);

  const contactChat = readFileSync('src/components/chat/ContactChatEntry.tsx', 'utf8');
  assert.match(contactChat, /resolveFloatingThreadChange/);
  // 未打开全局悬浮窗或产品卡聊天打开时，绝不因 resumeId 在后台挂载第二份 ChatContainer DOM
  assert.doesNotMatch(contactChat, /\(open \|\| focusRequest > 0 \|\| resumeId\)/);
  assert.match(contactChat, /available && !productOpen && \(open \|\| floatingActive\)/);
  assert.match(contactChat, /draftRef=\{draftRef\}/);

  // 既有无障碍标签与确认回执契约保持兼容，跨时区提示放进 emailDescription
  assert.equal(en.Chat.emailLabel, 'Email (optional)');
  assert.ok(en.Chat.emailDescription.toLowerCase().includes('email reminder'));
  assert.equal(en.Chat.receivedAwaitingHandling, 'Received, awaiting human handling');
  assert.equal(ru.Chat.emailLabel, 'Эл. почта (необязательно)');
  assert.equal(ru.Chat.receivedAwaitingHandling, 'Получено, ожидает обработки специалистом');
});

test('chat-storage：悬浮会话 A 失败保留 retry → 切产品卡新建 B → 重开悬浮面板显示 B 时绝不把 A 的 retry 挂在 B 上错发，且保留 A 原载荷供切回安全恢复', () => {
  const convA = randomUUID();
  const convB = randomUUID();
  const clientConvA = randomUUID();
  const clientMsgA = randomUUID();
  const clientConvB = randomUUID();
  const clientMsgB = randomUUID();
  const retryPayloadA = {
    conversationId: convA,
    clientMessageId: clientMsgA,
    locale: 'en' as const,
    bodyText: 'Follow-up intended strictly for conversation A',
  };

  assert.equal(getRetryConversationId(retryPayloadA), convA);
  assert.equal(doesRetryMatchConversation(retryPayloadA, convA), true);
  assert.equal(doesRetryMatchConversation(retryPayloadA, convB), false);
  assert.equal(doesRetryMatchConversation(retryPayloadA, null), false);

  // 1) 悬浮会话 A 发送失败留下未确认 retry，随后打开产品卡卸载悬浮容器（draftRef 保留在 ContactChatEntry）
  const draftAfterAFailure = persistChatDraftForConversation(null, {
    conversationId: convA,
    email: '',
    bodyText: retryPayloadA.bodyText,
    clientConversationId: clientConvA,
    clientMessageId: clientMsgA,
    pendingRetry: retryPayloadA,
    retryNotice: 'unconfirmed',
    submitError: 'Awaiting confirmation',
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(draftAfterAFailure.pendingRetry, retryPayloadA);
  assert.equal(draftAfterAFailure.retainedRetries?.[convA]?.pendingRetry, retryPayloadA);

  // 2) 产品卡创建会话 B 后，重开悬浮面板（persistedThread=null, resumeConversationId=convB）
  //    B 视图绝对不得恢复 A 的 pendingRetry、报错条或锁定草稿
  const restoredForB = restoreChatDraftForConversation(draftAfterAFailure, convB);
  assert.equal(restoredForB.pendingRetry, null);
  assert.equal(restoredForB.retryNotice, null);
  assert.equal(restoredForB.submitError, null);
  assert.equal(restoredForB.bodyText, '');

  // 3) 悬浮面板在 B 视图中渲染与输入普通草稿时，不得破坏保留在 retainedRetries 中的 A 原载荷
  const draftWhileViewingB = persistChatDraftForConversation(draftAfterAFailure, {
    conversationId: convB,
    email: '',
    bodyText: 'New message for conversation B',
    clientConversationId: clientConvB,
    clientMessageId: clientMsgB,
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(draftWhileViewingB.conversationId, convB);
  assert.equal(draftWhileViewingB.pendingRetry, null);
  assert.deepEqual(draftWhileViewingB.retainedRetries?.[convA]?.pendingRetry, retryPayloadA);

  // 4) 若 B 视图发送成功并清理 B 自身，依然不影响 A 的保留载荷；随后切回 A 时可完整无损恢复 A 原载荷安全幂等重试
  const draftAfterBSent = clearRetainedChatRetry(draftWhileViewingB, convB);
  const restoredForA = restoreChatDraftForConversation(draftAfterBSent, convA);
  assert.deepEqual(restoredForA.pendingRetry, retryPayloadA);
  assert.equal(restoredForA.bodyText, retryPayloadA.bodyText);
  assert.equal(restoredForA.clientMessageId, clientMsgA);
  assert.equal(restoredForA.retryNotice, 'unconfirmed');
  assert.equal(restoredForA.submitError, 'Awaiting confirmation');

  // 5) 切回 A 后重试成功，清除 A 的保留记录
  const draftAfterARetried = clearRetainedChatRetry(draftAfterBSent, convA);
  assert.equal(restoreChatDraftForConversation(draftAfterARetried, convA).pendingRetry, null);
  assert.equal(draftAfterARetried?.retainedRetries, undefined);

  // 6) 兼容旧形态未归档顶层 pendingRetry（无 retainedRetries）：对 B 仍严格拦截，且落盘时自动保护性归档到 A
  const legacyTopLevelOnly: ChatDraftSnapshot = {
    conversationId: convA,
    email: '',
    bodyText: retryPayloadA.bodyText,
    clientConversationId: clientConvA,
    clientMessageId: clientMsgA,
    pendingRetry: retryPayloadA,
    retryNotice: 'unconfirmed',
    submitError: 'Awaiting confirmation',
  };
  assert.equal(restoreChatDraftForConversation(legacyTopLevelOnly, convB).pendingRetry, null);
  assert.deepEqual(restoreChatDraftForConversation(legacyTopLevelOnly, convA).pendingRetry, retryPayloadA);
  const migratedWhenViewingB = persistChatDraftForConversation(legacyTopLevelOnly, {
    conversationId: convB,
    email: '',
    bodyText: '',
    clientConversationId: clientConvB,
    clientMessageId: clientMsgB,
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.deepEqual(migratedWhenViewingB.retainedRetries?.[convA]?.pendingRetry, retryPayloadA);

  // 7) 空线程新建首消息（CreateChatConversationInput）绑定 null：重开空线程可恢复，但切到会话 B 时不得把建新会话载荷挂到 B
  const firstMsgClientConv = randomUUID();
  const firstMsgClientId = randomUUID();
  const newThreadRetry = {
    clientConversationId: firstMsgClientConv,
    clientMessageId: firstMsgClientId,
    locale: 'ru' as const,
    bodyText: 'First message before conversation exists',
    productSlug: 'corrugated-boxes',
    sourcePath: '/ru/products',
  };
  assert.equal(getRetryConversationId(newThreadRetry), null);
  assert.equal(doesRetryMatchConversation(newThreadRetry, null), true);
  assert.equal(doesRetryMatchConversation(newThreadRetry, convB), false);

  const draftWithNewThreadRetry = retainChatRetryInDraft(null, {
    conversationId: null,
    email: 'buyer@example.com',
    bodyText: newThreadRetry.bodyText,
    clientConversationId: firstMsgClientConv,
    clientMessageId: firstMsgClientId,
    pendingRetry: newThreadRetry,
    retryNotice: 'unconfirmed',
    submitError: 'Awaiting confirmation',
  });
  assert.ok(draftWithNewThreadRetry.retainedRetries?.[NEW_CHAT_THREAD_DRAFT_KEY]);
  assert.equal(restoreChatDraftForConversation(draftWithNewThreadRetry, convB).pendingRetry, null);
  const restoredNewThread = restoreChatDraftForConversation(draftWithNewThreadRetry, null);
  assert.deepEqual(restoredNewThread.pendingRetry, newThreadRetry);
  assert.equal(restoredNewThread.email, 'buyer@example.com');

  // 8) ChatContainer 必须接入挂载恢复、会话加载同步与发送前硬校验
  const chatContainer = readFileSync('src/components/chat/ChatContainer.tsx', 'utf8');
  assert.match(chatContainer, /restoreChatDraftForConversation\(/);
  assert.match(chatContainer, /persistChatDraftForConversation\(/);
  assert.match(chatContainer, /syncRetryStateForConversation\(/);
  assert.match(chatContainer, /doesRetryMatchConversation\(pendingRetry,\s*activeConversationId\)/);
  assert.match(chatContainer, /clearRetainedChatRetry\(/);
});
