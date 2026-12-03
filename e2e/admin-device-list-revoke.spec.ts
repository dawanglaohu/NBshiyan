import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import {
  AccountDTOSchema, ActionGrantDTOSchema, DevicePageDTOSchema,
  type AccountRole, type DeviceDTO,
} from '../src/lib/contracts/account';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';

const api = '/api/admin/account';
const devicesApi = api + '/devices';
const password = 'e2e-only-device-sign-in-46!';
const db = new PrismaClient();
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');

test.use({ trace: 'off', screenshot: 'off', video: 'off' });
test.afterAll(() => db.$disconnect());

async function createActor(role: AccountRole) {
  const secret = authenticator.generateSecret();
  const user = await db.user.create({ data: {
    email: 'device-' + randomUUID() + '@example.test',
    name: 'Device test account',
    role,
    passwordHash: await hashSecret(password),
    totpEnabled: true,
    totpSecret: encrypt(secret),
  } });
  return { secret, user };
}

type Actor = Awaited<ReturnType<typeof createActor>>;

async function nextCode(actor: Actor) {
  const { totpLastStep } = await db.user.findUniqueOrThrow({
    where: { id: actor.user.id }, select: { totpLastStep: true },
  });
  const stepMs = 30_000;
  const step = Math.max(Math.floor(Date.now() / stepMs), (totpLastStep ?? 0) + 1);
  const wait = (step - 1) * stepMs + 300 - Date.now();
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  return authenticator.clone({ epoch: step * stepMs + 1_000 }).generate(actor.secret);
}

async function signIn(page: Page, actor: Actor) {
  await page.goto('/en');
  await page.getByTestId('footer-admin-login').click();
  await expect(page).toHaveURL(/\/admin-login(?:\?|$)/);
  await page.getByTestId('login-mode-password').click();
  await page.getByTestId('login-email').fill(actor.user.email);
  await page.getByTestId('login-password').fill(password);
  await page.getByTestId('login-totp').fill(await nextCode(actor));
  await page.getByTestId('login-submit').click();
  await expect(page).toHaveURL(/\/admin\/stats$/);
  const response = await page.request.get(api);
  expect(response.status()).toBe(200);
  return AccountDTOSchema.parse(await response.json()).currentDevice;
}

async function seedDevices(actor: Actor, count: number) {
  const createdAt = new Date(Date.now() - 10 * 60_000);
  const rows = Array.from({ length: count }, (_, index) => ({
    id: randomUUID(),
    userId: actor.user.id,
    sessionVersion: actor.user.sessionVersion,
    remembered: false,
    createdAt,
    lastActivityAt: createdAt,
    revokedAt: index === 0 ? createdAt : null,
    deviceLabel: `Test device ${index + 1}`,
  }));
  await db.adminDeviceSession.createMany({ data: rows });
  return rows;
}

async function observeDeviceReads(page: Page) {
  const bodies = new Map<string, unknown>();
  await page.exposeFunction('recordDevicePage', (cursor: string, body: unknown) => { bodies.set(cursor, body); });
  // Read a clone inside the document so Chromium can release its network buffers independently.
  await page.addInitScript((endpoint) => {
    const original = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await original(...args);
      const url = new URL(response.url, location.href);
      if (response.ok && url.origin === location.origin && url.pathname === endpoint) {
        const report = (window as Window & { recordDevicePage: (cursor: string, body: unknown) => Promise<void> }).recordDevicePage;
        void response.clone().json().then((body: unknown) => report(url.searchParams.get('cursor') ?? '', body)).catch(() => {});
      }
      return response;
    };
  }, devicesApi);

  return async function readListWith(click: () => Promise<void>, cursor?: string) {
    const key = cursor ?? '';
    bodies.delete(key);
    const [response] = await Promise.all([
      page.waitForResponse((result) => {
        const url = new URL(result.url());
        return url.pathname === devicesApi && result.request().method() === 'GET'
          && url.searchParams.get('cursor') === (cursor ?? null);
      }),
      click(),
    ]);
    expect(response.status()).toBe(200);
    await expect.poll(() => bodies.has(key)).toBe(true);
    const body = bodies.get(key);
    bodies.delete(key);
    return DevicePageDTOSchema.parse(body);
  };
}

async function measure(page: Page, type: 'form' | 'work' | 'card', main: string, rail?: string) {
  const report = await page.evaluate(({ source, type, main, rail }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ type, main, rail, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, type, main, rail });
  expect(report.verdict.pass, JSON.stringify(report)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBe(0);
  return report;
}

async function inspectStyle(locator: Locator) {
  const style = await locator.evaluate((el) => {
    const css = getComputedStyle(el);
    return {
      border: css.borderTopWidth, color: css.borderTopColor, radius: css.borderTopLeftRadius,
      shadow: css.boxShadow, accent: css.getPropertyValue('--pj-accent').trim(),
    };
  });
  expect(style).toEqual({ border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none', accent: '#b45700' });
  return style;
}

async function checkTouchSize(control: Locator) {
  const rect = await control.boundingBox();
  expect(rect?.width).toBeGreaterThanOrEqual(44);
  expect(rect?.height).toBeGreaterThanOrEqual(44);
}

async function frame(page: Page, label: string) {
  const output = process.env.M3T8_FRAMES_DIR;
  if (!output) return;
  const dir = path.join(output, String(page.viewportSize()?.width));
  mkdirSync(dir, { recursive: true });
  await page.screenshot({
    path: path.join(dir, label + '.png'), animations: 'disabled',
    mask: [page.getByTestId('account-name'), page.getByTestId('account-email'), page.locator('.adm-account-name')],
    maskColor: '#767676',
  });
}

function expectRow(page: Page, dto: DeviceDTO) {
  const row = page.getByTestId('device-row-' + dto.id);
  return Promise.all([
    expect(row.getByText('This device', { exact: true })).toHaveCount(dto.current ? 1 : 0),
    expect(row.locator('time').first()).toHaveAttribute('datetime', dto.effectiveExpiresAt),
    expect(row.getByText('Signed out (UTC)', { exact: true })).toHaveCount(dto.revokedAt ? 1 : 0),
    expect(row.getByTestId('device-revoke-' + dto.id)).toHaveCount(dto.revokedAt ? 0 : 1),
  ]);
}

for (const flow of [
  { role: 'ADMIN', width: 1920, height: 1080, seeded: 0, realTarget: true },
  { role: 'SALES', width: 1440, height: 900, seeded: 0, realTarget: false },
  { role: 'EDITOR', width: 390, height: 844, seeded: 50, realTarget: false },
] as const) {
  test.describe(`M3-T8 ${flow.role}`, () => {
    const touch = flow.width === 390;
    test.use({ hasTouch: touch, viewport: { width: flow.width, height: flow.height } });

    test(`signed-in devices and target-bound sign-out at ${flow.width}`, async ({ page, browser, baseURL }, testInfo) => {
      test.setTimeout(100_000);
      const readListWith = await observeDeviceReads(page);
      const actor = await createActor(flow.role);
      const foreign = await seedDevices(await createActor('EDITOR'), 1);
      const seeds = await seedDevices(actor, flow.seeded);
      const targetContext = flow.realTarget ? await browser.newContext({ baseURL }) : undefined;

      try {
        const other = targetContext && await signIn(await targetContext.newPage(), actor);
        const current = await signIn(page, actor);
        const target = other ?? current;
        const cookie = (await page.context().cookies()).find(({ name }) => /^(?:__Secure-)?authjs\.session-token$/.test(name));
        if (!cookie) throw new Error('Sign-in did not issue a session cookie');
        const click = (locator: Locator) => touch ? locator.tap() : locator.click();

        if (touch) await page.getByRole('button', { name: '打开导航菜单' }).tap();
        await click(page.getByTestId('admin-account-link'));
        await expect(page.getByRole('heading', { name: 'Personal information' })).toBeVisible();
        const link = page.getByTestId('account-devices-link');
        await expect(link).toHaveAccessibleName('Signed-in devices');
        await expect(page.getByRole('region', { name: 'Account security' })).toBeVisible();
        const form = await measure(page, 'form', '[data-testid="account-page"]', '.adm-side');
        const entryStyle = await inspectStyle(link);
        if (touch) await checkTouchSize(link);
        await frame(page, '00-entry');

        const first = await readListWith(() => click(link));
        await expect(page).toHaveURL(/\/admin\/account\/devices$/);
        const panel = page.getByTestId('device-list-panel');
        const work = await measure(page, 'work', '[data-testid="devices-page"]', '.adm-side');
        const listStyle = await inspectStyle(panel);
        expect(first.items.filter((item) => item.current).map((item) => item.id)).toEqual([current.id]);
        for (const item of first.items) await expectRow(page, item);
        await frame(page, '01-list');

        const beforeRead = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: current.id } });
        const reread = await page.request.get(devicesApi);
        expect(reread.status()).toBe(200);
        expect(reread.headers()['cache-control']).toMatch(/(?:^|,\s*)no-store(?:,|$)/);
        const afterRead = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: current.id } });
        expect(afterRead.lastActivityAt).toEqual(beforeRead.lastActivityAt);
        expect(afterRead.hardExpiresAt).toEqual(beforeRead.hardExpiresAt);

        const pages = [first];
        let next = first.nextCursor;
        const more = page.getByTestId('device-load-more');
        while (next) {
          if (touch) await checkTouchSize(more);
          const itemPage = await readListWith(() => click(more), next);
          expect(itemPage.nextCursor).not.toBe(next);
          pages.push(itemPage);
          next = itemPage.nextCursor;
        }
        expect(pages.length).toBe(flow.seeded ? 3 : 1);
        await expect(more).toHaveCount(0);
        const ids = pages.flatMap(({ items }) => items.map(({ id }) => id));
        const ownIds = [current.id, ...(other ? [other.id] : []), ...seeds.map(({ id }) => id)];
        expect(ids.toSorted()).toEqual(ownIds.toSorted());
        expect(ids).not.toContain(foreign[0].id);
        await expect(page.getByTestId('device-list').getByRole('listitem')).toHaveCount(ownIds.length);
        for (const id of ids) await expect(page.getByTestId('device-row-' + id)).toHaveCount(1);
        for (const item of pages.slice(1).flatMap(({ items }) => items)) await expectRow(page, item);

        const button = page.getByTestId('device-revoke-' + target.id);
        const targetLabel = await page.getByTestId('device-row-' + target.id).getByRole('heading').innerText();
        await expect(button).toHaveAccessibleName(`Sign out this device ${targetLabel}`);
        if (!touch) {
          await button.focus();
          await button.press('Enter');
          await expect(page.getByTestId('reauth-dialog')).toBeVisible();
          await page.keyboard.press('Escape');
          await expect(page.getByTestId('reauth-dialog')).toHaveCount(0);
          await expect(button).toBeFocused();
        }
        if (touch) await checkTouchSize(button);
        await click(button);
        const dialog = page.getByRole('dialog', { name: 'Verify your identity' });
        await expect(dialog.getByRole('heading')).toBeFocused();
        await expect(dialog).toContainText(other ? 'The current session will stay signed in.' : 'You will return to the sign-in page.');
        const card = await measure(page, 'card', '[data-testid="reauth-dialog"]');
        const dialogStyle = await inspectStyle(dialog);
        if (touch) {
          for (const control of await dialog.locator('a, button, input').all()) await checkTouchSize(control);
        }
        await page.keyboard.press('Tab');
        const passwordField = dialog.getByLabel('Current password');
        await expect(passwordField).toBeFocused();
        expect(await passwordField.evaluate((el) => ({
          color: getComputedStyle(el).outlineColor, width: getComputedStyle(el).outlineWidth,
        }))).toEqual({ color: 'rgb(180, 87, 0)', width: '2px' });
        await frame(page, '02-verify');

        await passwordField.fill(password);
        await dialog.getByLabel('6-digit authenticator code').fill(await nextCode(actor));
        const [reauth] = await Promise.all([
          page.waitForResponse((response) => new URL(response.url()).pathname === api + '/reauth'
            && response.request().method() === 'POST'),
          click(dialog.getByTestId('reauth-submit')),
        ]);
        expect(reauth.status()).toBe(200);
        const { purpose, targetId } = reauth.request().postDataJSON();
        expect({ purpose, targetId }).toEqual({ purpose: 'DEVICE_REVOKE', targetId: target.id });
        const issued = await db.adminActionGrant.findMany({
          where: { userId: actor.user.id, deviceSessionId: current.id, purpose, targetId, usedAt: null },
          select: { tokenHash: true },
        });
        expect(issued).toHaveLength(1);
        const confirm = dialog.getByTestId('reauth-confirm');
        await expect(confirm).toBeFocused();
        await frame(page, '03-confirm');

        const revokePath = devicesApi + '/' + target.id + '/revoke';
        const headers = { origin: new URL(page.url()).origin };
        if (other) {
          const approval = await page.request.post(api + '/reauth', {
            headers, data: { purpose, targetId, password, totp: await nextCode(actor) },
          });
          expect(approval.status()).toBe(200);
          const grant = ActionGrantDTOSchema.parse(await approval.json());
          const wrongTarget = devicesApi + '/' + current.id + '/revoke';
          const mismatch = await page.request.post(wrongTarget, { headers, data: { actionGrant: grant.token } });
          expect(mismatch.status()).toBe(401);
          expect(await mismatch.json()).toMatchObject({ error: 'action_grant_invalid' });
          const probeGrant = await db.adminActionGrant.findUniqueOrThrow({
            where: { tokenHash: createHash('sha256').update(grant.token).digest('hex') }, select: { usedAt: true },
          });
          expect(probeGrant.usedAt).toBeNull();
          expect(await db.adminDeviceSession.findUniqueOrThrow({ where: { id: current.id } })).toMatchObject({ revokedAt: null });
          expect(await db.adminDeviceSession.findUniqueOrThrow({ where: { id: target.id } })).toMatchObject({ revokedAt: null });
        }
        const [response] = await Promise.all([
          page.waitForResponse((result) => new URL(result.url()).pathname === revokePath && result.request().method() === 'POST'),
          click(confirm),
        ]);
        expect(response.status()).toBe(200);
        const submitted = response.request().postDataJSON().actionGrant;
        expect(createHash('sha256').update(submitted).digest('hex')).toBe(issued[0].tokenHash);
        const revoked = await db.adminDeviceSession.findUniqueOrThrow({ where: { id: target.id } });
        expect(revoked.revokedAt).not.toBeNull();

        if (targetContext) {
          expect((await targetContext.request.get(api)).status()).toBe(401);
          expect((await page.request.get(api)).status()).toBe(200);
          const replay = await page.request.post(revokePath, { headers, data: { actionGrant: submitted } });
          expect(replay.status()).toBe(401);
          expect(await replay.json()).toMatchObject({ error: 'action_grant_invalid' });
          expect(await db.adminDeviceSession.findUniqueOrThrow({ where: { id: target.id } }))
            .toMatchObject({ revokedAt: revoked.revokedAt });
          const row = page.getByTestId('device-row-' + target.id);
          await expect(row.getByText('Signed out (UTC)')).toBeVisible();
          await expect(row.locator('time').last()).toHaveAttribute('datetime', revoked.revokedAt!.toISOString());
          await expect(button).toHaveCount(0);
        } else {
          await expect(page).toHaveURL(/\/admin-login$/);
          await expect(page.getByTestId('devices-page')).toHaveCount(0);
          expect((await page.context().cookies()).some(({ name }) => name === cookie.name)).toBe(false);
          expect((await page.request.get(api, { headers: { cookie: cookie.name + '=' + cookie.value } })).status()).toBe(401);
        }
        await frame(page, '04-result');
        await testInfo.attach('device-density-style-http', {
          contentType: 'application/json',
          body: JSON.stringify({
            form, work, card, entryStyle, listStyle, dialogStyle,
            pages: pages.map(({ items }) => items.length), reauth: reauth.status(), revoke: response.status(),
          }, null, 2),
        });
      } finally {
        await targetContext?.close();
      }
    });
  });
}


test('M3-T8 two cursor pages return each owned ID exactly once', async ({ page }) => {
  const readListWith = await observeDeviceReads(page);
  const actor = await createActor('ADMIN');
  const seeds = await seedDevices(actor, 25);
  const foreign = await seedDevices(await createActor('EDITOR'), 1);
  const current = await signIn(page, actor);
  await page.getByTestId('admin-account-link').click();
  const first = await readListWith(() => page.getByTestId('account-devices-link').click());
  expect(first.items).toHaveLength(25);
  expect(first.nextCursor).not.toBeNull();
  const more = page.getByTestId('device-load-more');
  const second = await readListWith(() => more.click(), first.nextCursor!);
  expect(second.items).toHaveLength(1);
  expect(second.nextCursor).toBeNull();
  const ids = [...first.items, ...second.items].map(({ id }) => id);
  expect(ids.toSorted()).toEqual([current.id, ...seeds.map(({ id }) => id)].toSorted());
  expect(ids).not.toContain(foreign[0].id);
  await expect(page.getByTestId('device-list').getByRole('listitem')).toHaveCount(26);
  for (const id of ids) await expect(page.getByTestId('device-row-' + id)).toHaveCount(1);
  await expect(more).toHaveCount(0);
});
