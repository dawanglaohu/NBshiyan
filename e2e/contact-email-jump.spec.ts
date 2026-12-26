import { test, expect } from './fixtures';
import { expectEmailFieldClearOfHeader } from './email-field';

async function preset(page: import('@playwright/test').Page) {
  await page.addInitScript(() => {
    localStorage.setItem('pj-consent', JSON.stringify({ v: 2, analytics: false, chat: false, ts: Date.now() }));
  });
}

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
] as const) {
  test(`报价向导独立进入联系方式步骤 @${viewport.width}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await preset(page);
    await page.goto('/en/contact');
    await expect(page.locator('form.wizard')).toBeVisible();
    await expect(page.locator('.iq-step')).toContainText('Step 1 of 3');
    await expect(page.locator('#iq-email')).toHaveCount(0);
    const next = page.locator('.iq-actions button[type="submit"]');
    await next.click();
    await expect(page.locator('.iq-step')).toContainText('Step 2 of 3');
    await next.click();
    await expect(page.locator('.iq-step')).toContainText('Step 3 of 3');
    await expect(page.locator('.iq-step')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(page.locator('#iq-name')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(page).not.toHaveURL(/mailto:/);
    await expectEmailFieldClearOfHeader(page);

    // Exercise field alignment even if the browser finished scrolling the step before Tab.
    await page.locator('#iq-email').evaluate((el) => el.scrollIntoView({ block: 'start', behavior: 'instant' }));
    await expectEmailFieldClearOfHeader(page);
  });
}
