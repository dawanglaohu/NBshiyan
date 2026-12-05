import { AnalyticsEventsRequestSchema, AnalyticsReceiptDTOSchema } from '../src/lib/contracts/analytics';
import { expect, test } from './fixtures';

if (process.env.M7T9_DELIVERY_SMOKE === '1') {
  test('M7-T9 delivery: standalone styles, navigation and accepted browser events', async ({ page, request }, testInfo) => {
    const { baseURL } = testInfo.project.use;
    if (!baseURL || !['127.0.0.1', 'localhost'].includes(new URL(baseURL).hostname)) {
      throw new Error('M7-T9 requires a loopback standalone server backed by a disposable database');
    }
    const origin = new URL(baseURL).origin;
    await page.setViewportSize({ width: 1440, height: 900 });
    const health = await request.get('/api/health');
    expect(health.status()).toBe(200);
    expect(await health.json()).toEqual({ ok: true });

    const home = await page.goto('/en');
    expect(home?.status()).toBe(200);
    const products = page.locator('.hero a[href="/en/products"]');
    await expect(products).toBeVisible();
    const style = await products.evaluate((element) => {
      const body = getComputedStyle(document.body);
      const button = getComputedStyle(element);
      return {
        background: body.backgroundColor,
        color: body.color,
        fontSize: body.fontSize,
        lineHeight: body.lineHeight,
        border: button.borderTop,
        radius: button.borderRadius,
        shadow: button.boxShadow,
      };
    });
    expect(style).toEqual({
      background: 'rgb(255, 255, 255)', color: 'rgb(0, 0, 0)', fontSize: '16px', lineHeight: '24px',
      border: '2px solid rgb(0, 0, 0)', radius: '0px', shadow: 'none',
    });

    const consent = page.waitForResponse((response) =>
      response.url() === `${origin}/api/analytics/consent` && response.request().method() === 'POST');
    await page.getByRole('region', { name: 'Cookie consent' }).getByRole('button', { name: 'Accept all' }).click();
    const consentResponse = await consent;
    expect(consentResponse.status()).toBe(200);
    await expect(page.locator('html')).toHaveAttribute('data-analytics-collecting', 'true');
    expect((await page.context().cookies()).some(({ name }) => name === 'pj_analytics')).toBe(true);

    const events = page.waitForResponse((response) => {
      if (response.url() !== `${origin}/api/analytics/events` || response.request().method() !== 'POST') return false;
      const { events } = AnalyticsEventsRequestSchema.parse(response.request().postDataJSON());
      return events.some((event) => event.kind === 'page_view' && event.path === '/en/products');
    });
    await products.click();
    await expect(page).toHaveURL(`${origin}/en/products`);
    await expect(page.locator('main article.card').first()).toBeVisible();
    const eventResponse = await events;
    expect(eventResponse.status()).toBe(200);
    const { events: batch } = AnalyticsEventsRequestSchema.parse(eventResponse.request().postDataJSON());
    const catalogView = batch.find((event) => event.kind === 'page_view' && event.path === '/en/products');
    const receipt = AnalyticsReceiptDTOSchema.parse(await eventResponse.json());
    expect(receipt.acceptedIds).toContain(catalogView?.eventId);

    await testInfo.attach('delivery-smoke', {
      contentType: 'application/json',
      body: JSON.stringify({
        style,
        requests: [
          { method: 'GET', path: '/api/health', status: health.status() },
          { method: 'GET', path: '/en', status: home?.status() },
          { method: 'POST', path: '/api/analytics/consent', status: consentResponse.status() },
          { method: 'POST', path: '/api/analytics/events', status: eventResponse.status() },
        ],
        acceptedCatalogView: catalogView?.eventId,
        receivedAt: receipt.receivedAt,
      }),
    });
  });
}
