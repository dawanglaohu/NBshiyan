import { test, expect, consent } from './fixtures';

async function toStep3(page: import('@playwright/test').Page, path = '/en/contact') {
  await page.goto(path);
  await expect(page.locator('form.wizard')).toBeVisible();
  await page.getByRole('button', { name: 'Next' }).click();
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByLabel(/Name/)).toBeVisible();
}
async function fillContact(page: import('@playwright/test').Page) {
  await page.getByLabel(/^Name/).fill('QA E2E');
  await page.locator('form.wizard').getByLabel(/Business email|Email/).fill('qa@acme-test.com');
  await page.getByLabel(/Company/).fill('Acme');
  await page.getByLabel(/Country/).selectOption('DE');
  await page.getByRole('checkbox', { name: /agree|consent|privacy/i }).check();
}

async function verifyCalculatorDecimalPrefill(page: import('@playwright/test').Page, locale: 'en' | 'ru') {
  await page.goto(`/${locale}/tools/box-calculator`);
  await consent(page, 'none');
  await expect(page.getByTestId('box-calculator')).toBeVisible();
  await page.locator('#calc-length').fill('249.6');
  await page.locator('#calc-width').fill('180.4');
  await page.locator('#calc-height').fill('90.5');

  const inputValid = await page.evaluate(() =>
    ['calc-length', 'calc-width', 'calc-height'].every((id) => {
      const el = document.getElementById(id);
      return el instanceof HTMLInputElement && el.validity.valid;
    }),
  );
  expect(inputValid).toBe(true);

  const cta = page.getByTestId('calculator-quote-cta');
  await expect(cta).toHaveAttribute('href', /dims=249\.6x180\.4x90\.5/);
  await cta.click();

  await expect(page).toHaveURL(new RegExp(`/${locale}/contact\\?.*dims=249\\.6x180\\.4x90\\.5`));
  const expectedUnit = locale === 'ru' ? 'мм' : 'mm';
  const expectedSummaryDim = `249.6 × 180.4 × 90.5 ${expectedUnit}`;
  await expect(page.getByTestId('inquiry-calculator-prefill')).toContainText(expectedSummaryDim);

  await page.locator('.iq-actions button[type="submit"]').click();
  await expect(page.locator('#iq-size')).toHaveValue('249.6 × 180.4 × 90.5 mm');
  await expect(page.locator('#iq-msg')).toHaveValue(new RegExp(`249\\.6 × 180\\.4 × 90\\.5 ${expectedUnit}`));
}

test('询价全流程：三步提交成功并显示询盘编号', async ({ page }) => {
  test.setTimeout(60_000);
  await verifyCalculatorDecimalPrefill(page, 'en');
  await verifyCalculatorDecimalPrefill(page, 'ru');
  await toStep3(page);
  await fillContact(page);
  await expect(page.locator('input[name="cf-turnstile-response"]')).toHaveCount(1);
  const resp = page.waitForResponse((r) => r.url().endsWith('/api/inquiries') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Send request' }).click();
  expect((await resp).status()).toBeLessThan(300);
  await expect(page.getByRole('heading', { name: /Thank you/ })).toBeVisible();
  await expect(page.getByText(/request received|reference/i).first()).toBeVisible();
});

test('#181 回归：第 3 步 Back → Next 后 Turnstile 重新渲染，提交不再 403', async ({ page }) => {
  await toStep3(page);
  await expect(page.locator('input[name="cf-turnstile-response"]')).toHaveCount(1);
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.locator('input[name="cf-turnstile-response"]')).toHaveCount(1);
  await expect(page.locator('input[name="cf-turnstile-response"]')).not.toHaveValue('');
  await fillContact(page);
  const resp = page.waitForResponse((r) => r.url().endsWith('/api/inquiries') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Send request' }).click();
  expect((await resp).status()).toBeLessThan(300);
});

test('#98 回归：第 3 步 Back → Next 后联系人信息保留', async ({ page }) => {
  test.fixme(true, '#98 未修复（step 3 为非受控输入，卸载后清空）；修复合并后去掉 fixme');
  await toStep3(page);
  await fillContact(page);
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByLabel(/^Name/)).toHaveValue('QA E2E');
  await expect(page.locator('form.wizard').getByLabel(/Business email|Email/)).toHaveValue('qa@acme-test.com');
  await expect(page.getByLabel(/Company/)).toHaveValue('Acme');
  await expect(page.getByLabel(/Country/)).toHaveValue('DE');
  await expect(page.getByRole('checkbox', { name: /agree|consent|privacy/i })).toBeChecked();
});
