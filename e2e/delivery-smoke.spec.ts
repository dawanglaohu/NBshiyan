import { createHash, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { PrismaClient } from '@prisma/client';
import type { Locator, Page, TestInfo } from '@playwright/test';
import { AnalyticsEventsRequestSchema, AnalyticsReceiptDTOSchema } from '../src/lib/contracts/analytics';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { expect, test } from './fixtures';
import { loadRunAuth } from './run-auth';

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

if (process.env.M7T9_MAIL_LAYOUT === '1') {
  const source = process.env.GITHUB_SHA;
  const mode = process.env.NEXT_PUBLIC_ADMIN_MAIL;
  const database = new URL(process.env.DATABASE_URL ?? '');
  if (!source?.match(/^[a-f0-9]{40}$/) || !['http', 'off'].includes(mode ?? '') ||
      !['127.0.0.1', 'localhost'].includes(database.hostname) || database.pathname !== '/m7t9_r1_mail') {
    throw new Error('M7-T9 R3 requires a pinned source, an explicit mail mode, and the disposable m7t9_r1_mail database');
  }
  const probe = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

  async function styleOf(locator: Locator) {
    await expect(locator).toBeVisible();
    return locator.evaluate((element) => {
      const css = getComputedStyle(element);
      return {
        borderWidth: css.borderWidth, borderStyle: css.borderStyle, borderColor: css.borderColor,
        radius: css.borderRadius, shadow: css.boxShadow, image: css.backgroundImage,
        background: css.backgroundColor, color: css.color, width: element.getBoundingClientRect().width,
        height: element.getBoundingClientRect().height, fontSize: css.fontSize, lineHeight: css.lineHeight,
      };
    });
  }

  async function densityFor(page: Page, section: Locator, selector: string) {
    await section.scrollIntoViewIfNeeded();
    const result = await page.evaluate(({ src, main }) => {
      const run = (0, eval)(`${src}\n; densityProbe;`);
      const region = document.querySelector(main)!;
      const { viewport, main: measured, avail, fill, leftGap, rightGap, interiorBand, overflowX, contentFound, verdict } =
        run({ main, rail: '.adm-side', type: 'form', density: 7, gutter: 16, gap: 16, pad: 16 });
      return { viewport, measured, avail, fill, leftGap, rightGap, interiorBand, overflowX, contentFound, verdict,
        regionOverflowX: Math.max(0, region.scrollWidth - region.clientWidth) };
    }, { src: probe, main: selector });
    return result;
  }

  async function capture(page: Page, info: TestInfo, name: string) {
    const { width, height } = page.viewportSize()!;
    const image = await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
    expect(image.toString('ascii', 1, 4)).toBe('PNG');
    expect([image.readUInt32BE(16), image.readUInt32BE(20)]).toEqual([width, height]);
    await info.attach(name, { contentType: 'image/png', body: image });
  }

  for (const viewport of (mode === 'off' ? [{ width: 390, height: 844 }] :
    [{ width: 1920, height: 1080 }, { width: 390, height: 844 }])) {
    test.describe(`M7-T9 R3 ${mode} ${viewport.width}×${viewport.height}`, () => {
      test.use({ viewport, hasTouch: viewport.width === 390, isMobile: viewport.width === 390, deviceScaleFactor: 1 });
      test('legacy mail thread, composer and navigation gates', async ({ page, playwright, browser }, info) => {
        const origin = info.project.use.baseURL;
        if (!origin || !['127.0.0.1', 'localhost'].includes(new URL(origin).hostname)) throw new Error('A loopback standalone server is required');
        const state = await loadRunAuth('content-admin', origin, playwright.request);
        await page.context().addCookies(state.cookies);
        const db = new PrismaClient();
        const subject = 'Synthetic legacy mail for layout';
        const body = 'This synthetic reply was stored in the original inquiry history.';
        try {
          const inquiry = await page.request.post('/api/inquiries', {
            headers: { origin, 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': `198.18.14.${viewport.width === 390 ? 39 : 19}` },
            data: { source: 'FORM', locale: 'en', message: 'Synthetic mail layout inquiry',
              turnstileToken: 'XXXX.DUMMY.TOKEN.1', contact: { name: 'Mail layout fixture',
                email: `mail-layout-${randomUUID().slice(0, 8)}@example.test`, region: 'DE' } },
          });
          expect(inquiry.status()).toBe(201);
          const { ref } = await inquiry.json() as { ref: string };
          const target = await db.inquiry.findUniqueOrThrow({ where: { ref }, select: { id: true } });
          // A synthetic historical row supplies the same legacy rendering path used by the 1440×900 business fixture.
          await db.inquiryMessage.create({ data: { inquiryId: target.id, direction: 'OUTBOUND', subject, bodyHtml: body } });
          const detail = await page.goto(`/admin/inquiries/${target.id}`);
          expect(detail?.status()).toBe(200);
          const config = await page.request.get('/api/admin/mail/config');
          const unknown = await page.request.get('/admin/mail/unassigned', { maxRedirects: 0 });
          expect(unknown.status()).toBe(404);
          await expect(page.getByTestId('unassigned-nav-link')).toHaveCount(0);
          const models = await page.request.get('/admin/models', { maxRedirects: 0 });
          expect([307, 308]).toContain(models.status());
          const modelDestination = new URL(models.headers().location ?? '', origin).pathname;
          expect(modelDestination).toBe('/admin/models/new');
          const result = { source, mode, viewport, browser: browser.version(),
            gates: { unassigned: unknown.status(), modelRedirect: models.status(), modelDestination },
            inquiry: inquiry.status(), detail: detail?.status(), config: config.status() };
          const composer = page.getByRole('region', { name: '回复客户', exact: true });
          if (mode === 'off') {
            expect(config.status()).toBe(404);
            await expect(page.getByTestId('mail-off')).toBeVisible();
            await expect(composer).toHaveCount(0);
            await expect(page.locator('.adm-msg2.OUTBOUND').filter({ hasText: subject })).toContainText(body);
            const read = await page.request.get(`/api/admin/inquiries/${target.id}/mail`);
            expect(read.status()).toBe(404);
            await info.attach('mail-layout', { contentType: 'application/json', body: JSON.stringify({ ...result, thread: 404, legacyFallbackVisible: true }) });
            return;
          }

          expect(config.status()).toBe(200);
          expect(await config.json()).toEqual({ sendingEnabled: false });
          const read = await page.request.get(`/api/admin/inquiries/${target.id}/mail`);
          expect(read.status()).toBe(200);
          expect((await read.json()).items).toContainEqual(expect.objectContaining({ source: 'legacy', subject }));
          const thread = page.getByRole('region', { name: '往来邮件', exact: true });
          const message = thread.getByRole('article', { name: '我方回复' });
          await expect(message).toContainText(subject);
          await expect(message).toContainText('旧记录');
          const threadDensity = await densityFor(page, thread, 'section.ml[aria-label="往来邮件"]');
          const messageStyle = await styleOf(message);
          await message.scrollIntoViewIfNeeded();
          await expect(message).toBeInViewport();
          await capture(page, info, 'thread');

          const disabled = composer.getByTestId('sending-disabled');
          const send = composer.getByRole('button', { name: '发送', exact: true });
          await expect(send).toBeDisabled();
          const composerDensity = await densityFor(page, composer, '.ml-compose');
          const styles = { message: messageStyle, banner: await styleOf(disabled),
            subject: await styleOf(composer.getByLabel('主题', { exact: true })),
            body: await styleOf(composer.getByLabel('正文', { exact: true })), send: await styleOf(send),
            label: await styleOf(composer.locator('label[for="ml-subj"]')) };
          await send.scrollIntoViewIfNeeded();
          await expect(send).toBeInViewport();
          await expect(disabled).toBeInViewport();
          await capture(page, info, 'composer');
          await info.attach('mail-layout', { contentType: 'application/json', body: JSON.stringify({
            ...result, thread: read.status(), fixture: 'synthetic legacy row read by real thread API', sendingEnabled: false,
            probeSha256: createHash('sha256').update(probe).digest('hex'), threadDensity, composerDensity, styles,
          }) });

          for (const [region, density] of Object.entries({ thread: threadDensity, composer: composerDensity })) {
            expect.soft(density.measured, region).toContain('ml');
            expect.soft(density.contentFound, region).toBe(true);
            expect.soft(density.verdict, region).toMatchObject({ pass: true, overflow: 'pass' });
            expect.soft(density.overflowX, region).toBe(0);
            expect.soft(density.regionOverflowX, region).toBe(0);
          }
          const { label, ...controls } = styles;
          for (const [name, style] of Object.entries(controls)) {
            expect.soft(style, name).toMatchObject({ borderWidth: '2px', borderColor: 'rgb(0, 0, 0)', radius: '0px',
              shadow: 'none', image: 'none', background: 'rgb(255, 255, 255)', color: 'rgb(0, 0, 0)' });
          }
          expect.soft(styles.send.borderStyle).toBe('dashed');
          expect.soft(styles.send.height).toBeGreaterThanOrEqual(44);
          expect.soft(label).toMatchObject({ fontSize: '14px', lineHeight: '20px' });
        } finally {
          await db.$disconnect();
        }
      });
    });
  }
}
