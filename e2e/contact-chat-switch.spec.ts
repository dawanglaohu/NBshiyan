import { test, expect, type Page } from './fixtures';

async function checkContact(page: Page, widths: number[]) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    for (const [locale, title, consentName] of [
      ['en', 'Live chat', 'Cookie consent'],
      ['ru', 'Онлайн-чат', 'Согласие на использование cookie'],
    ]) {
      await page.goto('/' + locale + '/contact');
      const panel = page.getByRole('region', { name: title, exact: true });
      await expect(panel).toBeVisible();
      await expect(panel.getByTestId('chat-message')).toBeEditable();
      await expect(page.getByTestId('chat-panel')).toHaveCount(1);
      await expect(page.getByTestId('contact-email-toggle')).toBeVisible();
      await expect(page.locator('form.wizard')).toBeHidden();
      await expect(panel.getByTestId('chat-message')).toBeInViewport();
      await expect(page.getByTestId('contact-human-chat')).toHaveAttribute('aria-expanded', 'true');
      if (width < 768) {
        const banner = page.getByRole('region', { name: consentName, exact: true });
        const launcher = page.locator('#floating-human-contact');
        const menuButton = page.locator('header.site .menu-btn');
        await expect(banner).toBeVisible();
        const [chat, quote, bubble, consentBox, menu] = await Promise.all([
          panel.boundingBox(), page.getByTestId('contact-email-toggle').boundingBox(),
          launcher.boundingBox(), banner.boundingBox(), menuButton.boundingBox(),
        ]);
        expect(chat!.y + chat!.height).toBeLessThan(quote!.y);
        expect(bubble!.y + bubble!.height).toBeLessThan(consentBox!.y);
        expect(menu!.y + menu!.height).toBeLessThan(chat!.y);
        await menuButton.tap();
        await expect(page.locator('#mobile-menu')).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(page.locator('#mobile-menu')).toBeHidden();
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    }
  }
}

test('Contact defaults to live chat in English and Russian on desktop', async ({ page }) => {
  await checkContact(page, [1280, 768]);
});

test.describe('Touch viewports', () => {
  test.use({ isMobile: true, hasTouch: true });
  test('Contact opens chat before the optional email form and keeps the mobile menu clear', async ({ page }) => {
    await checkContact(page, [320, 390]);
  });
});
