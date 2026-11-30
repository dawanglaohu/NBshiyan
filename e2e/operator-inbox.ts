import { expect, type Page, type Response } from '@playwright/test';
import { ChatSummaryPageDTOSchema } from '../src/lib/contracts/chat';

export const INBOX_API = '/api/admin/chat/conversations';

export function watchInbox(page: Page, matches: (url: URL) => boolean = () => true) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.request().method() === 'GET' && url.pathname === INBOX_API &&
      url.searchParams.get('limit') === '25' && matches(url);
  });
}

export async function inboxDTO(response: Response) {
  expect(response.status()).toBe(200);
  return ChatSummaryPageDTOSchema.parse(await response.json());
}

export async function openInbox(page: Page, mobile = false) {
  if (mobile) await page.locator('.adm-menu').tap();
  const link = page.getByTestId('admin-chat-link');
  await (mobile ? link.tap() : link.click());
  await page.waitForURL((url) => url.pathname === '/admin/chat');
  await page.getByRole('heading', { name: 'Human conversations', exact: true }).waitFor({ state: 'visible' });
  // The outgoing document can release response bodies during navigation.
  return inboxDTO(await watchInbox(page));
}
