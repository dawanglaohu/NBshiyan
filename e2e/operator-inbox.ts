import { expect, type Page, type Response } from '@playwright/test';
import { ChatSummaryPageDTOSchema } from '../src/lib/contracts/chat';

export const INBOX_API = '/api/admin/chat/conversations';

export async function watchInbox(page: Page, matches: (url: URL) => boolean = () => true) {
  const request = await page.waitForEvent('requestfinished', (candidate) => {
    const url = new URL(candidate.url());
    return candidate.method() === 'GET' && url.pathname === INBOX_API &&
      url.searchParams.get('limit') === '25' && matches(url);
  });
  const response = await request.response();
  if (!response) throw new Error('Completed inbox request has no response');
  return response;
}

export async function inboxDTO(response: Response) {
  expect(response.status()).toBe(200);
  return ChatSummaryPageDTOSchema.parse(await response.json());
}

export async function openInbox(page: Page, mobile = false) {
  if (mobile) await page.locator('.adm-menu').tap();
  const link = page.getByTestId('admin-chat-link');
  await (mobile ? link.tap() : link.click());
  await page.waitForURL((url) => url.pathname === '/admin/inquiries');
  // Read a completed poll after the initial snapshot has reached the DOM.
  await page.locator('.operator-chat-list')
    .or(page.getByText('No conversations match these filters.', { exact: true }))
    .waitFor({ state: 'visible' });
  return inboxDTO(await watchInbox(page));
}
