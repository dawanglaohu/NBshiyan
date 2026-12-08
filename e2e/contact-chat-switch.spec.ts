import { test, expect } from './fixtures';

for (const width of [1280, 768, 390]) {
  test(`Contact defaults to live chat in English and Russian @${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const [locale, title] of [['en', 'Live chat'], ['ru', 'Онлайн-чат']]) {
      await page.goto('/' + locale + '/contact');
      const panel = page.getByRole('region', { name: title, exact: true });
      await expect(panel).toBeVisible();
      await expect(panel.getByTestId('chat-message')).toBeEditable();
      await expect(page.locator('#contact-chat-switch, #inquiry-email-entry')).toHaveCount(0);
      await expect(page.getByTestId('contact-human-chat')).toHaveAttribute('aria-expanded', 'true');
      if (width < 768) {
        const chat = await panel.boundingBox();
        const quote = await page.locator('.contact-form').boundingBox();
        expect(chat!.y + chat!.height).toBeLessThan(quote!.y);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    }
  });
}
