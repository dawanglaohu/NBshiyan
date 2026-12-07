import { expect, test, type Page } from './fixtures';
async function dismissConsent(page: Page) {
  const bar = page.getByRole('region', { name: 'Cookie consent' });
  if (await bar.isVisible().catch(() => false)) {
    await bar.getByRole('button', { name: 'Reject all' }).click();
    await expect(bar).toBeHidden();
  }
}

test('wordmark, products and contact are clicked through; catalog HTML comes from the server', async ({ page }) => {
  const seen: string[] = [];
  page.on('request', (request) => seen.push(`${request.method()} ${new URL(request.url()).pathname}`));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/en');
  await dismissConsent(page);
  await page.getByTestId('home-link').click();
  await expect(page).toHaveURL(/\/en$/);
  await page.locator('[data-testid="products-link"]:visible').click();
  await expect(page).toHaveURL(/\/en\/products$/);
  const ssr = await page.request.get('/en/products');
  expect(ssr.status()).toBe(200);
  const html = await ssr.text();
  expect(html).toContain('Our products in 3D');
  expect((html.match(/<article[^>]*class="card/g) ?? []).length).toBeGreaterThanOrEqual(12);
  await expect(page.locator('main article.card').first()).toBeVisible();
  expect(seen.filter((hit) => hit === 'GET /api/models')).toEqual([]);

  await page.getByTestId('home-link').click();
  await expect(page).toHaveURL(/\/en$/);
  await page.locator('[data-testid="contact-link"]:visible').click();
  await expect(page).toHaveURL(/\/en\/contact$/);
  await expect(page.locator('main h1')).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/en');
  await dismissConsent(page);
  await page.getByRole('button', { name: 'Open menu' }).click();
  await page.locator('[data-testid="contact-link"]:visible').click();
  await expect(page).toHaveURL(/\/en\/contact$/);
});

const hero = (page: Page) => page.locator('.hero-carousel');
const active = (page: Page) => hero(page).locator('button[aria-current="true"]');
const film = (page: Page) => hero(page).locator('.hero-slide video');

async function openHome(page: Page) {
  await page.goto('/en');
  await dismissConsent(page);
  await expect(hero(page).getByRole('heading', { level: 1 })).toHaveText('Packaging that sparks joy');
}

test('the city GIF loads first and the production file waits for its slide', async ({ page }) => {
  const media: string[] = [];
  page.on('request', request => media.push(new URL(request.url()).pathname));
  await openHome(page);
  await hero(page).hover();
  await expect(active(page)).toHaveAccessibleName('City scene');
  const gif = hero(page).locator('img[src$=".gif"]');
  await expect.poll(() => gif.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth)).toBe(1384);
  expect(media.some(path => path.endsWith('.mp4'))).toBe(false);
  await expect(page.getByRole('heading', { name: 'City scene' })).toHaveCount(0);
});

test('the carousel rotates in both directions automatically', async ({ page }) => {
  await openHome(page);
  await page.mouse.move(0, 0);
  await expect(active(page)).toHaveAccessibleName('Production video', { timeout: 10000 });
  await expect(active(page)).toHaveAccessibleName('City scene', { timeout: 10000 });
});

test('hover holds the current slide and leaving restarts rotation', async ({ page }) => {
  await openHome(page);
  await hero(page).hover();
  await page.waitForTimeout(7300);
  await expect(active(page)).toHaveAccessibleName('City scene');
  await page.mouse.move(0, 0);
  await expect(active(page)).toHaveAccessibleName('Production video', { timeout: 10000 });
});

test('arrows wrap and the dots directly select both slides', async ({ page }) => {
  await openHome(page);
  const region = hero(page);
  for (const [button, expected] of [
    ['Previous slide', 'Production video'], ['Next slide', 'City scene'],
    ['Production video', 'Production video'], ['City scene', 'City scene'],
  ]) {
    await region.getByRole('button', {name: button, exact: true}).click();
    await expect(active(page)).toHaveAccessibleName(expected);
  }
});

test('the background film decodes, advances silently inline and loops', async ({ page }) => {
  await openHome(page);
  await hero(page).getByRole('button', { name: 'Production video' }).click();
  await expect.poll(() => film(page).evaluate((v: HTMLVideoElement) =>
    v.autoplay && v.loop && v.muted && v.playsInline && v.videoWidth > 0 && v.currentTime > 0)).toBe(true);
  await hero(page).getByRole('button', { name: 'Next slide' }).click();
  await expect.poll(() => film(page).evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
});

test('pause stops both the animation and rotation, and play restores them', async ({ page }) => {
  await openHome(page);
  await hero(page).getByRole('button', { name: 'Pause slideshow' }).click();
  await page.mouse.move(0, 0);
  await expect(hero(page).locator('img[src$=".gif"]')).toHaveCount(0);
  await page.waitForTimeout(7300);
  await expect(active(page)).toHaveAccessibleName('City scene');
  await hero(page).getByRole('button', { name: 'Play slideshow' }).click();
  await expect(hero(page).locator('img[src$=".gif"]')).toBeVisible();
});

test('reduced motion and manual navigation keep both posters static', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const moving: string[] = [];
  page.on('request', r => { if (/\.(gif|mp4)$/.test(r.url())) moving.push(r.url()); });
  await openHome(page);
  await hero(page).getByRole('button', { name: 'Next slide' }).click();
  await expect(hero(page).locator('.hero-slide[data-active="true"] img')).toBeVisible();
  await expect(film(page)).toHaveCount(0);
  expect(moving).toEqual([]);
});

test('missing GIF falls back to the city still and leaves navigation usable', async ({ page }) => {
  await page.route('**/*.gif', route => route.fulfill({status: 404, body: ''}));
  const failed = page.waitForResponse(r => r.url().endsWith('.gif') && r.status() === 404);
  await openHome(page);
  await failed;
  await expect(hero(page).locator('img[src$=".gif"]')).toHaveCount(0);
  await expect(hero(page).locator('.hero-slide[data-active="true"] img')).toBeVisible();
  await hero(page).getByRole('button', { name: 'Next slide' }).click();
  await expect(active(page)).toHaveAccessibleName('Production video');
});

test('failed video keeps its poster and both call-to-action links', async ({ page }) => {
  await page.route('**/*.mp4', route => route.fulfill({status: 404, body: ''}));
  await openHome(page);
  const failed = page.waitForResponse(r => r.url().endsWith('.mp4') && r.status() === 404);
  await hero(page).getByRole('button', { name: 'Next slide' }).click();
  await failed;
  await expect(film(page)).toHaveCount(0);
  await expect(hero(page).locator('.hero-slide[data-active="true"] img')).toBeVisible();
  await expect(hero(page).getByRole('link')).toHaveCount(2);
});

test('full video opens with native controls and Escape restores focus', async ({ page }) => {
  await openHome(page);
  const region = hero(page);
  await region.getByRole('button', { name: 'Next slide' }).click();
  const watch = region.getByRole('button', { name: 'Watch full video' });
  await watch.click();
  const dialog = page.getByRole('dialog', {name: 'Production video'});
  await expect(dialog).toBeVisible();
  await expect.poll(() => dialog.locator('video').evaluate((v:HTMLVideoElement) => v.controls && v.currentTime > 0)).toBe(true);
  await expect.poll(() => film(page).evaluateAll(nodes => nodes.every(v => (v as HTMLVideoElement).paused))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(watch).toBeFocused();
});

test('both overlay links navigate to the localized destinations', async ({ page }) => {
  for (const [label, target] of [['Get a quote', '/en/contact'], ['Explore products in 3D', '/en/products']]) {
    await openHome(page);
    await hero(page).getByRole('link', {name: label, exact: true}).click();
    await expect(page).toHaveURL(new RegExp(target + '$'));
    await expect(page.locator('main h1')).toBeVisible();
  }
});

for (const viewport of [{width:1920,height:1080}, {width:1440,height:900}, {width:390,height:844}]) {
  test(`full-bleed media and reachable controls at ${viewport.width}x${viewport.height}`, async ({page}) => {
    await page.setViewportSize(viewport);
    await openHome(page);
    const region = hero(page);
    const bounds = await region.boundingBox();
    expect(bounds!.width).toBe(viewport.width);
    expect(bounds!.x).toBe(0);
    const header = await page.locator('header.site').boundingBox();
    expect(bounds!.y).toBeCloseTo(header!.y + header!.height, 0);
    await expect(region.locator('.hero-slide img').first()).toHaveCSS('object-fit', 'cover');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    for (const control of await region.locator('a,button:visible').all()) {
      await control.click({trial:true});
    }
    await region.getByRole('button',{name:'Next slide'}).click();
    await expect(film(page)).toHaveCSS('object-fit','cover');
    const box = await film(page).boundingBox();
    expect(box?.width).toBe(bounds!.width);
    expect(box?.height).toBe(bounds!.height);
  });
}
