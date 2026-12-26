import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { PrismaClient, type Role } from '@prisma/client';
import { test, expect, type Browser, type Locator, type Page, type Request, type Response } from '@playwright/test';
import { authenticator } from 'otplib';
import {
  AdminChatSyncDTOSchema,
  ChatMessageDTOSchema,
  ChatMessageRequestSchema,
  ChatSyncDTOSchema,
  ConversationCreateRequestSchema,
  ConversationReceivedDTOSchema,
} from '../src/lib/contracts/chat';
import { IdSchema } from '../src/lib/contracts/common';
import { BASE } from '../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { readResponseJson } from './fixtures';
import { INBOX_API } from './operator-inbox';
import { RUN_AUTH_TOTP } from './run-auth';

const VISITOR_API = '/api/chat/conversations';
const PASSWORD = 'm4t14-example-Passw0rd!';
const VIEWPORTS = [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }, { width: 390, height: 844 }];
const EVIDENCE = process.env.M4T14_EVIDENCE_DIR;
let db: PrismaClient;
const conversations = new Set<string>();
const visitorSessions = new Set<string>();
const operatorIds = new Set<string>();

test.beforeAll(() => {
  const database = process.env.DATABASE_URL && new URL(process.env.DATABASE_URL);
  if (!database || !['127.0.0.1', 'localhost'].includes(database.hostname) ||
      !/^(?:\/e2e|\/m4t14_e2e(?:_[a-z0-9]+)?)$/.test(database.pathname)) {
    throw new Error('M4-T14 requires an isolated loopback E2E database');
  }
  db = new PrismaClient();
});
test.afterEach(async () => {
  if (!db) return;
  await db.$transaction([
    db.chatConversation.deleteMany({ where: { id: { in: [...conversations] } } }),
    db.chatVisitorSession.deleteMany({ where: { id: { in: [...visitorSessions] } } }),
    db.user.deleteMany({ where: { id: { in: [...operatorIds] } } }),
  ]);
  conversations.clear();
  visitorSessions.clear();
  operatorIds.clear();
});
test.afterAll(async () => { await db?.$disconnect(); });

async function makePage(browser: Browser, viewport: { width: number; height: number }, ip: string) {
  const mobile = viewport.width === 390;
  const context = await browser.newContext({
    baseURL: BASE, viewport, isMobile: mobile, hasTouch: mobile,
    extraHTTPHeaders: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': ip },
  });
  await context.route((url) => url.origin !== BASE, (route) => route.abort());
  return context.newPage();
}

async function home(page: Page) {
  await page.goto('/en', { waitUntil: 'domcontentloaded' });
  const banner = page.getByRole('region', { name: 'Cookie consent' });
  await banner.getByRole('button', { name: 'Reject all', exact: true }).click();
  await expect(banner).toBeHidden();
}

async function contact(page: Page, folder?: string) {
  await home(page);
  await expect(page.getByTestId('chat-panel')).toBeHidden();
  await capture(page, folder, '00-home');
  const initial = await page.evaluate(() => [window.history.length, window.scrollY]);
  if (page.viewportSize()?.width === 390) await page.locator('header.site .menu-btn').click();
  await page.locator('header.site').getByRole('button', { name: 'Chat with us', exact: true }).click();
  await expect(page).toHaveURL('/en');
  await expect(page.getByTestId('chat-panel')).toHaveCSS('position', 'fixed');
  await expect(page.getByTestId('chat-message')).toBeEditable();
  expect(await page.evaluate(() => [window.history.length, window.scrollY])).toEqual(initial);
}

async function login(page: Page, role: Role) {
  const email = 'm4t14-' + randomUUID().slice(0, 12) + '@example.test';
  execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
    env: {
      ...process.env, NODE_ENV: 'test', APP_ENV: 'test',
      ADMIN_SEED_EMAIL: email, ADMIN_SEED_NAME: 'Packaging team',
      ADMIN_SEED_PASSWORD: PASSWORD, ADMIN_SEED_ROLE: role, ADMIN_SEED_TOTP_SECRET: RUN_AUTH_TOTP,
    },
    stdio: 'ignore',
  });
  const { id } = await db.user.findUniqueOrThrow({ where: { email }, select: { id: true } });
  operatorIds.add(id);
  await home(page);
  await page.getByTestId('footer-admin-login').click();
  await page.waitForURL(/\/admin-login(?:\?.*)?$/, { waitUntil: 'load' });
  const passwordMode = page.getByTestId('login-mode-password');
  await passwordMode.click();
  await expect(passwordMode).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('login-email').fill(email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(authenticator.generate(RUN_AUTH_TOTP));
  await Promise.all([
    page.waitForURL(/\/admin\/stats(?:\?.*)?$/, { waitUntil: 'domcontentloaded' }),
    page.getByTestId('login-submit').click(),
  ]);
  await expect(page.getByTestId('admin-account-role')).toHaveText(role);
  return id;
}

function matches(request: Request, method: string, pathname: string) {
  return request.method() === method && new URL(request.url()).pathname === pathname;
}

function waitResponse(page: Page, method: string, pathname: string) {
  return page.waitForResponse((response) => matches(response.request(), method, pathname));
}

async function createThread(visitor: Page, bodyText: string, folder?: string) {
  await contact(visitor, folder);
  await visitor.getByLabel('Message', { exact: true }).fill(bodyText);
  await capture(visitor, folder, '00-open');
  const [response] = await Promise.all([
    waitResponse(visitor, 'POST', VISITOR_API), visitor.getByTestId('chat-message').press('Enter'),
  ]);
  expect([200, 201]).toContain(response.status());
  await expect(visitor.locator('[data-sender="OPERATOR"]')).toHaveCount(0);
  return visitorReceipt(visitor, response);
}

async function visitorReceipt(visitor: Page, response: Response) {
  const requestBody = ConversationCreateRequestSchema.parse(response.request().postDataJSON());
  const receipt = visitor.getByTestId('chat-receipt');
  await expect(receipt).toHaveAttribute('data-seq', '1');
  const conversationId = IdSchema.parse(await visitor.getByTestId('chat-panel').getAttribute('data-conversation-id'));
  const id = IdSchema.parse(await receipt.getAttribute('data-message-id'));
  conversations.add(conversationId);
  const saved = await db.chatMessage.findUniqueOrThrow({
    where: { id }, include: { conversation: { select: { visitorSessionId: true } } },
  });
  visitorSessions.add(saved.conversation.visitorSessionId);
  expect(saved).toMatchObject({
    id, conversationId, clientMessageId: requestBody.clientMessageId,
    seq: 1, sender: 'VISITOR', bodyText: requestBody.bodyText,
  });
  const message = ChatMessageDTOSchema.parse({
    id, seq: saved.seq, sender: saved.sender, bodyText: saved.bodyText, createdAt: saved.createdAt.toISOString(),
  });
  await expect(receipt).toHaveAttribute('data-received-at', message.createdAt);
  return { conversationId, message, requestBody };
}

async function openInbox(page: Page) {
  if (page.viewportSize()?.width === 390) await page.locator('.adm-menu').tap();
  const entry = page.getByRole('link', { name: /在线客服/ });
  await expect(entry).toHaveAttribute('href', '/admin/inquiries');
  await entry.click();
  await expect(page).toHaveURL('/admin/inquiries');
  await expect(page.getByTestId('inq-list-scope')).toHaveCount(0);
  await expect(page.getByTestId('operator-chat-send')).toHaveCount(0);
}

async function openThread(page: Page, id: string) {
  const [response] = await Promise.all([
    waitResponse(page, 'GET', INBOX_API + '/' + id),
    page.getByTestId('chat-thread-link-' + id).click(),
  ]);
  expect(response.status()).toBe(200);
  await expect(page).toHaveURL('/admin/inquiries?conversation=' + id);
  return AdminChatSyncDTOSchema.parse(await readResponseJson(response, page.context()));
}

async function measuredControl(control: Locator, mobile: boolean) {
  const style = await control.evaluate((element) => {
    const computed = getComputedStyle(element);
    const box = element.getBoundingClientRect();
    return {
      border: computed.borderTop,
      radius: computed.borderRadius,
      shadow: computed.boxShadow,
      accent: computed.getPropertyValue('--pj-accent').trim(),
      outline: computed.outline,
      width: box.width, height: box.height,
    };
  });
  expect(style).toMatchObject({ border: '2px solid rgb(0, 0, 0)', radius: '0px', shadow: 'none', accent: '#b45700' });
  if (mobile) {
    expect(style.width).toBeGreaterThanOrEqual(44);
    expect(style.height).toBeGreaterThanOrEqual(44);
  }
  return style;
}

async function capture(page: Page, folder: string | undefined, name: string) {
  if (folder) await page.screenshot({ path: path.join(folder, name + '.png'), animations: 'disabled' });
}

async function density(page: Page, folder: string | undefined, name: string) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  if (!folder) return;
  const source = await readFile('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
  const result = await page.evaluate((source) => {
    const probe = new Function(source + '\nreturn densityProbe;')();
    return probe({
      type: 'work', density: 7, gutter: 16, gap: 16, pad: 16,
      main: '.operator-chat-workspace, .operator-chat', rail: '.adm-side',
    });
  }, source);
  await writeFile(path.join(folder, name + '-density.json'), JSON.stringify(result, null, 2));
  expect(result.overflowX).toBe(0);
  if (page.viewportSize()!.width > 390) expect(result.verdict.pass, JSON.stringify(result.verdict)).toBe(true);
}

async function closeTogether(operators: Page[], id: string, version: number) {
  const endpoint = INBOX_API + '/' + id;
  const writes = operators.map((page) => ({
    page,
    request: page.waitForRequest((request) => matches(request, 'PATCH', endpoint)),
    response: waitResponse(page, 'PATCH', endpoint),
  }));
  // Keep the first close from committing before the second browser submits its displayed version.
  const requests = await db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT "id" FROM "ChatConversation" WHERE "id" = ${id} FOR UPDATE`;
    const clicks = operators.map((page) => {
      const button = page.getByTestId('operator-chat-close');
      return page.viewportSize()?.width === 390 ? button.tap() : button.click();
    });
    const sends = await Promise.all(writes.map(({ request }) => request));
    await Promise.all(clicks);
    return sends;
  });
  for (const request of requests) expect(request.postDataJSON()).toEqual({ status: 'CLOSED', expectedVersion: version });
  const results = await Promise.all(writes.map(async ({ page, response }) => ({ page, response: await response })));
  expect(results.map(({ response }) => response.status()).sort()).toEqual([200, 409]);
  return results;
}

for (const [index, viewport] of VIEWPORTS.entries()) {
  test('M4-T14 real visitor → two operators → visitor and closure at ' + viewport.width, async ({ browser }) => {
    test.setTimeout(100_000);
    const folder = EVIDENCE && path.resolve(EVIDENCE, String(viewport.width));
    if (folder) await mkdir(folder, { recursive: true });
    const start = index * 3 + 1;
    const visitor = await makePage(browser, viewport, '198.19.74.' + start);
    const admin = await makePage(browser, viewport, '198.19.74.' + (start + 1));
    const sales = await makePage(browser, viewport, '198.19.74.' + (start + 2));
    const threadBody = 'Can I order a sample of the folding carton?';
    const replies = ['Yes. Which carton size do you need?', 'Our team can send a sample this week.'];
    const traffic: { actor: string; method: string; path: string; status: number }[] = [];
    if (folder) {
      for (const [actor, page] of [['visitor', visitor], ['admin', admin], ['sales', sales]] as const) {
        page.on('response', (response) => {
          const path = new URL(response.url()).pathname;
          if ([VISITOR_API, INBOX_API].some((api) => path === api || path.startsWith(api + '/'))) {
            traffic.push({ actor, method: response.request().method(), path, status: response.status() });
          }
        });
      }
    }
    try {
      const received = await createThread(visitor, threadBody, folder);
      const id = received.conversationId;
      await capture(visitor, folder, '00-visitor-received');
      const replay = await visitor.request.post(VISITOR_API, { headers: { Origin: BASE }, data: received.requestBody });
      expect(replay.status()).toBe(200);
      expect(ConversationReceivedDTOSchema.parse(await replay.json())).toMatchObject({
        conversationId: id, duplicate: true, message: received.message,
      });
      expect(await db.chatNotification.count({ where: { conversationId: id } })).toBe(1);

      const actors = [await login(admin, 'ADMIN'), await login(sales, 'SALES')];
      await openInbox(admin);
      await openInbox(sales);
      const row = admin.getByTestId('chat-thread-link-' + id);
      await expect(row).toBeVisible();
      await expect(row.locator('.operator-chat-unread')).toHaveText('1 unread message');
      await density(admin, folder, 'inbox');
      await capture(admin, folder, '01-operator-inbox');
      const initial = [await openThread(admin, id), await openThread(sales, id)];
      expect(initial.map((dto) => dto.messages)).toEqual([[received.message], [received.message]]);
      expect(initial[0].notifications).toEqual([{ messageId: received.message.id, status: 'QUEUED' }]);

      const mobile = viewport.width === 390;
      const editor = admin.getByLabel('Reply message', { exact: true });
      const send = admin.getByRole('button', { name: 'Send reply', exact: true });
      const close = admin.getByRole('button', { name: 'Close conversation', exact: true });
      await expect(editor).toBeVisible();
      const controls = {
        editor: await measuredControl(editor, mobile),
        send: await measuredControl(send, mobile),
        close: await measuredControl(close, mobile),
      };
      await admin.getByText('Reply message', { exact: true }).click();
      await expect(editor).toBeFocused();
      await admin.keyboard.press('Shift+Tab');
      await admin.keyboard.press('Tab');
      await expect(editor).toBeFocused();
      await expect(editor).toHaveCSS('outline', 'rgb(180, 87, 0) solid 2px');
      const keyboardOutline = await editor.evaluate((element) => getComputedStyle(element).outline);
      await admin.keyboard.press('Tab');
      await expect(send).toBeFocused();
      await admin.keyboard.press('Tab');
      await expect(close).toBeFocused();
      await density(admin, folder, 'thread');

      const operators = [admin, sales];
      const visitorPanel = visitor.getByTestId('chat-panel');
      if (mobile) {
        await visitor.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
        await expect(visitorPanel).toBeInViewport({ ratio: 1 });
      }
      await visitor.getByTestId('chat-close').click();
      await expect(visitorPanel).toBeHidden();
      await editor.fill('Line one');
      await editor.press('Shift+Enter');
      await expect(editor).toHaveValue('Line one\n');
      await Promise.all(operators.map((page, i) => page.getByLabel('Reply message', { exact: true }).fill(replies[i])));
      await editor.scrollIntoViewIfNeeded();
      await capture(admin, folder, '02-operator-reply-draft');
      const posted = await Promise.all(operators.map(async (page) => {
        const button = page.getByTestId('operator-chat-send');
        const [response] = await Promise.all([
          waitResponse(page, 'POST', INBOX_API + '/' + id + '/messages'),
          page === admin ? editor.press('Enter') : mobile ? button.tap() : button.click(),
        ]);
        expect([200, 201]).toContain(response.status());
        return ChatMessageRequestSchema.parse(response.request().postDataJSON());
      }));
      const stored = await db.chatMessage.findMany({ where: { conversationId: id }, orderBy: { seq: 'asc' } });
      expect(stored.map(({ seq }) => seq)).toEqual([1, 2, 3]);
      expect(stored[0].authorId).toBeNull();
      const readSeq = async () => (await db.chatConversation.findUniqueOrThrow({ where: { id } })).visitorReadSeq;
      await expect(visitorPanel.locator('[data-sender="OPERATOR"]')).toHaveCount(2);
      await expect(visitor.getByTestId('chat-launcher-unread')).toBeVisible();
      expect(await readSeq()).toBeLessThan(2);
      await visitor.getByRole('button', { name: 'Open live chat, unread reply' }).click();
      await expect(visitor.getByTestId('chat-launcher-unread')).toHaveCount(0);
      await expect.poll(readSeq).toBe(3);
      // Chromium can evict a write response body. Correlate its request key with the stored row and both GETs.
      for (const [i, { clientMessageId, bodyText }] of posted.entries()) {
        const message = stored.find((row) => row.clientMessageId === clientMessageId);
        expect(message).toMatchObject({ authorId: actors[i], sender: 'OPERATOR', bodyText: replies[i] });
        expect(bodyText).toBe(replies[i]);
        const visitorRow = visitor.locator('[data-message-id="' + message!.id + '"][data-sender="OPERATOR"]');
        await expect(visitorRow).toBeVisible();
        await expect(visitorRow).toContainText(replies[i]);
      }
      const sortedReplies = stored.slice(1).map(({ id, seq, sender, bodyText, createdAt }) =>
        ChatMessageDTOSchema.parse({ id, seq, sender, bodyText, createdAt: createdAt.toISOString() }));
      const visitorSync = await visitor.request.get(VISITOR_API + '/' + id + '?afterSeq=0');
      const operatorSync = await admin.request.get(INBOX_API + '/' + id + '?afterSeq=0');
      const fromVisitor = ChatSyncDTOSchema.parse(await visitorSync.json());
      const fromOperator = AdminChatSyncDTOSchema.parse(await operatorSync.json());
      expect(fromVisitor.messages).toEqual([received.message, ...sortedReplies]);
      expect(fromOperator.messages).toEqual(fromVisitor.messages);
      expect(fromVisitor.authors).toEqual(fromOperator.authors);
      expect(new Set(fromOperator.authors.map(({ authorRef }) => authorRef)).size).toBe(2);
      expect(fromOperator.authors.every(({ authorRef }) => authorRef !== null)).toBe(true);
      const operatorRows = admin.locator('.operator-chat-messages > li');
      await expect(operatorRows).toHaveCount(3);
      for (const [i, author] of fromOperator.authors.entries()) {
        await expect(operatorRows.nth(i + 1).locator('strong')).toHaveText('Operator · ' + author.authorRef);
      }
      await visitor.getByText(sortedReplies.at(-1)!.bodyText, { exact: true }).scrollIntoViewIfNeeded();
      await capture(visitor, folder, '03-visitor-human-replies');

      await visitor.reload();
      await expect(visitorPanel).toBeHidden();
      await visitor.getByRole('button', { name: 'Open live chat', exact: true }).click();
      await expect(visitor.getByTestId('chat-panel')).toHaveAttribute('data-conversation-id', id);
      await expect(visitor.getByTestId('chat-message-item')).toHaveCount(3);

      const attempts = new Map<Page, number>();
      const latestAfterConflict = new Map<Page, Response>();
      for (const page of operators) {
        let conflicted = false;
        const requestsAfterConflict = new WeakSet<Request>();
        page.on('request', (request) => {
          if (matches(request, 'PATCH', INBOX_API + '/' + id)) attempts.set(page, (attempts.get(page) ?? 0) + 1);
          if (conflicted && matches(request, 'GET', INBOX_API + '/' + id)) requestsAfterConflict.add(request);
        });
        page.on('response', (response) => {
          if (matches(response.request(), 'PATCH', INBOX_API + '/' + id) && response.status() === 409) conflicted = true;
          if (requestsAfterConflict.has(response.request()) && response.status() === 200 &&
              !latestAfterConflict.has(page)) {
            latestAfterConflict.set(page, response);
          }
        });
      }
      const closed = await closeTogether(operators, id, fromOperator.conversation.version);
      for (const { page, response } of closed) {
        if (response.status() === 409) {
          await expect.poll(() => latestAfterConflict.has(page)).toBe(true);
          const reread = latestAfterConflict.get(page)!;
          const snapshot = AdminChatSyncDTOSchema.parse(await readResponseJson(reread, page.context()));
          expect(snapshot.conversation).toMatchObject({ status: 'CLOSED', version: fromOperator.conversation.version + 1 });
          await expect(page.getByText('The conversation has already been closed.', { exact: true })).toBeVisible();
        }
        await expect(page.getByTestId('operator-chat-send')).toHaveCount(0);
        await expect(page.getByTestId('operator-chat-close')).toHaveCount(0);
        expect(attempts.get(page)).toBe(1);
      }
      const losingOperator = closed.find(({ response }) => response.status() === 409)!.page;
      await losingOperator.getByText('The conversation has already been closed.', { exact: true }).scrollIntoViewIfNeeded();
      await capture(losingOperator, folder, '04-operator-closed');
      for (const [page, endpoint] of [[visitor, VISITOR_API], [admin, INBOX_API]] as const) {
        const denied = await page.request.post(endpoint + '/' + id + '/messages', {
          headers: { Origin: BASE }, data: { clientMessageId: randomUUID(), bodyText: 'The closed thread must reject this.' },
        });
        expect(denied.status()).toBe(409);
        expect(await denied.json()).toMatchObject({ error: 'conversation_closed' });
      }
      await expect(visitor.getByTestId('chat-terminal-banner')).toBeVisible();
      await expect(visitor.getByTestId('chat-send')).toBeDisabled();
      await capture(visitor, folder, '05-visitor-closed');
      if (mobile) await admin.locator('.adm-menu').tap();
      await admin.getByRole('link', { name: /历史询盘/ }).click();
      await expect(admin).toHaveURL('/admin/inquiries?view=history');
      const history = admin.getByTestId('inq-list-scope');
      await expect(history).toBeVisible();
      await expect(admin.getByTestId('operator-chat-send')).toHaveCount(0);
      await history.getByRole('searchbox').fill('sample-carton');
      await history.getByRole('button', { name: '搜索', exact: true }).click();
      await history.getByRole('button', { name: '清除筛选' }).click();
      await expect(admin).toHaveURL('/admin/inquiries?view=history');
      await expect(history).toBeVisible();
      expect(await db.chatMessage.count({ where: { conversationId: id } })).toBe(3);
      expect(await db.chatConversation.findUnique({ where: { id }, select: { status: true, version: true } }))
        .toEqual({ status: 'CLOSED', version: fromOperator.conversation.version + 1 });
      if (folder) {
        await writeFile(path.join(folder, 'computed.json'), JSON.stringify({ viewport, controls, keyboardOutline }, null, 2));
        const messages = [received.message, ...sortedReplies].map(({ id, seq, sender }) => ({ id, seq, sender }));
        await writeFile(path.join(folder, 'requests.json'), JSON.stringify({ id, messages, traffic }, null, 2));
      }
    } finally {
      await Promise.all([visitor, admin, sales].map((page) => page.context().close()));
    }
  });
}

test('M4-T14 failed DB write has no receipt and notification outcome leaves the message received', async ({ browser }) => {
  test.setTimeout(80_000);
  const viewport = VIEWPORTS[1];
  const visitor = await makePage(browser, viewport, '198.19.74.12');
  const operator = await makePage(browser, viewport, '198.19.74.13');
  const bodyText = 'M4-T14 isolated database failure ' + randomUUID();
  try {
    await contact(visitor);
    await visitor.getByLabel('Message', { exact: true }).fill(bodyText);
    await db.$executeRawUnsafe(`
      CREATE FUNCTION m4t14_reject_insert() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF NEW."bodyText" LIKE 'M4-T14 isolated database failure %' THEN
          RAISE EXCEPTION 'isolated m4t14 insert failure';
        END IF;
        RETURN NEW;
      END; $$`);
    const submissions: object[] = [];
    visitor.on('request', (request) => {
      if (matches(request, 'POST', VISITOR_API)) submissions.push(request.postDataJSON());
    });
    try {
      await db.$executeRawUnsafe(`
        CREATE TRIGGER m4t14_reject_insert BEFORE INSERT ON "ChatMessage"
        FOR EACH ROW EXECUTE FUNCTION m4t14_reject_insert()`);
      const [failed] = await Promise.all([
        waitResponse(visitor, 'POST', VISITOR_API), visitor.getByTestId('chat-send').click(),
      ]);
      expect(failed.status()).toBe(500);
      await expect(visitor.getByTestId('chat-send-error')).toBeVisible({ timeout: 15_000 });
      await expect(visitor.getByTestId('chat-receipt')).toHaveCount(0);
      await expect(visitor.getByLabel('Message', { exact: true })).toHaveValue(bodyText);
      expect(await db.chatMessage.count({ where: { bodyText } })).toBe(0);
    } finally {
      await db.$executeRawUnsafe('DROP TRIGGER IF EXISTS m4t14_reject_insert ON "ChatMessage"');
      await db.$executeRawUnsafe('DROP FUNCTION m4t14_reject_insert()');
    }
    const [saved] = await Promise.all([
      waitResponse(visitor, 'POST', VISITOR_API), visitor.getByTestId('chat-retry').click(),
    ]);
    expect([200, 201]).toContain(saved.status());
    const received = await visitorReceipt(visitor, saved);
    expect(submissions.length).toBeGreaterThan(1);
    for (const submission of submissions) expect(submission).toEqual(submissions[0]);

    await login(operator, 'SALES');
    await openInbox(operator);
    await openThread(operator, received.conversationId);
    const message = operator.locator('[data-chat-seq="1"]');
    await expect(message.getByText('Email notification: Queued', { exact: true })).toBeVisible();
    const cron = await operator.request.post('/api/admin/cron/operations', {
      headers: { Authorization: 'Bearer ' + process.env.CRON_SECRET },
      data: { jobKey: 'chat-notifications' },
    });
    expect(cron.status()).toBe(200);
    const expected = process.env.M4T14_EXPECT_NOTIFICATION_FAILED === '1' ? 'FAILED' : 'DISABLED';
    await expect(message.locator('[data-notification]')).toHaveAttribute('data-notification', expected, { timeout: 15_000 });
    await expect(message.getByText('Message received', { exact: true })).toBeVisible();
    await expect(operator.getByTestId('operator-chat-send')).toBeEnabled();
    await expect(visitor.getByTestId('chat-receipt')).toHaveAttribute('data-message-id', received.message.id);
    expect(await db.chatMessage.count({ where: { conversationId: received.conversationId } })).toBe(1);
    expect(await db.chatNotification.findUnique({ where: { messageId: received.message.id }, select: { status: true } }))
      .toEqual({ status: expected });
  } finally {
    await Promise.all([visitor.context().close(), operator.context().close()]);
  }
});

test('M4-T14 role revocation rejects the next UI reply and clears the thread', async ({ browser }) => {
  test.setTimeout(60_000);
  const viewport = VIEWPORTS[1];
  const visitor = await makePage(browser, viewport, '198.19.74.14');
  const operator = await makePage(browser, viewport, '198.19.74.15');
  try {
    const received = await createThread(visitor, 'Can I collect the packaging samples in person?');
    const userId = await login(operator, 'SALES');
    await openInbox(operator);
    // A denied read clears the thread and cancels its in-flight reply. Finish
    // the initial read before revoking the role so this case observes the send.
    const [read] = await Promise.all([
      waitResponse(operator, 'POST', INBOX_API + '/' + received.conversationId + '/read'),
      openThread(operator, received.conversationId),
    ]);
    expect(read.status()).toBe(200);
    expect(read.request().postDataJSON()).toEqual({ lastReadSeq: 1 });
    const cursor = await db.chatReadCursor.findUniqueOrThrow({
      where: { conversationId_userId: { conversationId: received.conversationId, userId } },
    });
    expect(cursor.lastReadSeq).toBe(1);
    await operator.getByLabel('Reply message', { exact: true }).fill('This reply must be rejected.');
    const endpoint = INBOX_API + '/' + received.conversationId + '/messages';
    const denied = waitResponse(operator, 'POST', endpoint);
    await db.$transaction(async (tx) => {
      await tx.$queryRaw`SELECT "id" FROM "User" WHERE "id" = ${userId} FOR UPDATE`;
      await Promise.all([
        operator.waitForRequest((request) => matches(request, 'POST', endpoint)),
        operator.getByTestId('operator-chat-send').click(),
      ]);
      await tx.user.update({ where: { id: userId }, data: { role: 'EDITOR' } });
    });
    const response = await denied;
    expect(response.status()).toBe(403);
    await expect(operator.getByText(received.message.bodyText, { exact: true })).toHaveCount(0);
    await expect(operator.getByTestId('operator-chat-send')).toHaveCount(0);
    await expect(operator.getByTestId('admin-chat-link')).toHaveCount(0);
    const next = await operator.request.post(endpoint, {
      headers: { Origin: BASE }, data: { clientMessageId: randomUUID(), bodyText: 'Still forbidden.' },
    });
    expect(next.status()).toBe(403);
    expect(await next.json()).toMatchObject({ error: 'forbidden' });
    expect(await db.chatMessage.count({ where: { conversationId: received.conversationId } })).toBe(1);
  } finally {
    await Promise.all([visitor.context().close(), operator.context().close()]);
  }
});
