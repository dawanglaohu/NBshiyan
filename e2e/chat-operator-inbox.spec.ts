import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { PrismaClient, type Role } from '@prisma/client';
import { test as base, expect, type BrowserContext, type Locator, type Page } from '@playwright/test';
import { authenticator } from 'otplib';
import {
  AdminChatSyncDTOSchema,
  MessageReceivedDTOSchema,
} from '../src/lib/contracts/chat';
import { IdSchema } from '../src/lib/contracts/common';
import { BASE } from '../scripts/base-url';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { RUN_AUTH_TOTP } from './run-auth';
import { readResponseJson } from './fixtures';
import { INBOX_API, inboxDTO, openInbox, watchInbox } from './operator-inbox';

const VISITOR_API = '/api/chat/conversations';
const PASSWORD = 'm4t6-e2e-Passw0rd!';
const TALL_MESSAGE = Array(84).fill('More detail about the sample cartons.').join('\n');

type OpenPage = (ip: string, mobile?: boolean) => Promise<Page>;
const test = base.extend<{ openPage: OpenPage }>({
  openPage: async ({ browser }, providePageFactory) => {
    const contexts: BrowserContext[] = [];
    try {
      await providePageFactory(async (ip, mobile = false) => {
        const context = await browser.newContext({
          baseURL: BASE,
          viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 },
          isMobile: mobile,
          hasTouch: mobile,
          extraHTTPHeaders: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': ip },
        });
        contexts.push(context);
        await context.route((url) => url.origin !== BASE, (route) => route.abort());
        return context.newPage();
      });
    } finally {
      await Promise.all(contexts.map((context) => context.close()));
    }
  },
});

let db: PrismaClient;
test.beforeAll(() => {
  if (!process.env.DATABASE_URL || !process.env.ADMIN_TOTP_KEY) {
    throw new Error('M4-T6 requires the isolated E2E database and the Auth.js TOTP key');
  }
  db = new PrismaClient();
});
test.afterAll(async () => { await db?.$disconnect(); });

async function seedOperator(role: Role) {
  const email = 'm4t6-' + randomUUID().slice(0, 12) + '@example.test';
  execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
    env: {
      ...process.env, NODE_ENV: 'test', APP_ENV: 'test',
      ADMIN_SEED_EMAIL: email, ADMIN_SEED_NAME: 'M4-T6 operator',
      ADMIN_SEED_PASSWORD: PASSWORD, ADMIN_SEED_ROLE: role, ADMIN_SEED_TOTP_SECRET: RUN_AUTH_TOTP,
    },
    stdio: 'ignore',
  });
  return db.user.findUniqueOrThrow({ where: { email }, select: { id: true, email: true, role: true } });
}

async function openHome(page: Page) {
  await page.goto('/en', { waitUntil: 'domcontentloaded' });
  const banner = page.getByRole('region', { name: 'Cookie consent' });
  if (await banner.isVisible()) {
    await banner.getByRole('button', { name: 'Reject all', exact: true }).click();
    await expect(banner).toBeHidden();
  }
}

async function submitConsultation(page: Page, bodyText: string) {
  await openHome(page);
  await page.locator('.hero a[href*="/contact"]').first().click();
  await expect(page).toHaveURL(/\/en\/contact(?:\?.*)?$/);
  await page.getByTestId('contact-human-chat').click();
  await page.getByLabel('Message').fill(bodyText);
  const posted = page.waitForResponse((response) =>
    new URL(response.url()).pathname === VISITOR_API && response.request().method() === 'POST');
  await page.getByTestId('chat-send').click();
  const response = await posted;
  expect([200, 201]).toContain(response.status());
  await expect(page.getByTestId('chat-receipt')).toHaveAttribute('data-seq', '1');
  // The persisted receipt survives Chromium discarding the original response body.
  const id = IdSchema.parse(await page.getByTestId('chat-panel').getAttribute('data-conversation-id'));
  const saved = await db.chatMessage.findUniqueOrThrow({
    where: { conversationId_seq: { conversationId: id, seq: 1 } },
    select: { bodyText: true },
  });
  expect(saved.bodyText).toBe(bodyText);
  return id;
}

async function appendVisitor(page: Page, id: string, bodyText: string) {
  const response = await page.request.post(VISITOR_API + '/' + id + '/messages', {
    headers: { Origin: BASE }, data: { clientMessageId: randomUUID(), bodyText },
  });
  expect(response.ok()).toBe(true);
  return MessageReceivedDTOSchema.parse(await response.json()).message.seq;
}

async function enterCredentials(page: Page, user: Awaited<ReturnType<typeof seedOperator>>) {
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(user.email);
  await page.getByTestId('login-password').fill(PASSWORD);
  await page.getByTestId('login-totp').fill(authenticator.generate(RUN_AUTH_TOTP));
  await page.getByTestId('login-submit').click();
  await expect(page.getByTestId('admin-account-role')).toHaveText(user.role);
}

async function loginFromFooter(page: Page, user: Awaited<ReturnType<typeof seedOperator>>) {
  await openHome(page);
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login(?:\?.*)?$/);
  await enterCredentials(page, user);
}

function readPOST(page: Page, id: string) {
  return page.waitForResponse((response) =>
    new URL(response.url()).pathname === INBOX_API + '/' + id + '/read' &&
    response.request().method() === 'POST');
}

function watchReadTargets(page: Page, id: string) {
  const targets: number[] = [];
  page.on('request', (request) => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === INBOX_API + '/' + id + '/read') {
      targets.push(request.postDataJSON().lastReadSeq);
    }
  });
  return targets;
}

async function readCursor(id: string, userId: string) {
  const row = await db.chatReadCursor.findUnique({ where: { conversationId_userId: { conversationId: id, userId } } });
  return row?.lastReadSeq ?? 0;
}

function watchThread(page: Page, id: string, afterSeq: number) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.request().method() === 'GET' && response.status() === 200 &&
      url.pathname === INBOX_API + '/' + id && url.searchParams.get('afterSeq') === String(afterSeq);
  });
}

async function seedClosedPages(id: string) {
  const origin = await db.chatConversation.findUniqueOrThrow({ where: { id } });
  // Older closed rows guarantee a second page without consuming the visitor's creation quota.
  const older = new Date(origin.updatedAt.getTime() - 60_000);
  const rows = Array.from({ length: 26 }, () => ({
    id: randomUUID(), visitorSessionId: origin.visitorSessionId, clientConversationId: randomUUID(),
    createPayloadHash: 'm4t6-pagination-fixture', locale: 'en', status: 'CLOSED' as const, lastSeq: 1,
    createdAt: older, updatedAt: older, lastActivityAt: older, retainUntil: origin.retainUntil,
  }));
  await db.$transaction([
    db.chatConversation.createMany({ data: rows }),
    db.chatMessage.createMany({ data: rows.map(({ id: conversationId }) => ({
      id: randomUUID(), conversationId, seq: 1, sender: 'VISITOR' as const,
      clientMessageId: randomUUID(), payloadHash: 'm4t6-pagination-fixture', bodyText: 'Older closed consultation',
      createdAt: older,
    })) }),
  ]);
}

test('M4-T6 footer login, persisted inbox paging, unseen sequence and revocation stop', async ({ openPage }) => {
  test.setTimeout(90_000);
  const visitor = await openPage('198.19.64.1');
  const operator = await openPage('198.19.64.2');
  const body = 'What is the lead time for sample cartons?';
  const id = await submitConsultation(visitor, body);
  await seedClosedPages(id);
  const user = await seedOperator('ADMIN');
  await loginFromFooter(operator, user);
  const firstInbox = await openInbox(operator);
  expect(firstInbox.items.some((item) => item.id === id && item.lastReadSeq === 0)).toBe(true);
  await expect(operator.getByTestId('admin-chat-unread')).toHaveText(String(firstInbox.unreadTotal));

  const status = operator.getByLabel('Status', { exact: true });
  const filteredResponse = watchInbox(operator, (url) => url.searchParams.get('status') === 'CLOSED');
  await status.selectOption('CLOSED');
  const filtered = await inboxDTO(await filteredResponse);
  expect(filtered.items).toHaveLength(25);
  expect(filtered.items.every((item) => item.status === 'CLOSED')).toBe(true);
  expect(filtered.nextCursor).toBeTruthy();
  await expect(operator.getByTestId('chat-thread-link-' + id)).toHaveCount(0);

  const nextResponse = watchInbox(operator, (url) => url.searchParams.get('cursor') === filtered.nextCursor);
  await operator.getByRole('button', { name: 'Next', exact: true }).click();
  const next = await inboxDTO(await nextResponse);
  expect(next.items).toHaveLength(1);
  expect(filtered.items.some((item) => item.id === next.items[0].id)).toBe(false);
  await expect(operator.getByText('Page 2', { exact: true })).toBeVisible();
  const previousResponse = watchInbox(operator, (url) => url.searchParams.get('status') === 'CLOSED' && !url.searchParams.has('cursor'));
  await operator.getByRole('button', { name: 'Previous', exact: true }).click();
  expect((await inboxDTO(await previousResponse)).items.map((item) => item.id)).toEqual(filtered.items.map((item) => item.id));

  await status.selectOption('');
  const unreadResponse = watchInbox(operator, (url) => url.searchParams.get('unreadOnly') === 'true');
  await operator.getByLabel('Read state', { exact: true }).selectOption('true');
  expect((await inboxDTO(await unreadResponse)).items.some((item) => item.id === id)).toBe(true);
  const targets = watchReadTargets(operator, id);
  const synced = watchThread(operator, id, 0);
  const readFirst = readPOST(operator, id);
  await operator.getByTestId('chat-thread-link-' + id).click();
  await expect(operator).toHaveURL('/admin/inquiries?conversation=' + id);
  const thread = AdminChatSyncDTOSchema.parse(await readResponseJson(await synced, operator.context()));
  expect(thread.messages[0].bodyText).toBe(body);
  await expect(operator.getByText(body, { exact: true })).toBeVisible();
  await expect(operator.locator('[data-chat-seq="1"] strong')).toHaveText('Visitor');
  expect((await readFirst).status()).toBe(200);
  await expect.poll(() => readCursor(id, user.id)).toBe(1);

  expect(await appendVisitor(visitor, id, TALL_MESSAGE)).toBe(2);
  expect(await appendVisitor(visitor, id, 'This new message is below the viewport.')).toBe(3);
  const unseen = operator.getByText('This new message is below the viewport.', { exact: true });
  await expect(unseen).toBeAttached();
  expect(await unseen.evaluate((node) => node.getBoundingClientRect().top >= innerHeight)).toBe(true);
  await expect.poll(() => readCursor(id, user.id)).toBe(2);
  expect(Math.max(...targets)).toBe(2);

  const chatRequests: string[] = [];
  operator.on('request', (request) => {
    const { pathname } = new URL(request.url());
    if (request.method() === 'GET' && (pathname === INBOX_API || pathname === INBOX_API + '/' + id)) {
      chatRequests.push(pathname);
    }
  });
  const denied = operator.waitForResponse((response) => {
    const { pathname } = new URL(response.url());
    return response.request().method() === 'GET' && response.status() === 403 && (pathname === INBOX_API || pathname === INBOX_API + '/' + id);
  });
  await db.user.update({ where: { id: user.id }, data: { role: 'EDITOR' } });
  expect(await readResponseJson(await denied, operator.context())).toMatchObject({ error: 'forbidden' });
  await expect(operator.getByText(body, { exact: true })).toHaveCount(0);
  await expect(operator.getByTestId('admin-chat-link')).toHaveCount(0);
  const afterDenial = chatRequests.length;
  // Observe one complete 3 s polling interval after the authorization failure.
  await operator.waitForTimeout(3400);
  expect(chatRequests).toHaveLength(afterDenial);
  expect(await readCursor(id, user.id)).toBe(2);
});

async function bodyCoveredBy(body: Locator, selector: string) {
  return body.evaluate((node, cover) => {
    const rect = node.getBoundingClientRect();
    return Boolean(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)?.closest(cover));
  }, selector);
}

async function scrollBodyTo(body: Locator, top: number) {
  await body.evaluate((node, desiredTop) => {
    window.scrollTo(0, window.scrollY + node.getBoundingClientRect().top - desiredTop);
  }, top);
}

test('M4-T6 mobile drawer and sticky header cannot acknowledge occluded bodies', async ({ openPage }) => {
  test.setTimeout(90_000);
  const visitor = await openPage('198.19.64.3');
  const operator = await openPage('198.19.64.4', true);
  const body = 'Mobile sample carton consultation.';
  const id = await submitConsultation(visitor, body);
  const user = await seedOperator('SALES');
  await loginFromFooter(operator, user);
  await openInbox(operator, true);
  for (const label of ['Status', 'Read state']) {
    const filter = operator.getByLabel(label, { exact: true });
    await expect(filter).toHaveCSS('border-top', '2px solid rgb(0, 0, 0)');
    await expect(filter).toHaveCSS('border-radius', '0px');
    await expect(filter).toHaveCSS('box-shadow', 'none');
    const bounds = await filter.boundingBox();
    expect(bounds?.height).toBeGreaterThanOrEqual(44);
    expect(bounds?.width).toBeGreaterThanOrEqual(44);
  }
  const targets = watchReadTargets(operator, id);
  const shell = operator.locator('.adm');
  const menu = operator.locator('.adm-menu');
  const close = operator.locator('.adm-nav-close');

  let releasePage!: () => void;
  const releaseFirst = new Promise<void>((resolve) => { releasePage = resolve; });
  let inboxFetched!: () => void;
  const fetched = new Promise<void>((resolve) => { inboxFetched = resolve; });
  await operator.route((url) => url.pathname === INBOX_API + '/' + id &&
    url.searchParams.get('afterSeq') === '0', async (route) => {
    // Delay delivery of the original server response until the real drawer is open.
    const response = await route.fetch();
    inboxFetched();
    await releaseFirst;
    await route.fulfill({ response });
  }, { times: 1 });
  try {
    await operator.getByTestId('chat-thread-link-' + id).tap();
    await expect(operator).toHaveURL('/admin/inquiries?conversation=' + id);
    await fetched;
    await menu.tap();
    await expect(shell).toHaveAttribute('data-nav', 'open');
  } finally {
    releasePage();
  }
  const first = operator.getByText(body, { exact: true });
  await expect(first).toBeAttached();
  await expect.poll(() => bodyCoveredBy(first, '.adm-side, .adm-scrim')).toBe(true);
  await watchThread(operator, id, 1);
  expect(targets).toEqual([]);
  expect(await readCursor(id, user.id)).toBe(0);

  const openedRead = readPOST(operator, id);
  await close.tap();
  await expect(shell).toHaveAttribute('data-nav', 'closed');
  const firstRead = await openedRead;
  expect(firstRead.status()).toBe(200);
  // Confirm the committed cursor without issuing a second read POST.
  const snapshot = await operator.request.get(INBOX_API + '/' + id + '?afterSeq=1');
  expect(snapshot.status()).toBe(200);
  expect(AdminChatSyncDTOSchema.parse(await snapshot.json()).read.lastReadSeq).toBe(1);
  await expect.poll(() => readCursor(id, user.id)).toBe(1);
  expect(targets).toEqual([1]);

  await menu.tap();
  await expect(shell).toHaveAttribute('data-nav', 'open');
  const secondBody = 'A short body behind the top bar.';
  expect(await appendVisitor(visitor, id, secondBody)).toBe(2);
  expect(await appendVisitor(visitor, id, TALL_MESSAGE)).toBe(3);
  const second = operator.getByText(secondBody, { exact: true });
  await expect(operator.locator('[data-chat-seq="3"]')).toBeAttached();
  await scrollBodyTo(second, 8);
  await close.tap();
  await expect(shell).toHaveAttribute('data-nav', 'closed');
  await expect.poll(() => bodyCoveredBy(second, '.adm-top')).toBe(true);
  await watchThread(operator, id, 3);
  expect(await readCursor(id, user.id)).toBe(1);
  expect(targets).toEqual([1]);

  const uncoveredRead = readPOST(operator, id);
  await scrollBodyTo(second, 92);
  await expect.poll(() => bodyCoveredBy(second, '.adm-top')).toBe(false);
  const laterRead = await uncoveredRead;
  expect(laterRead.status()).toBe(200);
  await expect.poll(() => readCursor(id, user.id)).toBeGreaterThanOrEqual(2);
});

test('M4-T6 role-safe login returns to the original conversation or the safe default', async ({ openPage }) => {
  test.setTimeout(90_000);
  const visitor = await openPage('198.19.64.5');
  const body = 'Keep this original conversation after signing in.';
  const id = await submitConsultation(visitor, body);
  const original = '/admin/chat/' + id;
  const cases = [
    { role: 'ADMIN', ip: '198.19.64.6', target: original, expected: original },
    { role: 'SALES', ip: '198.19.64.7', target: original, expected: original },
    { role: 'EDITOR', ip: '198.19.64.8', target: original, expected: '/admin/stats' },
    { role: 'SALES', ip: '198.19.64.9', target: original + '/extra', expected: '/admin/stats' },
  ] as const;
  for (const { role, ip, target, expected } of cases) {
    const operator = await openPage(ip);
    const user = await seedOperator(role);
    if (expected === original) await operator.goto(original);
    else await operator.goto('/admin-login?callbackUrl=' + encodeURIComponent(target));
    await expect(operator).toHaveURL(/\/admin-login(?:\?.*)?$/);
    await expect(operator.getByTestId('login-card')).toHaveAttribute('data-callback', target === original ? original : '/admin/stats');
    await enterCredentials(operator, user);
    await expect(operator).toHaveURL(expected);
    if (expected === original) await expect(operator.getByText(body, { exact: true })).toBeVisible();
    else await expect(operator.getByRole('heading', { level: 1, name: '数据看板' })).toBeVisible();
    await operator.close();
  }
});
