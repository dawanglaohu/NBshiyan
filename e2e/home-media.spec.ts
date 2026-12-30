import sharp from 'sharp';
import { categoryProducts } from '../src/data/categories';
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
  expect((html.match(/<article[^>]*class="card/g) ?? []).length).toBeGreaterThanOrEqual(categoryProducts.length);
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
const film = (page: Page) => hero(page).locator('video.hero-film');
const city = (page: Page) => hero(page).locator('video.hero-city-motion');
const CITY_MP4_RE = /\/brand\/packjoyu-industrial-city-v3-loop-(?:1384|2000)\.mp4$/;
const FILM_MP4_GLOB = '**/brand/video2-packjoyu-products*.mp4';
const CITY_MP4_GLOB = '**/brand/packjoyu-industrial-city-v3-loop-*.mp4';

async function openHome(page: Page) {
  await page.goto('/en');
  await dismissConsent(page);
  await expect(hero(page).getByRole('heading', { level: 1 })).toHaveText('Custom paper packaging from our own factory');
}

async function expectFilmPlaying(page: Page) {
  await expect(film(page)).toHaveAttribute('data-visible', 'true', {timeout: 16000});
  await expect.poll(() => film(page).evaluate((v: HTMLVideoElement) => !v.paused && v.currentTime > 0)).toBe(true);
}

test('the city MP4 loop is the first media, never fetches the 13.5 MB GIF, and delays the product film', async ({ page }) => {
  const moving: string[] = [];
  page.on('request', r => { if (/\.(gif|mp4)$/.test(r.url())) moving.push(r.url()); });
  await page.setViewportSize({ width: 1440, height: 900 });
  await openHome(page);
  await expect.poll(() => city(page).evaluate((v: HTMLVideoElement) => [v.videoWidth, v.videoHeight])).toEqual([1384, 720]);
  await expect(film(page)).toHaveAttribute('preload', 'none');
  expect(await film(page).getAttribute('src')).toBeNull();
  expect(moving[0]).toMatch(CITY_MP4_RE);
  expect(moving.some((u) => u.endsWith('.gif'))).toBe(false);
  expect(moving.some((u) => /video2-packjoyu-products/.test(u))).toBe(false);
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
  await expect(hero(page).locator('.hero-production')).toHaveCSS('opacity', '0');
  await expect(city(page)).toBeVisible();
  await expectFilmPlaying(page);
  expect(await video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeLessThan(4);
});

test('hover and CTA focus leave the seven-second city timer running', async ({ page }) => {
  await page.addInitScript(() => {
    const observer = new MutationObserver(() => {
      const frame = document.querySelector('.hero-production');
      if (frame && !performance.getEntriesByName('city-visible').length) performance.mark('city-visible');
      if (frame?.querySelector('video[autoplay]')) {
        performance.mark('film-start');
        observer.disconnect();
      }
    });
    observer.observe(document, {childList:true, subtree:true, attributes:true, attributeFilter:['autoplay']});
  });
  await openHome(page);
  await hero(page).hover();
  await hero(page).getByRole('link').first().focus();
  await expectFilmPlaying(page);
  const dwell = await page.evaluate(() => performance.measure('city dwell', 'city-visible', 'film-start').duration);
  expect(dwell).toBeGreaterThanOrEqual(6800);
  expect(dwell).toBeLessThan(12000);
});

test('both slides expose only the chat action and product link', async ({page}) => {
  await openHome(page);
  const region = hero(page);
  for (const checkFilm of [false, true]) {
    if (checkFilm) await expectFilmPlaying(page);
    await expect(region.locator('dialog,video[controls],input')).toHaveCount(0);
    await expect(region.locator('button,[role="button"]')).toHaveCount(1);
    await expect(region.getByRole('button', { name: 'Chat with us', exact: true })).toBeVisible();
    await expect(region.getByRole('link')).toHaveCount(1);
    await expect(region.getByRole('link', { name: 'Explore products in 3D', exact: true })).toBeVisible();
  }
});

test('production footage plays muted inline at normal speed with native looping disabled', async ({page}) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route(FILM_MP4_GLOB, async route => { await held; await route.continue(); });
  try {
    await openHome(page);
    await expect(film(page)).toHaveAttribute('autoplay', '', {timeout:12000});
    await expect(hero(page).locator('.hero-production')).toHaveAttribute('data-visible', 'false', {timeout:500});
    await expect(city(page)).toBeVisible();
  } finally {
    release();
  }
  await expectFilmPlaying(page);
  expect(await film(page).evaluate((v: HTMLVideoElement) => ({
    autoplay:v.autoplay, muted:v.muted, inline:v.playsInline, loop:v.loop, rate:v.playbackRate,
  }))).toEqual({autoplay:true, muted:true, inline:true, loop:false, rate:1});
});

test('a pending city MP4 cannot hold the video timer', async ({page}) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route(CITY_MP4_GLOB, async route => { await held; await route.continue(); });
  try {
    await page.goto('/en', {waitUntil:'domcontentloaded'});
    await expectFilmPlaying(page);
    expect(await city(page).evaluate((v: HTMLVideoElement) => v.readyState)).toBe(0);
  } finally {
    release();
    await page.unrouteAll({behavior:'wait'});
  }
});

test('reduced motion and data saving still paint different city frames and play the compact film', async ({page}) => {
  await page.setViewportSize({width:1440, height:900});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.addInitScript(() => Object.defineProperty(navigator, 'connection', {value: {saveData:true}}));
  await openHome(page);
  await expect(city(page)).toHaveAttribute('src', /loop-1384\.mp4$/);
  await expect.poll(() => city(page).evaluate((v: HTMLVideoElement) => !v.paused && v.readyState >= 2)).toBe(true);
  const bounds = (await city(page).boundingBox())!;
  // The airship is above the copy. Only its animated pixels change inside this crop.
  const clip = {x:Math.round(bounds.x + bounds.width * .13), y:Math.round(bounds.y + bounds.height * .07),
    width:Math.round(bounds.width * .22), height:Math.round(bounds.height * .18)};
  const pixels = async () => sharp(await page.screenshot({clip})).removeAlpha().raw().toBuffer();
  const first = await pixels();
  await expect.poll(async () => {
    const next = await pixels();
    let changed = 0;
    for (let n = 0; n < first.length; n += 3) {
      if (Math.abs(next[n] - first[n]) > 15) changed++;
    }
    return changed;
  }, {timeout:5000}).toBeGreaterThan(50);
  await expectFilmPlaying(page);
  await expect(film(page)).toHaveAttribute('src', /720p60/);
  await expect(hero(page).locator('.hero-production')).toHaveCSS('transition-duration','0s');
});

test('a missing city MP4 uses its still and retries on return from the film', async ({page}) => {
  test.setTimeout(60000);
  let missing = true;
  await page.route(CITY_MP4_GLOB, route => missing ? route.fulfill({status:404,body:''}) : route.continue());
  const failed = page.waitForResponse(r => CITY_MP4_RE.test(r.url()) && r.status()===404);
  await openHome(page);
  await failed;
  await expect(city(page)).toHaveCount(0);
  await expect(hero(page).locator('.hero-backdrop img').first()).toBeVisible();
  await expectFilmPlaying(page);
  missing = false;
  await expect(city(page)).toHaveCount(1, {timeout:30000});
  await expect.poll(() => city(page).evaluate((v: HTMLVideoElement) => v.videoWidth === 1384 || v.videoWidth === 2000)).toBe(true);
});

test('a failed film shows its poster, returns to the city and plays on the next cycle', async ({page}) => {
  test.setTimeout(60000);
  let broken = true;
  await page.route(FILM_MP4_GLOB, route => broken ? route.fulfill({status:404,body:''}) : route.continue());
  await openHome(page);
  const production = hero(page).locator('.hero-production');
  await expect(production).toHaveAttribute('data-visible', 'true', {timeout:15000});
  await expect(production).toHaveCSS('opacity', '1');
  await expect(film(page)).toHaveCSS('opacity', '0');
  await expect(production.locator('img')).toBeVisible();
  await expect(production).toHaveAttribute('data-visible', 'false', {timeout:18000});
  broken = false;
  await expectFilmPlaying(page);
});

test('changing reduced motion while the film plays keeps the current slide', async ({page}) => {
  await openHome(page);
  await expectFilmPlaying(page);
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(hero(page).locator('.hero-production')).toHaveCSS('transition-duration','0s');
  await expectFilmPlaying(page);
});

test('hero opens chat in place and the product link navigates to the catalog', async ({page}) => {
  await openHome(page);
  await hero(page).getByRole('button', { name: 'Chat with us', exact: true }).click();
  await expect(page).toHaveURL('/en');
  await expect(page.getByTestId('chat-message')).toBeEditable();
  await page.getByTestId('chat-close').click();
  await hero(page).getByRole('link', { name: 'Explore products in 3D', exact: true }).click();
  await expect(page).toHaveURL('/en/products');
  await expect(page.locator('main h1')).toBeVisible();
});

for (const viewport of [{width:1920,height:1080}, {width:1440,height:900}, {width:390,height:844}]) {
  test(`the city MP4 loop and product film share a stable hero at ${viewport.width}x${viewport.height}`, async ({page}) => {
    await page.setViewportSize(viewport);
    await openHome(page);
    const region=hero(page);
    const box=await region.boundingBox();
    expect(box!.x).toBe(0);
    expect(box!.width).toBe(viewport.width);
    expect(Math.abs(box!.height - viewport.width * 720 / 1384)).toBeLessThan(1);
    const header=await page.locator('header.site').boundingBox();
    expect(box!.y).toBeCloseTo(viewport.width >= 768 ? 0 : header!.y + header!.height, 0);
    await expect(city(page)).toHaveAttribute('src', viewport.width >= 1489 ? /loop-2000\.mp4$/ : /loop-1384\.mp4$/);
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

test('transparent header adapts contrast across hero, scroll, and inner pages', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await openHome(page);
  const header = page.locator('header.site');
  const logo = header.locator('> a.logo');
  const navLink = header.locator('> nav.nav-desktop > a').first();
  const cta = header.locator('> nav.nav-desktop .btn.sm');

  // Top of home: transparent overlay over hero with crisp white text & white CTA
  await expect(header).toHaveAttribute('data-header-tone', 'hero');
  await expect(logo).toHaveCSS('color', 'rgb(255, 255, 255)');
  await expect(navLink).toHaveCSS('color', 'rgb(255, 255, 255)');
  await expect(cta).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await expect(cta).toHaveCSS('color', 'rgb(0, 0, 0)');
  await expect(header).toHaveCSS('border-bottom-color', 'rgba(0, 0, 0, 0)');

  // Scroll past threshold: frosted light backdrop with dark text
  await page.evaluate(() => window.scrollTo({ top: 320, behavior: 'instant' }));
  await expect(header).toHaveAttribute('data-header-tone', 'scrolled');
  await expect(logo).toHaveCSS('color', 'rgb(0, 0, 0)');
  await expect(cta).toHaveCSS('background-color', 'rgb(0, 0, 0)');
  await expect(cta).toHaveCSS('color', 'rgb(255, 255, 255)');

  // Navigate to inner page: frosted light surface with dark text
  await page.goto('/en/products');
  await expect(header).toHaveAttribute('data-header-tone', 'surface');
  await expect(logo).toHaveCSS('color', 'rgb(0, 0, 0)');
  await expect(navLink).toHaveCSS('color', 'rgb(0, 0, 0)');
});
