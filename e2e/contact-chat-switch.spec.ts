import { test, expect, type Locator, type Page } from './fixtures';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';

async function openOnPage(page: Page, trigger: Locator, width: number) {
  const url = page.url();
  const history = await page.evaluate(() => window.history.length);
  await trigger.click();
  const windowPanel = page.getByTestId('chat-panel');
  await expect(windowPanel).toHaveCount(1);
  await expect(windowPanel).toBeVisible();
  await expect(windowPanel).toHaveCSS('position', 'fixed');
  await expect(windowPanel.getByTestId('chat-message')).toBeEditable();
  await expect(windowPanel.getByTestId('chat-send')).toBeInViewport({ ratio: 1 });
  const box = (await windowPanel.boundingBox())!;
  expect(box.width).toBeLessThanOrEqual(Math.min(400, width - 32));
  expect(box.x).toBeGreaterThanOrEqual(15);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  await expect(page).toHaveURL(url);
  expect(await page.evaluate(() => window.history.length)).toBe(history);
}

async function checkChat(page: Page, widths: number[]) {
  // Each viewport group opens eight real sessions, independent of other suites on the same server.
  await page.setExtraHTTPHeaders({
    'x-edge-auth': E2E_EDGE_AUTH_SECRET,
    'cf-connecting-ip': widths[0] === 320 ? '198.19.78.2' : '198.19.78.1',
  });
  for (const width of widths) {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 900 });
    for (const [locale, label, title, reject] of [
      ['en', 'Chat with us', 'Live chat', 'Reject all'],
      ['ru', 'Написать в чат', 'Онлайн-чат', 'Отклонить все'],
    ]) {
      await page.goto('/' + locale);
      const decline = page.getByRole('button', { name: reject, exact: true });
      if (await decline.isVisible()) await decline.click();
      const trigger = page.locator('.hero').getByRole('button', { name: label, exact: true });
      const panel = page.getByTestId('chat-panel');
      await expect(panel).toBeHidden();
      await openOnPage(page, trigger, width);
      await expect(panel).toHaveAccessibleName(title);
      await page.getByTestId('chat-message').fill('How much for 500 units?');
      await page.keyboard.press('Escape');
      await expect(panel).toBeHidden();
      await expect(trigger).toBeFocused();

      const menu = page.locator('header.site .menu-btn');
      if (width < 768) await menu.tap();
      const headerChat = page.locator('header.site').getByRole('button', { name: label, exact: true });
      await openOnPage(page, headerChat, width);
      await expect(page.locator('#mobile-menu')).toBeHidden();
      await expect(page.getByTestId('chat-message')).toHaveValue('How much for 500 units?');
      await page.getByTestId('chat-close').click();
      await expect(width < 768 ? menu : headerChat).toBeFocused();
      const footer = page.locator('footer.site-footer').getByRole('button', { name: label, exact: true });
      await footer.scrollIntoViewIfNeeded();
      const scroll = await page.evaluate(() => scrollY);
      await openOnPage(page, footer, width);
      await page.getByTestId('chat-close').click();
      await expect(footer).toBeFocused();
      expect(Math.abs(await page.evaluate(() => scrollY) - scroll)).toBeLessThanOrEqual(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

      await page.goto('/' + locale + '/contact');
      await expect(page.locator('form.wizard')).toBeVisible();
      await expect(panel).toBeHidden();
      await openOnPage(page, page.getByTestId('contact-human-chat'), width);
      await page.getByTestId('chat-close').click();
      await expect(page.locator('form.wizard')).toBeVisible();
    }
  }
}

test('Chat opens in place from the hero, navigation, footer and contact form', async ({ page }) => {
  test.setTimeout(90_000);
  await checkChat(page, [1440, 768]);

  // A saved multi-product quote opens a draft here, without moving to the quote form.
  await page.evaluate(() => localStorage.setItem('pj-quote-v1', JSON.stringify([
    { slug: 'gift-boxes' }, { slug: 'color-boxes' },
  ])));
  await page.goto('/en');
  await page.getByRole('button', { name: 'Quote list (2)', exact: true }).click();
  await openOnPage(page, page.getByRole('button', { name: 'Discuss in chat' }), 768);
  await expect(page.getByRole('dialog', { name: 'Quote list' })).toBeHidden();
  await page.getByRole('button', { name: /Add products to message/ }).click();
  await expect(page.getByTestId('chat-message')).toHaveValue('Gift Boxes, Color Boxes');
  await expect(page.getByTestId('chat-receipt')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.locator('#floating-human-contact')).toBeFocused();

  // Reuse an active thread and then restore it after reload. Adding a quote is always explicit.
  const input = page.getByTestId('chat-message');
  const receipt = page.getByTestId('chat-receipt');
  const messages = page.getByTestId('chat-message-item');
  await openOnPage(page, page.locator('#floating-human-contact'), 768);
  await input.fill('Can I order samples?');
  await page.getByTestId('chat-send').click();
  await expect(receipt).toHaveAttribute('data-seq', '1');
  const id = await receipt.getAttribute('data-conversation-id');
  expect(id).toBeTruthy();
  await page.getByTestId('chat-close').click();

  for (const [index, draft] of ['Compare prices', 'Compare lead times'].entries()) {
    if (index) await page.reload();
    await page.getByRole('button', { name: 'Quote list (2)', exact: true }).click();
    await openOnPage(page, page.getByRole('button', { name: 'Discuss in chat' }), 768);
    await expect(messages).toHaveCount(index + 1);
    await input.fill(draft);
    const add = page.getByRole('button', { name: /Add products to message/ });
    await expect(add).toBeEnabled();
    await add.click();
    const body = draft + '\nGift Boxes, Color Boxes';
    await expect(input).toHaveValue(body);
    await expect(input).toBeFocused();
    await expect(messages).toHaveCount(index + 1);
    await page.getByTestId('chat-send').click();
    await expect(receipt).toHaveAttribute('data-seq', String(index + 2));
    await expect(receipt).toHaveAttribute('data-conversation-id', id!);
    await expect(messages.last()).toContainText(body);
    await page.getByTestId('chat-close').click();
  }
});

test.describe('Touch viewports', () => {
  test.use({ isMobile: true, hasTouch: true });
  test('Mobile chat closes the menu and preserves the current page and draft', async ({ page }) => {
    test.setTimeout(90_000);
    await checkChat(page, [320, 390]);
  });
});
