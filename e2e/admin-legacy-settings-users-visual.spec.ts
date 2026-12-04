import { randomUUID } from 'node:crypto';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Locator, type Page, type TestInfo } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import sharp from 'sharp';
import { encrypt, hashSecret } from '../src/lib/server/admin/crypto';
import { E2E_EDGE_AUTH_SECRET } from './edge-test-ip';

const db = new PrismaClient();
const password = 'Disposable-test-account-25!';
const settings = '/api/admin/site-settings';
const probeSource = readFileSync('docs/PackJoyU-开发文档/_run/density_probe.js', 'utf8');
const views = [
  { viewport: { width: 1920, height: 1080 }, ip: '198.18.25.1' },
  { viewport: { width: 1440, height: 900 }, ip: '198.18.25.2' },
  { viewport: { width: 390, height: 844 }, ip: '198.18.25.3' },
];
test.afterAll(() => db.$disconnect());
test.use({ trace: 'off', screenshot: 'off', video: 'off' });

function response(page: Page, method: string, resource: string) {
  return page.waitForResponse(r => {
    const url = new URL(r.url());
    return url.pathname + url.search === resource && r.request().method() === method;
  });
}

async function frame(page: Page, name: string, info: TestInfo) {
  const root = process.env.M3T25_FRAMES_DIR;
  if (!root) return;
  const dir = path.join(root, String(page.viewportSize()!.width));
  mkdirSync(dir, { recursive: true });
  const file = path.join(dir, name + '.png');
  await page.screenshot({ path: file, animations: 'disabled', maskColor: '#111111', mask: [
    page.locator('input[type=password], .adm-plain-url, [data-testid=recovery-permit-token]'),
  ] });
  await info.attach(name, { path: file, contentType: 'image/png' });
}

async function measure(page: Page, area: 'about' | 'org' | 'users', info: TestInfo) {
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const users = area === 'users';
  const main = users ? '.st-users' : '.st-page';
  const styles = await page.locator(main).evaluate((root, users) => {
    const selectors = users ? ['.adm-user-form', '.st-create-fields input', 'button[type=submit]', '.adm-table-wrap', 'td select']
      : ['.st-card', '.st-f input', '.st-sections a[aria-current=page]'];
    return selectors.map(selector => {
      const el = root.querySelector(selector)!;
      const css = getComputedStyle(el);
      return { selector, border: css.borderTopWidth, color: css.borderTopColor, radius: css.borderRadius,
        shadow: css.boxShadow, image: css.backgroundImage, accent: css.getPropertyValue('--pj-accent').trim(),
        width: el.getBoundingClientRect().width, height: el.getBoundingClientRect().height };
    });
  }, users);
  const layout = await page.locator(main).evaluate((root, users) => {
    const rect = (element: Element) => element.getBoundingClientRect();
    const shell = root.closest('.adm-main')!;
    const area = users ? root : root.querySelector('.st-grid')!;
    const card = root.querySelector(users ? '.adm-user-form' : '.st-card')!;
    return {
      gutter: getComputedStyle(shell).paddingLeft, gap: getComputedStyle(area).rowGap,
      pad: getComputedStyle(card).paddingLeft, inset: rect(area).left - rect(shell).left,
      workWidth: rect(area).width, available: shell.clientWidth - 2 * parseFloat(getComputedStyle(shell).paddingLeft),
    };
  }, users);
  expect(layout).toMatchObject({ gutter: '16px', gap: '16px', pad: '16px' });
  expect(layout.inset).toBeLessThanOrEqual(40);
  if (users) expect(Math.abs(layout.available - layout.workWidth)).toBeLessThanOrEqual(1);
  const density = await page.evaluate(({ source, main, type }) => {
    const probe = (0, eval)(source + '; densityProbe;');
    return probe({ main, rail: '.adm-side', type, density: 7, gutter: 16, gap: 16, pad: 16 });
  }, { source: probeSource, main, type: users ? 'work' : 'form' });
  const report = info.outputPath(area + '-layout.json');
  mkdirSync(path.dirname(report), { recursive: true });
  writeFileSync(report, JSON.stringify({ url: page.url(), density, styles, layout }, null, 2));
  await info.attach(area + '-layout', { path: report, contentType: 'application/json' });
  expect(density.verdict, JSON.stringify(density)).toMatchObject({ pass: true, overflow: 'pass' });
  expect(density.overflowX).toBe(0);
  for (const style of styles) {
    expect(style).toMatchObject({ border: '2px', color: 'rgb(0, 0, 0)', radius: '0px', shadow: 'none', image: 'none', accent: '#b45700' });
    if (page.viewportSize()!.width === 390) {
      expect(style.width).toBeGreaterThanOrEqual(44);
      expect(style.height).toBeGreaterThanOrEqual(44);
    }
  }
}

async function expectFlatBorder(control: Locator) {
  await expect(control).toHaveCSS('border-top-width', '2px');
  await expect(control).toHaveCSS('border-top-color', 'rgb(0, 0, 0)');
  await expect(control).toHaveCSS('border-radius', '0px');
  await expect(control).toHaveCSS('box-shadow', 'none');
  await expect(control).toHaveCSS('background-image', 'none');
}

async function expectToolbar(page: Page) {
  const toolbar = page.getByRole('toolbar', { name: '正文格式' });
  const bold = toolbar.getByRole('button', { name: '加粗' });
  await expectFlatBorder(bold);
  const geometry = await toolbar.evaluate(el => {
    const rows = [...el.querySelectorAll('button')].map(button => button.getBoundingClientRect());
    return {
      rowCount: new Set(rows.map(row => row.top)).size,
      minWidth: Math.min(...rows.map(row => row.width)),
      minHeight: Math.min(...rows.map(row => row.height)),
      overflow: el.scrollWidth - el.clientWidth,
    };
  });
  expect(geometry.rowCount).toBe(1);
  if (page.viewportSize()?.width === 390) {
    expect(geometry.minWidth).toBeGreaterThanOrEqual(44);
    expect(geometry.minHeight).toBeGreaterThanOrEqual(44);
    expect(geometry.overflow).toBeGreaterThan(0);
    await expect(page.locator('.st-tools-wrap')).toHaveClass(/fade-r/);
    const indicator = await page.locator('.st-tools-wrap').evaluate(el => {
      const style = getComputedStyle(el, '::after');
      return { width: style.width, color: style.backgroundColor, image: style.backgroundImage, opacity: style.opacity };
    });
    expect(indicator).toEqual({ width: '2px', color: 'rgb(180, 87, 0)', image: 'none', opacity: '1' });
  } else {
    expect(geometry.overflow).toBe(0);
  }
}

async function expectImageLayout(card: Locator, portrait: boolean) {
  const image = card.locator('.th img');
  await expect(image).toHaveCSS('object-fit', 'cover');
  await expect(image).toHaveCSS('object-position', '50% 50%');
  const thumb = (await card.locator('.th').boundingBox())!;
  expect(Math.abs(thumb.width - thumb.height * 4 / 3)).toBeLessThanOrEqual(3);
  const alt = card.getByLabel(/替代文字/);
  const width = await alt.evaluate(el => {
    const body = el.closest('.bd')!;
    const style = getComputedStyle(body);
    return { field: el.getBoundingClientRect().width, available: body.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) };
  });
  expect(Math.abs(width.field - width.available)).toBeLessThanOrEqual(1);
  if (portrait) await expect(card.locator('.st-im-portrait')).toHaveCSS('color', 'rgb(180, 87, 0)');

  await alt.fill('a'.repeat(116));
  const counter = card.getByText('116/125', { exact: true });
  await expect(counter).toBeVisible();
  const [field, label] = [(await alt.boundingBox())!, (await counter.boundingBox())!];
  expect(label.x + label.width).toBeLessThanOrEqual(field.x + field.width);
  expect(label.y + label.height).toBeLessThanOrEqual(field.y + field.height);
  expect(label.x).toBeGreaterThan(field.x + field.width / 2);
  expect(label.y).toBeGreaterThan(field.y + field.height / 2);
}

async function nav(page: Page, label: string) {
  if (page.viewportSize()!.width < 768) await page.getByRole('button', { name: '打开导航菜单' }).click();
  await page.locator('.adm-side').getByRole('link', { name: label, exact: true }).click();
}

async function editDuringSave(page: Page, endpoint: string, field: Locator, next: string) {
  // A real PUT waits on PostgreSQL while the operator continues typing.
  await db.$transaction(async tx => {
    await tx.$executeRaw`LOCK TABLE "SiteSetting" IN SHARE MODE`;
    const sent = page.waitForRequest(req => req.method() === 'PUT' && new URL(req.url()).pathname === endpoint);
    await page.locator('.st-bar .primary').click();
    await sent;
    await field.fill(next);
  }, { timeout: 20_000 });
}

async function about(page: Page, tag: string, info: TestInfo) {
  const read = response(page, 'GET', settings + '/about');
  const library = response(page, 'GET', settings + '/assets');
  await nav(page, '站点设置');
  expect((await read).ok()).toBe(true);
  const libraryRead = await library;
  expect(libraryRead.ok()).toBe(true);
  if ((await libraryRead.json()).assets.length === 0) {
    await page.locator('.st-im-lib summary').click();
    await expect(page.getByText('还没有上传过图片。')).toBeVisible();
    await page.locator('.st-im-lib summary').click();
    await page.evaluate(() => window.scrollTo(0, 0));
  }
  await expect(page).toHaveURL(/\/admin\/settings$/);
  const title = page.locator('#st-title');
  await expect(title).toBeVisible();
  await measure(page, 'about', info);
  await expectToolbar(page);
  await frame(page, '01-settings', info);
  const originalTitle = await title.inputValue();
  await title.fill('Sample ' + tag);
  const cards = page.locator('.st-im-card');
  const before = await cards.count();
  const ids: string[] = [];
  for (const [index, color] of [tag.slice(0, 6), tag.slice(2)].entries()) {
    const portrait = index === 1;
    const file = await sharp({ create: { width: portrait ? 800 : 1200, height: portrait ? 1200 : 800, channels: 3, background: `#${color}` } }).png().toBuffer();
    const uploaded = response(page, 'POST', settings + '/assets');
    await page.locator('.st-im-file').setInputFiles({ name: `sample-${index}.png`, mimeType: 'image/png', buffer: file });
    const upload = await uploaded;
    expect(upload.status()).toBe(201);
    await expect(cards).toHaveCount(before + index + 1);
    const card = cards.nth(before + index);
    const alt = card.getByLabel(/替代文字/);
    await expect(alt).toHaveAttribute('aria-invalid', 'true');
    await expect(page.locator('.st-bar .primary')).toBeDisabled();
    await expect(page.locator('.st-bar .primary')).toHaveCSS('border-top-style', 'dashed');
    await expect(alt).toHaveCSS('border-top-color', 'rgb(180, 87, 0)');
    if (index === 0) await frame(page, '02-required-alt', info);
    ids.push((await alt.getAttribute('id'))!.slice('st-im-'.length, -'-alt'.length));
    await expectImageLayout(card, portrait);
    await alt.fill('Sample image ' + index);
  }
  await cards.last().getByRole('button', { name: /上移/ }).click();
  const savedLocale = response(page, 'PUT', settings + '/about/en');
  const savedOrder = response(page, 'PUT', settings + '/about/images');
  const laterTitle = 'Next draft ' + tag;
  await editDuringSave(page, settings + '/about/en', title, laterTitle);
  expect((await savedLocale).ok()).toBe(true);
  expect((await savedOrder).ok()).toBe(true);
  await expect(page.locator('.st-ok')).toBeVisible();
  const persisted = await (await page.request.get(settings + '/about')).json();
  expect(persisted.locales.en.title).toBe('Sample ' + tag);
  await expect(title).toHaveValue(laterTitle);
  const nextSave = response(page, 'PUT', settings + '/about/en');
  await page.locator('.st-bar .primary').click();
  expect((await nextSave).ok()).toBe(true);
  await expect(page.locator('.st-bar')).toHaveCount(0);
  expect((await (await page.request.get(settings + '/about')).json()).locales.en.title).toBe(laterTitle);
  expect(persisted.images.items.slice(-2).map((item: { id: string }) => item.id)).toEqual([ids[1], ids[0]]);
  expect(persisted.locales.en.imageMeta[ids[0]].alt).toBe('Sample image 0');
  await cards.nth(before).scrollIntoViewIfNeeded();
  await frame(page, '03-saved-order', info);
  for (let i = 0; i < 2; i++) {
    const toggle = page.getByRole('switch');
    const was = await toggle.getAttribute('aria-checked');
    await toggle.click();
    const enabled = response(page, 'PUT', settings + '/about/enabled');
    await page.getByRole('alertdialog').getByRole('button', { name: was === 'true' ? '关闭显示' : '开启显示' }).click();
    expect((await enabled).ok()).toBe(true);
    await expect(toggle).toHaveAttribute('aria-checked', was === 'true' ? 'false' : 'true');
  }
  for (const id of ids) {
    await cards.filter({ has: page.locator(`[id="st-im-${id}-alt"]`) }).getByRole('button', { name: /删除第/ }).click();
  }
  await title.fill(originalTitle);
  await page.locator('.st-bar .primary').click();
  await expect(page.locator('.st-bar')).toHaveCount(0);
  await page.locator('.st-im-lib summary').click();
  for (const id of ids) {
    const row = page.locator('.st-im-libl li').filter({ has: page.locator(`img[src*="${id}"]`) });
    await row.getByRole('button', { name: '删除', exact: true }).click();
    const deleted = response(page, 'DELETE', settings + '/assets/' + id);
    const confirm = page.getByRole('alertdialog', { name: '删除这张图片？' }).getByRole('button', { name: '删除', exact: true });
    await page.mouse.move(1, 1);
    await expectFlatBorder(confirm);
    await expect(confirm).toHaveCSS('background-color', 'rgb(0, 0, 0)');
    await expect(confirm).toHaveCSS('text-decoration-line', 'underline');
    await confirm.click();
    expect((await deleted).ok()).toBe(true);
    await expect(row).toHaveCount(0);
  }
}

async function organization(page: Page, tag: string, info: TestInfo) {
  const endpoint = settings + '/organization';
  const documentRead = page.waitForResponse(r => r.request().resourceType() === 'document' && new URL(r.url()).search === '?section=org');
  const loaded = response(page, 'GET', endpoint);
  await page.getByRole('link', { name: '组织信息' }).click();
  const initialHTML = await (await documentRead).text();
  const initialStatus = await page.evaluate(html => {
    const initial = new DOMParser().parseFromString(html, 'text/html');
    return initial.querySelector('.st-page [role=status][data-tone=loading]')?.textContent;
  }, initialHTML);
  expect(initialStatus).toContain('加载中');
  expect((await loaded).ok()).toBe(true);
  await expect(page).toHaveURL(/\/admin\/settings\?section=org$/);
  const name = page.locator('#st-org-name');
  await expect(name).toBeVisible();
  await measure(page, 'org', info);
  const original = await name.inputValue();
  const other = await page.context().newPage();
  try {
    await other.goto(page.url());
    const otherName = other.locator('#st-org-name');
    await otherName.fill('Submitted ' + tag);
    await editDuringSave(other, endpoint, otherName, tag);
    await expect(other.locator('.st-ok')).toBeVisible();
    expect((await (await other.request.get(endpoint)).json()).name).toBe('Submitted ' + tag);
    await expect(otherName).toHaveValue(tag);
    await other.locator('.st-bar .primary').click();
    await expect(other.locator('.st-bar')).toHaveCount(0);
  } finally { await other.close(); }
  const save = page.locator('.st-bar .primary');
  await name.fill('Unsubmitted draft');
  const conflict = response(page, 'PUT', endpoint);
  await save.click();
  expect((await conflict).status()).toBe(409);
  await expect(name).toHaveValue('Unsubmitted draft');
  await expect(save).toBeDisabled();
  await expect(save).toHaveCSS('border-top-style', 'dashed');
  await expect(save).toHaveCSS('opacity', '1');
  const saving = page.getByRole('region', { name: '保存' });
  await expect(saving.getByRole('button', { name: '放弃修改' })).toBeDisabled();
  await expect(saving.locator('.st-bar-msg small')).toHaveCSS('display', 'block');
  const refresh = page.getByRole('button', { name: '刷新', exact: true });
  await refresh.click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog.getByRole('button', { name: '取消' })).toBeFocused();
  await page.keyboard.press('Tab');
  const confirm = dialog.getByRole('button', { name: '丢弃并刷新' });
  await expect(confirm).toBeFocused();
  await expect(confirm).toHaveCSS('outline-color', 'rgb(180, 87, 0)');
  await frame(page, '04-confirm-refresh', info);
  await page.keyboard.press('Escape');
  await expect.soft(refresh).toBeFocused();
  await expect(name).toHaveValue('Unsubmitted draft');
  await refresh.click();
  await dialog.getByRole('button', { name: '丢弃并刷新' }).click();
  await expect(name).toHaveValue(tag);
  await name.fill(original);
  const restored = response(page, 'PUT', endpoint);
  await save.click();
  expect((await restored).ok()).toBe(true);
  await expect(page.locator('.st-ok')).toBeVisible();
  await frame(page, '05-org-saved', info);
  await page.getByRole('link', { name: '统计时区' }).click();
  await expect(page.getByTestId('analytics-settings-input')).toBeVisible();
}

async function users(page: Page, tag: string, info: TestInfo) {
  const list = response(page, 'GET', '/api/admin/users?all=1');
  await nav(page, 'Account permissions');
  expect((await list).ok()).toBe(true);
  const form = page.locator('.adm-user-form');
  const email = `member-${tag}@example.test`;
  await form.getByLabel('邮箱').fill(email);
  await form.getByLabel('姓名').fill('Sample editor');
  await form.getByLabel('初始密码').fill(password);
  const created = response(page, 'POST', '/api/admin/users');
  await form.getByRole('button', { name: '创建' }).click();
  const newUser = await created;
  expect(newUser.status()).toBe(201);
  const { id } = await newUser.json();
  await page.getByTestId('enroll-link-panel').getByRole('button', { name: '我已复制' }).click();
  await form.getByLabel('邮箱').fill(email);
  await form.getByLabel('姓名').fill('Retained draft');
  await form.getByLabel('初始密码').fill(password);
  const duplicate = response(page, 'POST', '/api/admin/users');
  await form.getByRole('button', { name: '创建' }).click();
  expect((await duplicate).status()).toBe(409);
  const error = page.locator('.st-users').getByRole('alert');
  await expect(error).toContainText('这个邮箱已经有账号了');
  await expect(error).toHaveCSS('border-top-color', 'rgb(180, 87, 0)');
  await expect(error).toHaveCSS('border-top-width', '2px');
  await expect(error).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await expect(form.getByLabel('姓名')).toHaveValue('Retained draft');
  const row = page.getByRole('row').filter({ hasText: email });
  const role = row.getByRole('combobox');
  const updated = response(page, 'PATCH', '/api/admin/users/' + id);
  await role.selectOption('EDITOR');
  expect((await updated).ok()).toBe(true);
  await expect(role).toHaveValue('EDITOR');
  page.once('dialog', dialog => dialog.accept());
  const disabled = response(page, 'PATCH', '/api/admin/users/' + id);
  await row.getByRole('button', { name: '停用', exact: true }).click();
  expect((await disabled).ok()).toBe(true);
  await expect(row.getByRole('button', { name: '启用' })).toBeEnabled();
  expect(await db.user.findUniqueOrThrow({ where: { id }, select: { role: true, disabled: true } })).toEqual({ role: 'EDITOR', disabled: true });
  const self = page.getByRole('row').filter({ hasText: `visual-admin-${tag}@example.test` });
  await expect(self.locator('.adm-recovery-authorize')).toHaveCount(0);
  const refused = page.waitForResponse(r => new URL(r.url()).pathname.startsWith('/api/admin/users/') && r.request().method() === 'PATCH');
  await self.getByRole('combobox').selectOption('EDITOR');
  expect((await refused).ok()).toBe(false);
  await expect(page.locator('.st-users').getByRole('alert')).toContainText('不能修改自己的账号');
  await expect(self.getByRole('combobox')).toHaveValue('ADMIN');
  await page.evaluate(() => window.scrollTo(0, 0));
  await measure(page, 'users', info);
  const accounts = page.getByRole('region', { name: '账号列表' });
  await expect(accounts.getByRole('table', { name: '账号权限' })).toBeVisible();
  if (page.viewportSize()?.width === 390) {
    expect(await accounts.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true);
  }
  await frame(page, '06-users', info);
  const enable = row.getByRole('button', { name: '启用' });
  await enable.scrollIntoViewIfNeeded();
  await frame(page, '06b-account-row', info);
  await enable.click();
  await expect(row.getByRole('button', { name: '停用' })).toBeEnabled();
  await row.getByTestId(`user-authorize-recovery-${id}`).click();
  await expect(page.getByTestId('reauth-submit')).toBeVisible();
  await frame(page, '07-recovery-verification', info);
}

for (const { viewport, ip } of views) {
  test.describe(`${viewport.width}×${viewport.height}`, () => {
    test.use({
      viewport,
      hasTouch: viewport.width === 390,
      // Site-settings writes share a per-client limit in the same A3 process.
      extraHTTPHeaders: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': ip },
    });
    test('ADMIN settings, image library, conflict and account controls', async ({ page }, info) => {
      test.setTimeout(180_000);
      const tag = randomUUID().slice(0, 8);
      const secret = authenticator.generateSecret();
      const email = `visual-admin-${tag}@example.test`;
      await db.user.create({ data: { name: 'Settings administrator', email, role: 'ADMIN',
        passwordHash: await hashSecret(password), totpEnabled: true, totpSecret: encrypt(secret) } });
      await page.goto('/en');
      await page.getByTestId('footer-admin-login').click();
      await expect(page.getByTestId('login-submit')).toBeEnabled({ timeout: 30_000 });
      await page.getByTestId('login-mode-password').click();
      await page.getByTestId('login-email').fill(email);
      await page.getByTestId('login-password').fill(password);
      await page.getByTestId('login-totp').fill(authenticator.generate(secret));
      await page.getByTestId('login-submit').click();
      await expect(page).toHaveURL(/\/admin\/stats$/, { timeout: 25_000 });
      const resetCalls: string[] = [];
      page.on('request', req => {
        if (new URL(req.url()).pathname.endsWith('/reset-2fa')) resetCalls.push(req.method());
      });
      await about(page, tag, info);
      await organization(page, tag, info);
      await users(page, tag, info);
      expect(resetCalls).toEqual([]);
    });
  });
}
