import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { PrismaClient } from '@prisma/client';
import { expect, test, type Browser, type Locator, type Page, type Request, type Route } from '@playwright/test';
import { authenticator } from 'otplib';
import {
  AdminChatSyncDTOSchema,
  ChatSummaryPageDTOSchema,
  ChatSyncDTOSchema,
  ConversationCreateRequestSchema,
  ConversationReceivedDTOSchema,
} from '../src/lib/contracts/chat';
import { BASE } from '../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { INBOX_API } from './operator-inbox';
import { RUN_AUTH_TOTP } from './run-auth';
import { readResponseJson } from './fixtures';

const VISITOR_API = '/api/chat/conversations';
const SLUG = 'corrugated-boxes';
const VIEWPORTS = [
  { width: 1920, height: 1080, locale: 'en' },
  { width: 1440, height: 900, locale: 'ru' },
  { width: 390, height: 844, locale: 'ru' },
] as const;
type Viewport = typeof VIEWPORTS[number];
let db: PrismaClient;

test.beforeAll(() => {
  const url = new URL(process.env.DATABASE_URL ?? '');
  if (url.protocol !== 'postgresql:' || !['127.0.0.1', 'localhost'].includes(url.hostname) ||
      url.pathname !== '/m2t8_e2e_product_contact') {
    throw new Error('Run product-contact against an isolated local e2e database');
  }
  db = new PrismaClient();
});

test.afterAll(async () => { await db?.$disconnect(); });

const isRequest = (request: Request, method: string, pathname: string) =>
  request.method() === method && new URL(request.url()).pathname === pathname;

function responseFor(page: Page, method: string, pathname: string) {
  return page.waitForResponse((response) => isRequest(response.request(), method, pathname));
}

/**
 * 在 Playwright Node 侧对 POST 接口建立一次性纯透传观察器（route.fetch + 原样 fulfill），
 * 在交还页面前于 Node 侧读取真实响应字节并解析 JSON。
 * 规避 Chromium 在 Cache-Control: private, no-store + Transfer-Encoding: chunked +
 * response.body.getReader() 叠加主线程/WebGL 负载时将 200 响应误标为 net::ERR_ABORTED，
 * 导致 CDP Network.getResponseBody 报 No data found for resource with given identifier。
 */
async function observePostJson(page: Page, pathname: string, trigger: () => Promise<void>) {
  let resolveCaptured!: (entry: { status: number; postData: unknown; json: unknown }) => void;
  let rejectCaptured!: (error: unknown) => void;
  const captured = new Promise<{ status: number; postData: unknown; json: unknown }>((resolve, reject) => {
    resolveCaptured = resolve;
    rejectCaptured = reject;
  });
  let handled = false;
  const matcher = (url: URL) => url.origin === BASE && url.pathname === pathname;
  const handler = async (route: Route) => {
    const request = route.request();
    if (handled || request.method() !== 'POST') {
      await route.fallback();
      return;
    }
    handled = true;
    try {
      const upstream = await route.fetch();
      const rawBody = await upstream.body();
      let json: unknown;
      try {
        json = JSON.parse(rawBody.toString('utf8'));
      } catch (error) {
        await route.fulfill({ response: upstream, body: rawBody });
        rejectCaptured(error);
        return;
      }
      await route.fulfill({ response: upstream, body: rawBody });
      resolveCaptured({ status: upstream.status(), postData: request.postDataJSON(), json });
    } catch (error) {
      rejectCaptured(error);
      try { await route.abort('failed'); } catch { /* ignore when page is already closing */ }
    }
  };
  await page.route(matcher, handler);
  try {
    const [result] = await Promise.all([captured, trigger()]);
    return result;
  } finally {
    await page.unroute(matcher, handler);
  }
}

async function pageFor(browser: Browser, { width, height, locale }: Viewport, edgeAddress: number) {
  const context = await browser.newContext({
    baseURL: BASE, viewport: { width, height }, isMobile: width === 390, hasTouch: width === 390,
    locale: locale === 'ru' ? 'ru-RU' : 'en-US',
    extraHTTPHeaders: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.19.88.' + edgeAddress },
  });
  await context.route((url) => url.origin !== BASE, (route) => route.abort());
  return context.newPage();
}

async function rejectAnalytics(page: Page, locale: Viewport['locale']) {
  await page.goto('/' + locale, { waitUntil: 'domcontentloaded' });
  const reject = page.getByRole('button', { name: locale === 'ru' ? 'Отклонить все' : 'Reject all', exact: true });
  await expect(reject).toBeVisible();
  const [consent] = await Promise.all([responseFor(page, 'POST', '/api/analytics/consent'), reject.click()]);
  expect(consent.status()).toBe(200);
  await expect(reject).toBeHidden();
}

async function catalog(page: Page, locale: Viewport['locale']) {
  await rejectAnalytics(page, locale);
  await page.locator('.hero a[href$="/products"]').click();
  await expect(page).toHaveURL('/' + locale + '/products');
  await expect(page.locator('article#' + SLUG)).toBeVisible();
  return page.getByTestId('chat-product').and(page.locator('[data-slug="' + SLUG + '"]'));
}

async function click(locator: Locator, page: Page) {
  if (page.viewportSize()?.width === 390) await locator.tap();
  else await locator.click();
}

async function openChat(page: Page, button: Locator) {
  const [response] = await Promise.all([responseFor(page, 'POST', '/api/chat/session'), click(button, page)]);
  expect(response.ok()).toBe(true);
  await expect(page.getByTestId('chat-panel')).toHaveAttribute('data-status', 'ready');
}

async function loginOperator(page: Page) {
  const email = 'm2t8-' + randomUUID().slice(0, 12) + '@example.test';
  const password = 'M2T8-local-Example-Passw0rd!';
  execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
    env: {
      ...process.env, NODE_ENV: 'test', APP_ENV: 'test', ADMIN_SEED_EMAIL: email,
      ADMIN_SEED_NAME: 'Packaging specialist', ADMIN_SEED_PASSWORD: password,
      ADMIN_SEED_ROLE: 'SALES', ADMIN_SEED_TOTP_SECRET: RUN_AUTH_TOTP,
    },
    stdio: 'ignore',
  });
  await rejectAnalytics(page, 'en');
  await page.getByTestId('footer-admin-login').click();
  await page.waitForURL(/\/admin-login(?:\?.*)?$/, { waitUntil: 'load' });
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(email);
  await page.getByTestId('login-password').fill(password);
  await page.getByTestId('login-totp').fill(authenticator.generate(RUN_AUTH_TOTP));
  await page.getByTestId('login-submit').click();
  await expect(page.getByTestId('admin-account-role')).toHaveText('SALES');
  return db.user.findUniqueOrThrow({ where: { email }, select: { id: true } });
}

async function inbox(page: Page, id: string) {
  if (page.viewportSize()?.width === 390) await page.locator('.adm-menu').tap();
  const [response] = await Promise.all([
    responseFor(page, 'GET', INBOX_API), page.getByRole('link', { name: /在线客服/ }).click(),
  ]);
  await expect(page).toHaveURL('/admin/inquiries');
  const summaries = ChatSummaryPageDTOSchema.parse(await readResponseJson(response, page.context()));
  expect(summaries.items.filter((item) => item.id === id)).toEqual([expect.objectContaining({ productSlug: SLUG })]);
  const row = page.getByTestId('chat-thread-link-' + id);
  await expect(row).toHaveCount(1);
  await expect(row).toBeVisible();
  return row;
}

async function openThread(page: Page, id: string, row: Locator) {
  const [response] = await Promise.all([responseFor(page, 'GET', INBOX_API + '/' + id), row.click()]);
  const thread = AdminChatSyncDTOSchema.parse(await readResponseJson(response, page.context()));
  expect(thread.conversation.productSlug).toBe(SLUG);
  return thread;
}

async function density(page: Page) {
  const source = await readFile('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
  const result = await page.evaluate((source) => {
    const probe = new Function(source + '\nreturn densityProbe;')();
    return probe({ type: 'work', density: 7, gutter: 16, gap: 16, pad: 16, main: '.operator-chat-workspace, .operator-chat', rail: '.adm-side' });
  }, source);
  expect(result.overflowX).toBe(0);
  if (page.viewportSize()!.width > 390) expect(result.verdict.pass, JSON.stringify(result.verdict)).toBe(true);
  return result;
}

async function style(locator: Locator) {
  const result = await locator.evaluate((element) => {
    const css = getComputedStyle(element);
    const box = element.getBoundingClientRect();
    return { border: css.borderTop, radius: css.borderRadius, shadow: css.boxShadow, width: box.width, height: box.height };
  });
  expect(result).toMatchObject({ border: '2px solid rgb(0, 0, 0)', radius: '0px', shadow: 'none' });
  return result;
}

async function assertNoAnalytics(page: Page, requests: Request[]) {
  const cookies = await page.context().cookies();
  expect(cookies.find(({ name }) => name === 'pj_analytics')).toBeUndefined();
  const chatCookie = cookies.find(({ name }) => name === 'pj_chat');
  expect(chatCookie).toMatchObject({ path: '/api/chat', httpOnly: true });
  const storage = await page.evaluate(() => ({ ...localStorage, ...sessionStorage }));
  expect(Object.keys(storage).some((key) => /pj-analytics|browserId|browserHash|analyticsId/i.test(key))).toBe(false);
  const paths = requests.map((request) => new URL(request.url()));
  expect(paths.filter(({ pathname }) => pathname.startsWith('/api/analytics/')).map(({ pathname }) => pathname))
    .toEqual(['/api/analytics/consent']);
  expect(paths.filter(({ pathname, hostname }) =>
    /tawk|intercom|crisp\.chat|zendesk/i.test(hostname) || /\/api\/(ai|assistant|generate|completion|bot)(\/|$)/i.test(pathname))).toEqual([]);
  expect(paths.filter(({ pathname }) => pathname.startsWith('/api/chat/') &&
    !/^\/api\/chat\/(session|conversations(?:\/[^/]+(?:\/read)?)?)$/.test(pathname))).toEqual([]);
  expect(requests.filter((request) => request.resourceType() === 'script' && new URL(request.url()).origin !== BASE)).toEqual([]);
  return storage;
}

for (const [index, viewport] of VIEWPORTS.entries()) {
  test('M2-T8 real product consultation and human reply ' + viewport.locale + ' ' + viewport.width, async ({ browser }) => {
    test.setTimeout(210_000);
    const visitor = await pageFor(browser, viewport, index * 2 + 1);
    const operator = await pageFor(browser, viewport, index * 2 + 2);
    const requests: Request[] = [];
    visitor.on('request', (request) => requests.push(request));
    const folder = process.env.M2T8_EVIDENCE_DIR && path.join(process.env.M2T8_EVIDENCE_DIR, String(viewport.width));
    if (folder) await mkdir(folder, { recursive: true });
    async function capture(page: Page, name: string) {
      if (folder) {
        await page.evaluate(() => document.fonts.ready.then(() => true));
        await page.screenshot({ path: path.join(folder, name + '.png'), animations: 'disabled' });
      }
    }
    const visitorText = viewport.locale === 'ru' ? 'Можно заказать 500 коробок с логотипом?' : 'Can I order 500 boxes with our logo?';
    const replyText = viewport.locale === 'ru' ? 'Да. Напишите размеры коробки, и я подготовлю расчёт.' : 'Yes. Send me the dimensions and I can prepare a quote.';
    try {
      const entry = await catalog(visitor, viewport.locale);
      expect(requests.filter((r) => new URL(r.url()).pathname.startsWith('/api/chat/'))).toEqual([]);
      expect((await visitor.context().cookies()).some(({ name }) => name === 'pj_chat')).toBe(false);
      await entry.scrollIntoViewIfNeeded();
      const buttonStyle = await style(entry);
      expect(buttonStyle.height).toBeGreaterThanOrEqual(viewport.width === 390 ? 44 : 36);
      const name = await visitor.locator('article#' + SLUG + ' h2').innerText();
      await capture(visitor, '00-product-card');
      const actor = await loginOperator(operator);
      await openChat(visitor, entry);
      await expect(visitor.getByTestId('chat-panel').getByRole('heading')).toContainText(name);
      await expect(visitor.getByTestId('chat-panel')).toBeFocused();
      await expect(visitor.getByTestId('chat-receipt')).toHaveCount(0);
      await visitor.getByTestId('chat-message').fill(visitorText);
      await capture(visitor, '01-product-draft');
      const created = await observePostJson(visitor, VISITOR_API, () => click(visitor.getByTestId('chat-send'), visitor));
      expect(created.status).toBe(200);
      const submitted = ConversationCreateRequestSchema.parse(created.postData);
      expect(submitted).toMatchObject({ locale: viewport.locale, bodyText: visitorText, productSlug: SLUG, sourcePath: '/' + viewport.locale + '/products' });
      const received = ConversationReceivedDTOSchema.parse(created.json);
      expect(received.duplicate).toBe(false);
      const id = received.conversationId;
      const receipt = visitor.getByTestId('chat-receipt');
      await expect(receipt).toHaveAttribute('data-message-id', received.message.id);
      await expect(receipt).toHaveAttribute('data-seq', '1');
      await expect(receipt).toHaveAttribute('data-received-at', received.receivedAt);
      await expect(visitor.locator('[data-sender="OPERATOR"]')).toHaveCount(0);
      const stored = await db.chatConversation.findUniqueOrThrow({
        where: { id }, include: { messages: true },
      });
      expect(stored).toMatchObject({ productSlug: SLUG, sourcePath: submitted.sourcePath, clientConversationId: submitted.clientConversationId });
      expect(stored.messages).toEqual([expect.objectContaining({
        id: received.message.id, seq: 1, clientMessageId: submitted.clientMessageId, bodyText: visitorText,
      })]);
      expect(await db.chatNotification.findMany({ where: { conversationId: id } }))
        .toEqual([expect.objectContaining({ messageId: received.message.id })]);
      await capture(visitor, '02-visitor-received');

      const row = await inbox(operator, id);
      const inboxDensity = await density(operator);
      await capture(operator, '03-operator-inbox');
      const original = await openThread(operator, id, row);
      expect(original.messages).toEqual([received.message]);
      expect(original.notifications).toEqual([expect.objectContaining({ messageId: received.message.id })]);
      const replyBox = operator.getByRole('textbox', { name: 'Reply message' });
      await replyBox.fill(replyText);
      expect(await style(replyBox)).toBeDefined();
      const sendReply = operator.getByTestId('operator-chat-send');
      const replyStyle = await style(sendReply);
      if (viewport.width === 390) expect(replyStyle.height).toBeGreaterThanOrEqual(44);
      await sendReply.scrollIntoViewIfNeeded();
      const threadDensity = await density(operator);
      await capture(operator, '04-operator-draft');
      const [replyResponse] = await Promise.all([
        responseFor(operator, 'POST', INBOX_API + '/' + id + '/messages'), click(sendReply, operator),
      ]);
      expect([200, 201]).toContain(replyResponse.status());
      const reply = await db.chatMessage.findFirstOrThrow({ where: { conversationId: id, seq: 2 } });
      expect(reply).toMatchObject({ bodyText: replyText, sender: 'OPERATOR', authorId: actor.id });
      const visitorReply = visitor.locator('[data-sender="OPERATOR"][data-message-id="' + reply.id + '"]');
      await expect(visitorReply).toContainText(replyText, { timeout: 15_000 });
      const visitorSync = ChatSyncDTOSchema.parse(await (await visitor.request.get(VISITOR_API + '/' + id + '?afterSeq=0')).json());
      const operatorSync = AdminChatSyncDTOSchema.parse(await (await operator.request.get(INBOX_API + '/' + id + '?afterSeq=0')).json());
      expect(visitorSync.messages).toEqual(operatorSync.messages);
      expect(visitorSync.messages.map(({ id }) => id)).toEqual([received.message.id, reply.id]);
      await expect(receipt).toHaveAttribute('data-message-id', received.message.id);
      await visitorReply.scrollIntoViewIfNeeded();
      await capture(visitor, '05-visitor-reply');
      expect(await visitor.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
      const panelStyle = await style(visitor.getByTestId('chat-panel'));
      const storage = await assertNoAnalytics(visitor, requests);
      expect(JSON.stringify(storage)).not.toContain(visitorText);
      if (folder) await writeFile(path.join(folder, 'proof.json'), JSON.stringify({
        viewport, submitted, received, replyId: reply.id, buttonStyle, panelStyle, replyStyle, inboxDensity, threadDensity,
        visitorNetwork: requests.filter((request) => new URL(request.url()).pathname.startsWith('/api/'))
          .map((request) => [request.method(), new URL(request.url()).pathname]),
      }, null, 2));
      if (viewport.locale === 'en') {
        const launcher = visitor.getByRole('button', { name: 'Open live chat', exact: true });
        await launcher.press('Enter');
        const floating = visitor.getByRole('region', { name: 'Live chat', exact: true });
        await expect(floating).toBeVisible();
        await expect(visitor.locator('[data-testid="chat-panel"]:visible')).toHaveCount(1);
        await entry.click();
        await expect(floating).toBeHidden();
        await expect(visitor.locator('[data-testid="chat-panel"]:visible').getByRole('heading')).toContainText(name);
      }
    } finally {
      await Promise.all([visitor.context().close(), operator.context().close()]);
    }
  });
}

test('M2-T8 lost response reuses the first receipt after closing and changing cards', async ({ browser }) => {
  test.setTimeout(180_000);
  const visitor = await pageFor(browser, VIEWPORTS[2], 11);
  const operator = await pageFor(browser, VIEWPORTS[0], 12);
  const requests: Request[] = [];
  visitor.on('request', (request) => requests.push(request));
  try {
    const entry = await catalog(visitor, 'ru');
    await openChat(visitor, entry);
    const editor = visitor.getByTestId('chat-message');
    const bodyText = 'Тест доставки: коробки с печатью ' + randomUUID();
    await editor.fill(bodyText);
    const replays: Array<ReturnType<typeof ConversationReceivedDTOSchema.parse>> = [];
    let loseResponse = true;
    await visitor.route('**' + VISITOR_API, async (route) => {
      const response = await route.fetch();
      replays.push(ConversationReceivedDTOSchema.parse(await response.json()));
      if (loseResponse) await route.abort('failed');
      else await route.fulfill({ response });
    });
    await click(visitor.getByTestId('chat-send'), visitor);
    await expect(visitor.getByTestId('chat-send-error')).toContainText('Ожидает подтверждения', { timeout: 20_000 });
    await expect(visitor.getByTestId('chat-receipt')).toHaveCount(0);
    await expect(editor).toHaveValue(bodyText);
    expect(await db.chatMessage.count({ where: { bodyText } })).toBe(1);
    const first = replays[0];
    expect(first.duplicate).toBe(false);

    await click(visitor.getByTestId('chat-close'), visitor);
    await expect(entry).toBeFocused();
    const other = visitor.getByTestId('chat-product').and(visitor.locator('[data-slug="gift-boxes"]'));
    await openChat(visitor, other);
    await expect(editor).toHaveValue('');
    await editor.fill('Отдельный черновик для другого изделия');
    await visitor.keyboard.press('Escape');
    await expect(other).toBeFocused();
    await openChat(visitor, entry);
    await expect(visitor.getByTestId('chat-panel')).toHaveCount(1);
    await expect(editor).toHaveValue(bodyText);
    await expect(editor).not.toBeEditable();
    const storage = await assertNoAnalytics(visitor, requests);
    expect(JSON.stringify(storage)).not.toContain(bodyText);
    loseResponse = false;
    const [retry] = await Promise.all([responseFor(visitor, 'POST', VISITOR_API), click(visitor.getByTestId('chat-retry'), visitor)]);
    expect(retry.status()).toBe(200);
    expect(ConversationReceivedDTOSchema.parse(await retry.json())).toEqual({ ...first, duplicate: true });
    await expect(visitor.getByTestId('chat-receipt')).toHaveAttribute('data-message-id', first.message.id);
    const payloads = requests.filter((r) => isRequest(r, 'POST', VISITOR_API)).map((r) => r.postDataJSON());
    expect(payloads.length).toBeGreaterThan(1);
    expect(payloads.every((payload) => JSON.stringify(payload) === JSON.stringify(payloads[0]))).toBe(true);
    expect(payloads[0]).toMatchObject({ productSlug: SLUG, sourcePath: '/ru/products' });
    expect(await db.chatConversation.count({ where: { clientConversationId: payloads[0].clientConversationId } })).toBe(1);
    expect(await db.chatNotification.count({ where: { conversationId: first.conversationId } })).toBe(1);
    expect(await db.chatMessage.count({ where: { conversationId: first.conversationId } })).toBe(1);
    await loginOperator(operator);
    const row = await inbox(operator, first.conversationId);
    const thread = await openThread(operator, first.conversationId, row);
    expect(thread.messages).toEqual([first.message]);
    expect(thread.notifications).toEqual([expect.objectContaining({ messageId: first.message.id })]);
  } finally {
    await Promise.all([visitor.context().close(), operator.context().close()]);
  }
});

test('M2-T8 real database rejection has no receipt and retains the draft until manual retry', async ({ browser }) => {
  test.setTimeout(150_000);
  const visitor = await pageFor(browser, VIEWPORTS[0], 13);
  const editor = visitor.getByTestId('chat-message');
  const bodyText = 'M2T8 simulated constraint rejection ' + randomUUID();
  try {
    const entry = await catalog(visitor, 'en');
    await openChat(visitor, entry);
    await editor.fill(bodyText);
    await db.$executeRaw`ALTER TABLE "ChatMessage" ADD CONSTRAINT m2t8_test_insert CHECK ("bodyText" NOT LIKE 'M2T8 simulated constraint rejection %') NOT VALID`;
    try {
      const [failed] = await Promise.all([responseFor(visitor, 'POST', VISITOR_API), visitor.getByTestId('chat-send').click()]);
      expect(failed.status()).toBe(500);
      await expect(visitor.getByTestId('chat-send-error')).toBeVisible({ timeout: 65_000 });
      const payload = ConversationCreateRequestSchema.parse(failed.request().postDataJSON());
      expect(await db.chatConversation.count({ where: { clientConversationId: payload.clientConversationId } })).toBe(0);
      expect(await db.chatMessage.count({ where: { bodyText } })).toBe(0);
      await expect(visitor.getByTestId('chat-receipt')).toHaveCount(0);
      await expect(editor).toHaveValue(bodyText);
    } finally {
      await db.$executeRaw`ALTER TABLE "ChatMessage" DROP CONSTRAINT m2t8_test_insert`;
    }
    const saved = await observePostJson(visitor, VISITOR_API, () => visitor.getByTestId('chat-retry').click());
    expect(saved.status).toBe(200);
    expect(ConversationReceivedDTOSchema.parse(saved.json).duplicate).toBe(false);
    await expect(visitor.getByTestId('chat-receipt')).toHaveAttribute('data-seq', '1');
    expect(await db.chatMessage.count({ where: { bodyText } })).toBe(1);
  } finally {
    await visitor.context().close();
  }
});
