import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { PrismaClient, type Role } from '@prisma/client';
import { type Browser, type Locator, type Page, type Request } from '@playwright/test';
import { authenticator } from 'otplib';
import { BASE } from '../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import {
  AdminChatSyncDTOSchema, ChatSummaryPageDTOSchema, ChatSyncDTOSchema,
  ConversationCreateRequestSchema, ConversationReceivedDTOSchema,
} from '../src/lib/contracts/chat';
import { expect, readResponseJson, test } from './fixtures';
import { INBOX_API } from './operator-inbox';
import { RUN_AUTH_TOTP } from './run-auth';
import { isThirdPartyChatUrl, thirdPartyChatDomSelector } from './third-party-chat';

const SLUG = 'corrugated-boxes';
const API = '/api/chat/conversations';
const VIEWS = [
  { width: 1920, height: 1080, locale: 'en', role: 'ADMIN' },
  { width: 1440, height: 900, locale: 'ru', role: 'SALES' },
  { width: 390, height: 844, locale: 'ru', role: 'SALES' },
] as const;
type View = typeof VIEWS[number];

function waitFor(page: Page, method: string, endpoint: string) {
  return page.waitForResponse((response) =>
    response.request().method() === method && new URL(response.url()).pathname === endpoint);
}

async function act(page: Page, locator: Locator) {
  if (page.viewportSize()?.width === 390) await locator.tap();
  else await locator.click();
}

async function catalog(page: Page, locale: View['locale']) {
  await page.goto('/' + locale, { waitUntil: 'domcontentloaded' });
  const reject = page.getByRole('button', {
    name: locale === 'ru' ? 'Отклонить все' : 'Reject all', exact: true,
  });
  const [consent] = await Promise.all([waitFor(page, 'POST', '/api/analytics/consent'), reject.click()]);
  expect(consent.status()).toBe(200);
  await expect(reject).toBeHidden();
  const [availability] = await Promise.all([
    waitFor(page, 'GET', '/site/chat-availability.txt'),
    act(page, page.locator('.hero a[href$="/products"]')),
  ]);
  expect(availability.status()).toBe(200);
  expect(availability.headers()['cache-control']).toContain('no-store');
  expect(await availability.text()).toBe(process.env.M7T4_DEPLOY_MODE === 'disabled' ? '0' : '1');
  await expect(page).toHaveURL('/' + locale + '/products');
  const card = page.locator('article#' + SLUG);
  await expect(card).toBeVisible();
  return card;
}

async function submitInquiry(page: Page, card: Locator, locale: View['locale'], viaEmailEntry = false) {
  await Promise.all([
    page.waitForURL('/' + locale + '/contact?product=' + SLUG, { waitUntil: 'commit', timeout: 30_000 }),
    act(page, card.getByTestId('inquire-product')),
  ]);
  await expect(page.getByTestId('inquiry-product-context')).toBeVisible();
  const emailEntry = page.locator('#inquiry-email-entry');
  await expect(emailEntry).toBeVisible();
  const next = page.locator('.iq-actions button[type="submit"]');
  if (viaEmailEntry) {
    await act(page, emailEntry);
    await expect(page.locator('#iq-email')).toBeFocused();
    await evidence(page, process.env.M7T4_EVIDENCE_DIR, 'r1-disabled-email');
  } else {
    await act(page, next);
    await act(page, next);
  }
  await page.locator('#iq-name').fill('Consultation QA');
  await page.locator('#iq-email').fill('consultation-' + randomUUID() + '@example.test');
  await page.locator('#iq-company').fill('Packaging QA');
  await page.locator('#iq-region').selectOption('DE');
  await page.locator('#iq-consent').check();
  await expect(page.locator('input[name="cf-turnstile-response"]')).not.toHaveValue('');
  const [response] = await Promise.all([waitFor(page, 'POST', '/api/inquiries'), act(page, next)]);
  expect(response.status()).toBe(201);
  expect(response.request().postDataJSON()).toMatchObject({ items: [expect.objectContaining({ productSlug: SLUG })] });
  const { ref } = await response.json() as { ref: string };
  expect(ref).toMatch(/^PJ-/);
  await expect(page.locator('.wizard-done')).toContainText(ref);
  return ref;
}

async function openChat(page: Page, card: Locator) {
  const [session] = await Promise.all([
    waitFor(page, 'POST', '/api/chat/session'), act(page, card.getByTestId('chat-product')),
  ]);
  expect(session.status()).toBe(200);
  await expect(page.getByTestId('chat-panel')).toHaveAttribute('data-status', 'ready');
}

async function operatorPage(browser: Browser, view: View, index: number) {
  const mobile = view.width === 390;
  const context = await browser.newContext({
    baseURL: BASE, viewport: { width: view.width, height: view.height }, isMobile: mobile, hasTouch: mobile,
    extraHTTPHeaders: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.19.114.' + index },
  });
  await context.route((url) => url.origin !== BASE, (route) => route.abort());
  return context.newPage();
}

async function login(page: Page, db: PrismaClient, role: Role) {
  const email = 'consultation-' + randomUUID() + '@example.test';
  const password = 'M7T4-isolated-example-Passw0rd!';
  execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
    env: {
      ...process.env, NODE_ENV: 'test', APP_ENV: 'test',
      ADMIN_SEED_EMAIL: email, ADMIN_SEED_NAME: 'Packaging team',
      ADMIN_SEED_PASSWORD: password, ADMIN_SEED_ROLE: role, ADMIN_SEED_TOTP_SECRET: RUN_AUTH_TOTP,
    },
    stdio: 'ignore',
  });
  await page.goto('/en', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: 'Reject all', exact: true }).click();
  await page.getByTestId('footer-admin-login').click();
  await page.waitForURL(/\/admin-login(?:\?.*)?$/, { waitUntil: 'domcontentloaded' });
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(email);
  await page.getByTestId('login-password').fill(password);
  await page.getByTestId('login-totp').fill(authenticator.generate(RUN_AUTH_TOTP));
  const [account] = await Promise.all([
    waitFor(page, 'GET', '/api/admin/account'), page.getByTestId('login-submit').click(),
  ]);
  expect(account.status()).toBe(200);
  await expect(page.getByTestId('admin-account-role')).toHaveText(role, { timeout: 30_000 });
  return db.user.findUniqueOrThrow({ where: { email }, select: { id: true } });
}

async function openInbox(page: Page, id: string) {
  if (page.viewportSize()?.width === 390) await page.locator('.adm-menu').tap();
  const [response] = await Promise.all([
    waitFor(page, 'GET', INBOX_API), page.getByRole('link', { name: /Human conversations/ }).click(),
  ]);
  expect(response.status()).toBe(200);
  await expect(page).toHaveURL('/admin/chat');
  const inbox = ChatSummaryPageDTOSchema.parse(await readResponseJson(response, page.context()));
  expect(inbox.items.filter((item) => item.id === id)).toEqual([expect.objectContaining({ productSlug: SLUG })]);
  const row = page.getByTestId('chat-thread-link-' + id);
  await expect(row).toBeVisible({ timeout: 30_000 });
  return row;
}

async function openThread(page: Page, row: Locator, id: string) {
  const [response] = await Promise.all([waitFor(page, 'GET', INBOX_API + '/' + id), act(page, row)]);
  expect(response.status()).toBe(200);
  return AdminChatSyncDTOSchema.parse(await readResponseJson(response, page.context()));
}

async function evidence(page: Page, folder: string | undefined, state: string) {
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await page.screenshot({ path: path.join(folder, state + '.png'), animations: 'disabled' });
}

async function density(page: Page) {
  const script = await readFile('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
  const result = await page.evaluate((source) => {
    const probe = new Function(source + '\nreturn densityProbe;')();
    return probe({ type: 'work', density: 7, gutter: 16, gap: 16, pad: 16, main: '.operator-chat', rail: '.adm-side' });
  }, script);
  expect(result.overflowX).toBe(0);
  if (page.viewportSize()!.width > 390) expect(result.verdict.pass, JSON.stringify(result.verdict)).toBe(true);
  return result;
}

async function controlStyle(locator: Locator, view: View) {
  const result = await locator.evaluate((element) => {
    const style = getComputedStyle(element);
    const box = element.getBoundingClientRect();
    return { border: style.borderTop, radius: style.borderRadius, shadow: style.boxShadow, height: box.height };
  });
  expect(result).toMatchObject({ border: '2px solid rgb(0, 0, 0)', radius: '0px', shadow: 'none' });
  expect(result.height).toBeGreaterThanOrEqual(view.width === 390 ? 44 : 36);
  return result;
}

async function assertPrivacy(page: Page, traffic: Request[], bodyText: string) {
  const cookies = await page.context().cookies();
  expect(cookies.find((cookie) => cookie.name === 'pj_chat')).toMatchObject({ path: '/api/chat', httpOnly: true });
  expect(cookies.some((cookie) => cookie.name === 'pj_analytics')).toBe(false);
  const [keys, persisted] = await page.evaluate(() => {
    const storage = { ...localStorage, ...sessionStorage };
    return [Object.keys(storage), JSON.stringify(storage)] as const;
  });
  expect(keys.some((key) => /pj-analytics|browserId|browserHash|analyticsId/i.test(key))).toBe(false);
  expect(persisted).not.toContain(bodyText);
  expect(traffic.filter((request) => isThirdPartyChatUrl(request.url()))).toEqual([]);
  await expect(page.locator(thirdPartyChatDomSelector())).toHaveCount(0);
  expect(traffic.map((request) => new URL(request.url()).pathname).filter((endpoint) =>
    endpoint.startsWith('/api/analytics/') && endpoint !== '/api/analytics/consent')).toEqual([]);
}

function configureVisitor(page: Page, view: View, address: number) {
  return page.context().setExtraHTTPHeaders({
    'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.19.113.' + address,
  }).then(() => page.setViewportSize({ width: view.width, height: view.height }));
}

let db: PrismaClient;

// The isolated suite is collected by the consultation config. A3 owns its existing fixed inventory.
if (process.env.M7T4_ACCEPTANCE === '1') {
  test.beforeAll(() => {
    const database = new URL(process.env.DATABASE_URL ?? '');
    if (database.protocol !== 'postgresql:' || !['127.0.0.1', 'localhost'].includes(database.hostname) ||
        database.pathname !== '/m7t4_consultation_e2e') {
      throw new Error('M7-T4 requires the dedicated loopback m7t4_consultation_e2e database');
    }
    db = new PrismaClient();
  });

  test.afterAll(async () => db?.$disconnect());
}

if (process.env.M7T4_ACCEPTANCE === '1' && process.env.M7T4_DEPLOY_MODE !== 'disabled') {
  for (const [index, view] of VIEWS.entries()) {
    test.describe(view.locale + ' ' + view.width, () => {
      test.use({ isMobile: view.width === 390, hasTouch: view.width === 390 });
      test('product inquiry and ' + view.role + ' reply reach the same visitor', async ({ page, browser }, info) => {
        test.setTimeout(240_000);
        await configureVisitor(page, view, index + 1);
        const traffic: Request[] = [];
        page.on('request', (request) => traffic.push(request));
        const folder = process.env.M7T4_EVIDENCE_DIR && path.join(process.env.M7T4_EVIDENCE_DIR, String(view.width));
        const card = await catalog(page, view.locale);
        await card.getByTestId('chat-product').scrollIntoViewIfNeeded();
        const entryStyle = await controlStyle(card.getByTestId('chat-product'), view);
        await evidence(page, folder, '00-product');
        const ref = await submitInquiry(page, card, view.locale);
        await evidence(page, folder, '01-inquiry');
        const inquiry = await db.inquiry.findUniqueOrThrow({ where: { ref }, include: { items: true } });
        expect(inquiry).toMatchObject({ locale: view.locale, source: 'WIZARD', items: [expect.objectContaining({ productSlug: SLUG })] });

        const operator = await operatorPage(browser, view, index + 1);
        try {
          const actor = await login(operator, db, view.role);
          await page.goBack({ waitUntil: 'domcontentloaded' });
          await expect(card).toBeVisible();
          expect((await page.context().cookies()).some((cookie) => cookie.name === 'pj_chat')).toBe(false);
          await openChat(page, card);
          await expect(page.getByTestId('chat-panel').getByRole('heading')).toContainText(await card.locator('h2').innerText());
          const question = 'Please quote 500 corrugated boxes.';
          await page.getByTestId('chat-message').fill(question);
          const [create] = await Promise.all([waitFor(page, 'POST', API), act(page, page.getByTestId('chat-send'))]);
          expect(create.status()).toBe(200);
          const payload = ConversationCreateRequestSchema.parse(create.request().postDataJSON());
          const receipt = ConversationReceivedDTOSchema.parse(await create.json());
          expect(payload).toMatchObject({ productSlug: SLUG, bodyText: question, sourcePath: '/' + view.locale + '/products' });
          expect(receipt).toMatchObject({ duplicate: false, message: { seq: 1, bodyText: question, sender: 'VISITOR' } });
          const id = receipt.conversationId;
          const chatReceipt = page.getByTestId('chat-receipt');
          await expect(chatReceipt).toHaveAttribute('data-message-id', receipt.message.id);
          await expect(chatReceipt).toHaveAttribute('data-received-at', receipt.receivedAt);
          await expect(page.locator('[data-sender="OPERATOR"]')).toHaveCount(0);
          const original = await db.chatConversation.findUniqueOrThrow({ where: { id }, include: { messages: true } });
          expect(original).toMatchObject({ productSlug: SLUG, sourcePath: payload.sourcePath, clientConversationId: payload.clientConversationId });
          expect(original.messages).toEqual([expect.objectContaining({ id: receipt.message.id, seq: 1, clientMessageId: payload.clientMessageId })]);
          await evidence(page, folder, '02-received');

          const row = await openInbox(operator, id);
          const inboxDensity = await density(operator);
          await evidence(operator, folder, '03-inbox');
          const thread = await openThread(operator, row, id);
          expect(thread.messages).toEqual([receipt.message]);
          expect(thread.conversation.productSlug).toBe(SLUG);
          const replyText = 'Please send the dimensions for a quote.';
          await operator.getByRole('textbox', { name: 'Reply message' }).fill(replyText);
          const send = operator.getByTestId('operator-chat-send');
          const replyStyle = await controlStyle(send, view);
          const threadDensity = await density(operator);
          const sync = page.waitForResponse(async (response) => {
            const url = new URL(response.url());
            if (response.request().method() !== 'GET' || url.pathname !== API + '/' + id ||
                url.searchParams.get('afterSeq') !== '1' || !response.ok()) return false;
            const parsed = ChatSyncDTOSchema.parse(await response.json());
            return parsed.messages.some((message) => message.seq === 2 && message.bodyText === replyText);
          });
          const [reply, visitorSync] = await Promise.all([
            waitFor(operator, 'POST', INBOX_API + '/' + id + '/messages'), sync, act(operator, send),
          ]);
          expect([200, 201]).toContain(reply.status());
          const storedReply = await db.chatMessage.findFirstOrThrow({ where: { conversationId: id, seq: 2 } });
          expect(storedReply).toMatchObject({ sender: 'OPERATOR', authorId: actor.id, bodyText: replyText });
          const pageSync = ChatSyncDTOSchema.parse(await visitorSync.json());
          expect(pageSync.messages).toEqual([expect.objectContaining({ id: storedReply.id, seq: 2, sender: 'OPERATOR' })]);
          const displayed = page.locator('[data-message-id="' + storedReply.id + '"][data-sender="OPERATOR"]');
          await expect(displayed).toContainText(replyText);
          await expect(chatReceipt).toHaveAttribute('data-message-id', receipt.message.id);
          await displayed.scrollIntoViewIfNeeded();
          await evidence(page, folder, '04-visitor-reply');
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
          expect(overflow).toBe(0);
          await assertPrivacy(page, traffic, question);
          const proof = {
            view, inquiry: { ref, status: 201, productSlug: SLUG }, chat: { id, messageId: receipt.message.id, replyId: storedReply.id, afterSeq: 1 },
            entryStyle, replyStyle, inboxDensity, threadDensity, overflow,
          };
          await info.attach('consultation-provenance', { body: JSON.stringify(proof, null, 2), contentType: 'application/json' });
          if (folder) await writeFile(path.join(folder, 'proof.json'), JSON.stringify(proof, null, 2));
        } finally {
          await operator.context().close();
        }
      });
    });
  }

  test('lost receipt reuses the saved UUID and SMTP failure preserves operator receipt', async ({ page, browser }, info) => {
    test.setTimeout(240_000);
    const view = VIEWS[0];
    await configureVisitor(page, view, 4);
    const card = await catalog(page, view.locale);
    await openChat(page, card);
    const question = 'Can you print our logo on a corrugated box?';
    const draft = page.getByTestId('chat-message');
    await draft.fill(question);

    // The first POST reaches standalone and commits. Drop its response only at the browser boundary.
    const firstAttempts: ReturnType<typeof ConversationCreateRequestSchema.parse>[] = [];
    const firstReceipts: ReturnType<typeof ConversationReceivedDTOSchema.parse>[] = [];
    await page.route('**' + API, async (route) => {
      firstAttempts.push(ConversationCreateRequestSchema.parse(route.request().postDataJSON()));
      const response = await route.fetch({ maxRetries: 0 });
      expect(response.status()).toBe(200);
      firstReceipts.push(ConversationReceivedDTOSchema.parse(await response.json()));
      await route.abort('failed');
    });
    await page.getByTestId('chat-send').click();
    // Four client attempts can each use the request deadline before the pending receipt appears.
    await expect(page.getByTestId('chat-send-error')).toContainText(/confirm|retry/i, { timeout: 75_000 });
    await expect(draft).toHaveValue(question);
    await expect(page.getByTestId('chat-receipt')).toHaveCount(0);
    await page.unroute('**' + API);
    expect(firstReceipts.length).toBeGreaterThan(0);
    const receipt = firstReceipts[0];
    expect(receipt.duplicate).toBe(false);

    const [retry] = await Promise.all([waitFor(page, 'POST', API), page.getByTestId('chat-retry').click()]);
    expect(retry.status()).toBe(200);
    const payload = ConversationCreateRequestSchema.parse(retry.request().postDataJSON());
    for (const attempt of firstAttempts) expect(attempt).toEqual(payload);
    expect(ConversationReceivedDTOSchema.parse(await retry.json())).toEqual({ ...receipt, duplicate: true });
    await expect(page.getByTestId('chat-receipt')).toHaveAttribute('data-message-id', receipt.message.id);
    const id = receipt.conversationId;
    expect(await db.chatMessage.findMany({ where: { conversationId: id } }))
      .toEqual([expect.objectContaining({ id: receipt.message.id, seq: 1, clientMessageId: payload.clientMessageId })]);

    const operator = await operatorPage(browser, view, 4);
    try {
      await login(operator, db, 'SALES');
      await openThread(operator, await openInbox(operator, id), id);
      const message = operator.locator('[data-chat-seq="1"]');
      await expect(message.locator('[data-notification]')).toHaveAttribute('data-notification', 'QUEUED');
      expect(process.env.CRON_SECRET, 'Isolated SMTP failure requires the real cron route').toBeTruthy();
      const cron = await operator.request.post('/api/admin/cron/operations', {
        headers: { Authorization: 'Bearer ' + process.env.CRON_SECRET }, data: { jobKey: 'chat-notifications' },
      });
      expect(cron.status()).toBe(200);
      await expect(message.locator('[data-notification]')).toHaveAttribute('data-notification', 'FAILED', { timeout: 20_000 });
      await expect(message.getByText('Message received', { exact: true })).toBeVisible();
      await expect(operator.getByTestId('operator-chat-send')).toBeEnabled();
      await expect(page.getByTestId('chat-receipt')).toHaveAttribute('data-message-id', receipt.message.id);
      const notices = await db.chatNotification.findMany({ where: { conversationId: id } });
      expect(notices).toEqual([expect.objectContaining({ messageId: receipt.message.id, status: 'FAILED', attempts: 1 })]);
      await info.attach('retry-and-notification', {
        body: JSON.stringify({ id, messageId: receipt.message.id, sendStatus: 200, retryStatus: 200, replayed: true,
          firstAttempts: firstAttempts.length, notices: notices.map(({ status, attempts, lastErrorCode }) => ({ status, attempts, lastErrorCode })) }),
        contentType: 'application/json',
      });
    } finally {
      await operator.context().close();
    }
  });
}

if (process.env.M7T4_ACCEPTANCE === '1' && process.env.M7T4_DEPLOY_MODE === 'disabled') {
  test('R1 disabled deployment rejects new and retained visitor writes while product inquiry still persists', async ({ page }, info) => {
    test.setTimeout(180_000);
    const fixture = process.env.M7T4_CAPACITY_SESSIONS;
    if (!fixture) throw new Error('Provide the visitor sessions issued before the deployment switch was turned off');
    const [previous] = JSON.parse(await readFile(fixture, 'utf8')) as { cookie: string; conversationId: string; messageId: string }[];
    expect(previous.cookie).toMatch(/^pj_chat=[A-Za-z0-9_-]+$/);

    const snapshot = () => db.$transaction([
      db.chatVisitorSession.count(),
      db.chatConversation.count(),
      db.chatMessage.count(),
      db.chatNotification.count(),
      db.chatMessage.findMany({
        where: { conversationId: previous.conversationId }, select: { id: true, seq: true }, orderBy: { seq: 'asc' },
      }),
      db.chatNotification.findMany({
        where: { conversationId: previous.conversationId }, select: { id: true, status: true }, orderBy: { id: 'asc' },
      }),
    ]);
    const before = await snapshot();
    expect(before[4]).toEqual([{ id: previous.messageId, seq: 1 }]);
    expect(before[5]).toHaveLength(1);

    const requestHeaders = { Origin: BASE, Cookie: previous.cookie };
    const readable = await page.request.get(API + '/' + previous.conversationId + '?afterSeq=0', { headers: requestHeaders });
    expect(readable.status()).toBe(200);
    expect(ChatSyncDTOSchema.parse(await readable.json()).messages).toEqual([
      expect.objectContaining({ id: previous.messageId, seq: 1 }),
    ]);
    const first = { clientConversationId: randomUUID(), clientMessageId: randomUUID(),
      locale: 'en', bodyText: 'A disabled consultation must not persist.', productSlug: SLUG, sourcePath: '/en/products' };
    const append = { clientMessageId: randomUUID(), bodyText: 'A disabled append must not persist.' };
    const requests = [
      { endpoint: '/api/chat/session', data: { locale: 'en' }, headers: { Origin: BASE } },
      { endpoint: '/api/chat/session', data: { locale: 'en' }, headers: requestHeaders },
      { endpoint: API, data: first, headers: requestHeaders },
      { endpoint: API + '/' + previous.conversationId + '/messages', data: append, headers: requestHeaders },
    ];
    const rejections = [];
    for (const { endpoint, data, headers } of requests) {
      const response = await page.request.post(endpoint, { headers, data });
      expect(response.status()).toBe(503);
      expect(await response.json()).toMatchObject({ error: 'service_unavailable', requestId: expect.any(String) });
      expect(response.headers()['cache-control']).toBe('private, no-store');
      expect(response.headers()['set-cookie']).toBeUndefined();
      rejections.push({ endpoint, retainedCookie: 'Cookie' in headers, status: response.status() });
    }

    await configureVisitor(page, VIEWS[0], 40);
    const traffic: Request[] = [];
    page.on('request', (request) => traffic.push(request));
    const card = await catalog(page, 'en');
    await expect(card.getByTestId('chat-product-unavailable')).toBeVisible();
    await expect(card.getByTestId('chat-product-unavailable')).toHaveText('Human messaging is temporarily unavailable.');
    await expect(card.getByTestId('chat-product')).toHaveCount(0);
    await expect(card.getByTestId('inquire-product')).toBeVisible();
    await evidence(page, process.env.M7T4_EVIDENCE_DIR, 'r1-disabled-product');
    const ref = await submitInquiry(page, card, 'en', true);
    await expect(page.getByTestId('contact-chat-unavailable')).toBeVisible();
    await expect(page.getByTestId('contact-chat-unavailable')).toHaveText('Human messaging is temporarily unavailable.');
    await expect(page.getByTestId('contact-human-chat')).toHaveCount(0);
    await expect(page.locator('#contact-chat-switch')).toHaveCount(0);
    await expect(page.getByTestId('chat-panel')).toHaveCount(0);
    expect(traffic.filter((request) => new URL(request.url()).pathname.startsWith('/api/chat/'))).toEqual([]);
    const inquiry = await db.inquiry.findUniqueOrThrow({ where: { ref }, include: { items: true } });
    expect(inquiry).toMatchObject({ locale: 'en', source: 'WIZARD', items: [expect.objectContaining({ productSlug: SLUG })] });
    const after = await snapshot();
    expect(after).toEqual(before);
    await evidence(page, process.env.M7T4_EVIDENCE_DIR, 'r1-disabled-inquiry');
    await info.attach('deployment-switch', {
      contentType: 'application/json',
      body: JSON.stringify({ rejections, retainedRead: readable.status(), originalMessageId: previous.messageId,
        inquiry: { ref, status: 201, productSlug: SLUG, emailEntryFocused: true },
        before: before.slice(0, 4), after: after.slice(0, 4) }),
    });
  });
}
