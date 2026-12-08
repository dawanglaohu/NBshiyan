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
const film = (page: Page) => hero(page).locator('video');
const city = (page: Page) => hero(page).locator('img[src$=".gif"]');

async function openHome(page: Page) {
  await page.goto('/en');
  await dismissConsent(page);
  await expect(hero(page).getByRole('heading', { level: 1 })).toHaveText('Packaging that sparks joy');
}

async function expectFilmPlaying(page: Page) {
  await expect(film(page)).toHaveAttribute('data-visible', 'true', {timeout: 16000});
  await expect.poll(() => film(page).evaluate((v: HTMLVideoElement) => !v.paused && v.currentTime > 0)).toBe(true);
}

test('the city GIF is the first media and has its original landscape dimensions', async ({ page }) => {
  const moving: string[] = [];
  page.on('request', r => { if (/\.(gif|mp4)$/.test(r.url())) moving.push(r.url()); });
  await openHome(page);
  await expect.poll(() => city(page).evaluate((img: HTMLImageElement) => [img.naturalWidth, img.naturalHeight])).toEqual([1384, 720]);
  await expect(film(page)).toHaveAttribute('preload', 'auto');
  expect(moving[0]).toMatch(/\.gif$/);
  expect(await film(page).evaluate((v: HTMLVideoElement) => v.paused && v.currentTime === 0)).toBe(true);
  await expect(page.getByRole('heading', {name: 'City scene'})).toHaveCount(0);
});

test('the film ends naturally and a second cycle starts at the beginning', async ({ page }) => {
  test.setTimeout(90000);
  await openHome(page);
  await expectFilmPlaying(page);
  const video = film(page);
  const duration = await video.evaluate((v: HTMLVideoElement) => v.duration);
  expect(duration).toBeGreaterThan(10);
  const lastFrame = await video.evaluate((v: HTMLVideoElement) => new Promise<number>(resolve => {
    if (v.ended) resolve(v.currentTime);
    else v.addEventListener('ended', () => resolve(v.currentTime), {once:true});
  }));
  expect(lastFrame).toBeCloseTo(duration, 1);
  await expect(video).toHaveAttribute('data-visible', 'false');
  await expect(video).toHaveCSS('opacity', '0');
  await expect(city(page)).toBeVisible();
  await expectFilmPlaying(page);
  expect(await video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeLessThan(4);
});

test('the GIF stays on screen for seven seconds even with pointer and keyboard focus inside the hero', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openHome(page);
  await hero(page).hover();
  await hero(page).getByRole('link').first().focus();
  const timing = page.evaluate(() => new Promise<number>(resolve => {
    let started = 0;
    const el = document.querySelector('.hero-backdrop')!;
    el.addEventListener('load', e => {
      if (!started && e.target instanceof HTMLImageElement && e.target.src.endsWith('.gif')) started = performance.now();
    }, true);
    const observer = new MutationObserver(() => {
      if (el.querySelector('video[autoplay]')) {
        observer.disconnect();
        resolve(performance.now() - started);
      }
    });
    observer.observe(el, {attributes:true, attributeFilter:['autoplay'], subtree:true});
  }));
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const elapsed = await timing;
  expect(elapsed).toBeGreaterThanOrEqual(6800);
  expect(elapsed).toBeLessThan(12000);
});

test('both slides expose only the two business links', async ({page}) => {
  await openHome(page);
  const region = hero(page);
  for (const checkFilm of [false, true]) {
    if (checkFilm) await expectFilmPlaying(page);
    await expect(region.locator('button,dialog,video[controls],input,[role="button"]')).toHaveCount(0);
    await expect(region.getByRole('link')).toHaveCount(2);
  }
});

test('production footage plays muted inline at normal speed with native looping disabled', async ({page}) => {
  await openHome(page);
  await expectFilmPlaying(page);
  expect(await film(page).evaluate((v: HTMLVideoElement) => ({
    autoplay:v.autoplay, muted:v.muted, inline:v.playsInline, loop:v.loop, rate:v.playbackRate,
  }))).toEqual({autoplay:true, muted:true, inline:true, loop:false, rate:1});
});

test('the city remains visible while the video is buffering', async ({page}) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const request = page.waitForRequest(r => r.url().endsWith('.mp4'));
  await page.route('**/*.mp4', async route => { await held; await route.continue(); });
  try {
    await openHome(page);
    await request;
    await expect(film(page)).toHaveAttribute('autoplay', '', {timeout:12000});
    await expect(film(page)).toHaveCSS('opacity', '0');
    await expect(city(page)).toBeVisible();
  } finally {
    release();
  }
  await expectFilmPlaying(page);
});

test('reduced motion keeps the uncropped city poster without fetching moving media', async ({page}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  const moving: string[] = [];
  page.on('request', r => { if (/\.(gif|mp4)$/.test(r.url())) moving.push(r.url()); });
  await openHome(page);
  await expect(hero(page).locator('.hero-backdrop img')).toHaveCSS('object-fit','contain');
  await expect(city(page)).toHaveCount(0);
  await expect(film(page)).toHaveCount(0);
  expect(moving).toEqual([]);
});

test('missing GIF uses the city still and the production video still starts', async ({page}) => {
  await page.route('**/*.gif', route => route.fulfill({status:404,body:''}));
  const failed = page.waitForResponse(r => r.url().endsWith('.gif') && r.status()===404);
  await openHome(page);
  await failed;
  await expect(city(page)).toHaveCount(0);
  await expect(hero(page).locator('.hero-backdrop img').first()).toBeVisible();
  await expectFilmPlaying(page);
});

test('failed video leaves the GIF and both links available', async ({page}) => {
  await page.route('**/*.mp4', route => route.fulfill({status:404,body:''}));
  const failed = page.waitForResponse(r => r.url().endsWith('.mp4') && r.status()===404);
  await openHome(page);
  await failed;
  await expect(film(page)).toHaveCount(0);
  await expect(city(page)).toBeVisible();
  await expect(hero(page).getByRole('link')).toHaveCount(2);
});

test('enabling reduced motion during the film restores the city poster', async ({page}) => {
  await openHome(page);
  await expectFilmPlaying(page);
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(film(page)).toHaveCount(0);
  await expect(city(page)).toHaveCount(0);
  await expect(hero(page).locator('.hero-backdrop img')).toBeVisible();
});

test('both overlay links navigate to the localized destinations', async ({page}) => {
  for (const [label, target] of [['Get a quote', '/en/contact'], ['Explore products in 3D', '/en/products']]) {
    await openHome(page);
    await hero(page).getByRole('link', {name: label, exact:true}).click();
    await expect(page).toHaveURL(new RegExp(target+'$'));
    await expect(page.locator('main h1')).toBeVisible();
  }
});

for (const viewport of [{width:1920,height:1080}, {width:1440,height:900}, {width:390,height:844}]) {
  test(`the full GIF and video share a stable hero at ${viewport.width}x${viewport.height}`, async ({page}) => {
    await page.setViewportSize(viewport);
    await openHome(page);
    const region=hero(page);
    const box=await region.boundingBox();
    expect(box!.x).toBe(0);
    expect(box!.width).toBe(viewport.width);
    expect(Math.abs(box!.height - viewport.width * 720 / 1384)).toBeLessThan(1);
    const header=await page.locator('header.site').boundingBox();
    expect(box!.y).toBeCloseTo(header!.y + header!.height, 0);
    await expect(city(page)).toHaveCSS('object-fit','contain');
    expect(await city(page).boundingBox()).toEqual(box);
    await expectFilmPlaying(page);
    await expect(film(page)).toHaveCSS('object-fit','cover');
    expect(await film(page).boundingBox()).toEqual(box);
    expect(await region.boundingBox()).toEqual(box);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    for (const link of await region.getByRole('link').all()) await link.click({trial:true});
  });
}
