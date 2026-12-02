import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import sharp from 'sharp';
import { expect, test, type Locator, type Page, type Response, type TestInfo } from '@playwright/test';

const SLUG = 'corrugated-boxes';
const MODEL = /^\/models\/corrugated-box\.anim\.0d57c36a(?:\.lod0)?\.glb$/;
const RELEASE_FILE = 'docs/brand-media/static/selected-media-release.json';
const DERIVATIVE_FILE = 'docs/acceptance/visitor-media/runtime-media.json';
const cases = [
  { locale: 'en', width: 1920, height: 1080, touch: false, size: '2000' },
  { locale: 'ru', width: 1440, height: 900, touch: false, size: '1384' },
  { locale: 'ru', width: 390, height: 844, touch: true, size: '1384' },
] as const;
const words = {
  en: { menu: 'Open menu', reject: 'Reject all', alt: 'PackJoyU conceptual illustrations of custom packaging and printed products' },
  ru: { menu: 'Открыть меню', reject: 'Отклонить все', alt: 'Условные иллюстрации PackJoyU: упаковка и печатная продукция на заказ' },
};

type Checksum = { path: string; sha256: string };
type NetworkHit = { path: string; status: number; range: string | null; type: string | null };

function sha256(bytes: Buffer) {
  return createHash('sha256').update(bytes).digest('hex');
}

function watchNetwork(page: Page, origin: string) {
  const requests: string[] = [];
  const responses: NetworkHit[] = [];
  const images = new Map<string, Response>();
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.origin === origin) requests.push(url.pathname);
  });
  page.on('response', (response) => {
    const url = new URL(response.url());
    if (url.origin !== origin) return;
    const src = url.pathname + url.search;
    const headers = response.headers();
    if (headers['content-type']?.startsWith('image/') && response.status() === 200) images.set(src, response);
    responses.push({
      path: src,
      status: response.status(),
      range: headers['content-range'] ?? null,
      type: headers['content-type'] ?? null,
    });
  });
  return { requests, responses, images };
}

async function checkBytes(page: Page, hits: NetworkHit[], src: string, expectedSha: string, mime: RegExp) {
  const succeeded = (hit: NetworkHit) => hit.path === src && [200, 206].includes(hit.status);
  await expect.poll(() => hits.find(succeeded), { message: 'Browser response for ' + src }).toBeDefined();
  const observed = hits.find(succeeded);
  if (!observed) throw new Error('No successful browser response for ' + src);
  expect(observed.type).toMatch(mime);

  // Chromium asks for ranges for MP4. Hash a full same-origin GET of the observed URL.
  const response = await page.request.get(src);
  expect(response.status()).toBe(200);
  expect(response.headers()['content-type']).toMatch(mime);
  const body = await response.body();
  expect(sha256(body), src).toBe(expectedSha);
  return { ...observed, fullBytes: body.length, sha256: expectedSha };
}

async function imageSource(image: Locator) {
  await image.scrollIntoViewIfNeeded();
  await expect.poll(() => image.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
  return image.evaluate((el: HTMLImageElement) => {
    const src = new URL(el.currentSrc);
    if (src.origin !== location.origin) throw new Error('Unexpected image origin: ' + src.origin);
    return src.pathname + src.search;
  });
}

async function checkHeroPoster(page: Page, images: Map<string, Response>, src: string, expectedSha: string) {
  const master = '/brand/video2-packjoyu-products-v3-poster-12233ms.jpg';
  const optimizer = new URL(src, page.url());
  expect(optimizer.pathname).toBe('/_next/image');
  expect(optimizer.searchParams.get('url')).toBe(master);
  await expect.poll(() => images.has(src)).toBe(true);
  const optimized = images.get(src);
  if (!optimized) throw new Error('No browser image response for ' + src);
  const original = await page.request.get(master);
  expect(optimized.status()).toBe(200);
  expect(optimized.headers()['content-type']).toMatch(/^image\//);
  expect(original.status()).toBe(200);
  expect(original.headers()['content-type']).toMatch(/^image\/jpeg/);
  const [output, input] = await Promise.all([optimized.body(), original.body()]);
  expect(sha256(input)).toBe(expectedSha);
  const pixels = (bytes: Buffer) => sharp(bytes).resize(192, 108).removeAlpha().raw().toBuffer();
  const [a, b] = await Promise.all([pixels(output), pixels(input)]);
  expect(a.length).toBe(b.length);
  const meanAbsoluteRgbDiff = a.reduce((sum, sample, i) => sum + Math.abs(sample - b[i]), 0) / a.length;
  expect(meanAbsoluteRgbDiff).toBeLessThan(4);
  return {
    src, status: optimized.status(), contentType: optimized.headers()['content-type'],
    master, masterSha256: expectedSha, optimizedSha256: sha256(output), meanAbsoluteRgbDiff,
  };
}

async function videoState(video: Locator) {
  return video.evaluate((el: HTMLVideoElement) => ({
    src: el.currentSrc ? new URL(el.currentSrc).pathname : '',
    paused: el.paused,
    muted: el.muted,
    inline: el.playsInline,
    loop: el.loop,
    currentTime: el.currentTime,
    decodedWidth: el.videoWidth,
    sameOrigin: el.currentSrc && new URL(el.currentSrc).origin === location.origin,
    duration: el.duration,
  }));
}

async function rejectOptional(page: Page, locale: keyof typeof words) {
  const reject = page.getByRole('button', { name: words[locale].reject, exact: true });
  await reject.click();
  await expect(reject).toBeHidden();
}

async function camera(stage: Locator) {
  return stage.evaluate((el: HTMLElement) => {
    const { cameraDistance, azimuth, polar, minDistance, maxDistance } = el.dataset;
    return {
      distance: Number(cameraDistance), azimuth: Number(azimuth), polar: Number(polar),
      min: Number(minDistance), max: Number(maxDistance),
    };
  });
}

async function dragModel(page: Page, stage: Locator, touch: boolean) {
  const box = await stage.boundingBox();
  if (!box) throw new Error('Model viewport has no visible bounds');
  const x = box.x + box.width * 0.34;
  const y = box.y + box.height * 0.45;
  if (!touch) {
    await page.mouse.move(x, y);
    await page.mouse.down();
    try {
      await page.mouse.move(x + 72, y + 23, { steps: 10 });
    } finally {
      await page.mouse.up();
    }
    return;
  }

  await page.touchscreen.tap(x, y);
  await expect(stage.getByTestId('model-finish')).toBeVisible();
  const client = await page.context().newCDPSession(page);
  try {
    await client.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] });
    for (let step = 1; step <= 10; step += 1) {
      await client.send('Input.dispatchTouchEvent', {
        type: 'touchMove', touchPoints: [{ x: x + step * 7, y: y + step * 2 }],
      });
    }
    await client.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  } finally {
    await client.detach();
  }
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  const root = process.env.M7T1_EVIDENCE_DIR;
  if (!root) return;
  const dir = path.join(root, info.title.split(' ').slice(-2).join('-'));
  await mkdir(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, name + '.png') });
}

async function geometry(page: Page, selectors: string[]) {
  return page.evaluate((list) => {
    const elements = Object.fromEntries(list.map((selector) => {
      const el = document.querySelector(selector);
      if (!el) throw new Error('Missing geometry target ' + selector);
      const { x, y, width, height } = el.getBoundingClientRect();
      const { position, pointerEvents, objectFit, display } = getComputedStyle(el);
      return [selector, { x, y, width, height, position, pointerEvents, objectFit, display }];
    }));
    return {
      viewport: { width: innerWidth, height: innerHeight, devicePixelRatio },
      overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      elements,
    };
  }, selectors);
}

for (const { locale, width, height, touch, size } of cases) {
  test.describe('Visitor media at ' + width, () => {
    test.use({ viewport: { width, height }, hasTouch: touch, reducedMotion: 'reduce' });

    test('M7-T1 selected media to real GLB and inquiry ' + locale + ' ' + width, async ({ page, baseURL }, info) => {
      test.setTimeout(100_000);
      const selected: { deliverables: Checksum[] } = JSON.parse(await readFile(RELEASE_FILE, 'utf8'));
      const derivatives: { files: Checksum[] } = JSON.parse(await readFile(DERIVATIVE_FILE, 'utf8'));
      const registered = new Map([...selected.deliverables, ...derivatives.files].map((item) => ['/' + item.path.slice('public/'.length), item.sha256]));
      const network = watchNetwork(page, new URL(baseURL!).origin);
      const verifyMedia = (src: string, mime: RegExp) => {
        const expected = registered.get(src);
        if (!expected) throw new Error('Unregistered published asset: ' + src);
        return checkBytes(page, network.responses, src, expected, mime);
      };
      expect((await page.goto('/' + locale))?.status()).toBe(200);
      await rejectOptional(page, locale);
      const hero = page.getByTestId('home-video');
      const scene = page.getByTestId('brand-scene');
      const heroVideo = hero.locator('video');
      const cityVideo = page.getByTestId('brand-scene-video');
      const poster = await imageSource(hero.locator('.hero-media-poster'));
      const posterMaster = registered.get('/brand/video2-packjoyu-products-v3-poster-12233ms.jpg');
      if (!posterMaster) throw new Error('Unregistered hero poster');
      const heroPoster = await checkHeroPoster(page, network.images, poster, posterMaster);
      await expect(heroVideo).toHaveCount(0);
      await expect(cityVideo).toHaveCount(0);
      expect(network.requests.filter((src) => src.endsWith('.mp4'))).toEqual([]);
      await screenshot(page, info, '00-home-poster');

      await hero.getByRole('button').click();
      await expect.poll(async () => (await videoState(heroVideo)).currentTime).toBeGreaterThan(0);
      const heroPlaying = await videoState(heroVideo);
      expect(heroPlaying).toMatchObject({ muted: true, inline: true, sameOrigin: true, paused: false });
      expect(heroPlaying.src).toBe(touch ? '/brand/video2-packjoyu-products-web-720p60-v3.mp4' : '/brand/video2-packjoyu-products-v3.mp4');
      const heroResponse = await verifyMedia(heroPlaying.src, /^video\/mp4/);
      await hero.locator('button[aria-pressed]').click();
      await expect.poll(async () => (await videoState(heroVideo)).paused).toBe(true);

      const cityStillSrc = await imageSource(page.getByTestId('brand-scene-still'));
      expect(cityStillSrc).toBe('/brand/packjoyu-industrial-city-v3-loop-poster-' + size + '.webp');
      const cityStill = await verifyMedia(cityStillSrc, /^image\/webp/);
      await expect(cityVideo).toHaveCount(0);
      const sceneControl = scene.getByRole('button');
      await sceneControl.click();
      await expect(cityVideo).toHaveAttribute('data-revealed', '1');
      await expect.poll(async () => (await videoState(cityVideo)).currentTime).toBeGreaterThan(0);
      const cityPlaying = await videoState(cityVideo);
      expect(cityPlaying).toMatchObject({ muted: true, inline: true, sameOrigin: true, loop: true, paused: false, duration: 30.08 });
      expect(cityPlaying.src).toBe('/brand/packjoyu-industrial-city-v3-loop-' + size + '.mp4');
      const cityResponse = await verifyMedia(cityPlaying.src, /^video\/mp4/);
      expect(network.requests.indexOf(heroPlaying.src)).toBeLessThan(network.requests.indexOf(cityPlaying.src));
      await screenshot(page, info, '01-city-playing');
      await sceneControl.click();
      await expect(scene).toHaveAttribute('data-user-paused', '1');
      await expect.poll(async () => (await videoState(cityVideo)).paused).toBe(true);
      const frozen = await videoState(cityVideo);

      const artwork = page.getByTestId('company-artwork');
      const artworkSrc = await imageSource(artwork);
      expect(artworkSrc).toMatch(/^\/brand\/company\/company-introduction-v3-en-crop-\d+\.[a-f0-9]+\.webp$/);
      await expect(artwork).toHaveAttribute('alt', words[locale].alt);
      const company = await verifyMedia(artworkSrc, /^image\/webp/);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await expect(scene).toHaveAttribute('data-in-view', '0');
      await sceneControl.scrollIntoViewIfNeeded();
      await expect(scene).toHaveAttribute('data-in-view', '1');
      await expect(sceneControl).toHaveAttribute('aria-pressed', 'false');
      expect(await videoState(cityVideo)).toEqual(frozen);
      expect(await videoState(heroVideo)).toMatchObject({ paused: true });
      const homepage = await geometry(page, ['header.site', '.hero-media', '.brand-scene-media', '[data-testid="company-artwork"]']);
      expect(homepage.overflowX).toBe(0);
      expect(homepage.elements['.brand-scene-media'].width).toBeGreaterThan(0);

      const homeMedia = [...new Set(network.requests.filter((src) => /\.(?:gif|mp4|webm|jpe?g|png|webp|pdf)$/i.test(src)))];
      expect(homeMedia.filter((src) => /\.gif$|\/hero(?:[/. -]|$)|\/held\/|\/reference\/|video2\.mp4|banner1_1654824049643|video_1654824102804/i.test(src))).toEqual([]);
      expect(homeMedia.filter((src) => /\.(?:mp4|webm)$/i.test(src)).sort()).toEqual([heroPlaying.src, cityPlaying.src].sort());

      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      if (touch) {
        await page.getByRole('button', { name: words[locale].menu, exact: true }).tap();
        await page.locator('#mobile-menu').getByTestId('products-link').tap();
      } else {
        await page.locator('header.site .nav-desktop').getByTestId('products-link').click();
      }
      await expect(page).toHaveURL(new RegExp('/' + locale + '/products$'));
      const card = page.locator('article#' + SLUG);
      const stage = card.getByTestId('product-viewport');
      await stage.scrollIntoViewIfNeeded();
      await expect(stage).toHaveAttribute('data-slug', SLUG);
      await expect(stage).toHaveAttribute('data-model-state', 'ready', { timeout: 30_000 });
      await expect(stage).toHaveAttribute('data-framed', '1');
      await expect(stage.getByTestId('model-fallback')).toHaveCount(0);
      await expect.poll(() => network.responses.filter((hit) => MODEL.test(hit.path) && hit.status === 200).length).toBeGreaterThan(0);
      const modelPaths = [...new Set(network.responses.filter((hit) => MODEL.test(hit.path) && hit.status === 200).map((hit) => hit.path))];
      const models = [];
      for (const modelSrc of modelPaths) {
        const file = await readFile('public' + modelSrc);
        expect(file.subarray(0, 4).toString()).toBe('glTF');
        models.push(await checkBytes(page, network.responses, modelSrc, sha256(file), /^(?:model\/gltf-binary|application\/octet-stream)/));
      }
      await expect(stage).toHaveAttribute('data-spinning', '0');
      const initial = await camera(stage);
      expect(initial.distance).toBeGreaterThanOrEqual(initial.min - 0.0001);
      expect(initial.distance).toBeLessThanOrEqual(initial.max + 0.0001);
      await screenshot(page, info, '02-model-initial');

      await dragModel(page, stage, touch);
      await expect.poll(async () => Math.abs((await camera(stage)).azimuth - initial.azimuth)).toBeGreaterThan(0.05);
      const dragged = await camera(stage);
      const zoom = card.getByTestId('model-zoom-in');
      if (touch) await zoom.tap();
      else await zoom.click();
      await expect.poll(async () => (await camera(stage)).distance).toBeLessThan(dragged.distance);
      const zoomed = await camera(stage);
      await stage.scrollIntoViewIfNeeded();
      await screenshot(page, info, '03-model-dragged');

      const resetButton = card.getByTestId('model-reset');
      if (touch) await resetButton.tap();
      else await resetButton.click();
      await expect.poll(() => camera(stage)).toEqual(initial);
      const reset = await camera(stage);
      await expect(card.getByRole('heading', { level: 2 })).toBeVisible();
      const name = (await card.getByRole('heading', { level: 2 }).innerText()).trim();
      expect(name).not.toBe('');
      await expect(card.locator('.specs li')).toHaveCount(3);
      const inquiry = card.getByTestId('inquire-product');
      await expect(inquiry).toHaveAttribute('data-slug', SLUG);
      await expect(inquiry).toHaveAttribute('href', '/' + locale + '/contact?product=' + SLUG);
      const product = await geometry(page, ['#' + SLUG + ' .stage', '#' + SLUG + ' .views', '#' + SLUG + ' .specs', '#' + SLUG + ' [data-testid="inquire-product"]']);
      expect(product.overflowX).toBe(0);
      const stageBox = product.elements['#' + SLUG + ' .stage'];
      const controlsBox = product.elements['#' + SLUG + ' .views'];
      expect(stageBox.height).toBeGreaterThanOrEqual(touch ? 240 : 360);
      expect(controlsBox.y + 1).toBeGreaterThanOrEqual(stageBox.y + stageBox.height);
      await stage.scrollIntoViewIfNeeded();
      await screenshot(page, info, '04-model-reset');

      if (touch) await inquiry.tap();
      else await inquiry.click();
      await expect(page).toHaveURL(new RegExp('/' + locale + '/contact\\?product=' + SLUG + '$'));
      const context = page.getByTestId('inquiry-product-context');
      await expect(context.getByText(name, { exact: true })).toBeVisible();
      await expect(context.locator('li')).toHaveCount(3);
      const contact = await geometry(page, ['[data-testid="inquiry-product-context"]']);
      expect(contact.overflowX).toBe(0);
      await context.scrollIntoViewIfNeeded();
      await screenshot(page, info, '05-inquiry-context');
      const evidence = { locale, width, height, touch, homeMedia, heroPoster, heroResponse, heroPlaying, cityStill, cityResponse, cityPlaying, frozen, company, homepage, models, initial, dragged, zoomed, reset, product, contact, productSlug: SLUG, name };
      await info.attach('visitor-media', { body: Buffer.from(JSON.stringify(evidence, null, 2)), contentType: 'application/json' });
      if (process.env.M7T1_EVIDENCE_DIR) {
        await writeFile(path.join(process.env.M7T1_EVIDENCE_DIR, locale + '-' + width, 'evidence.json'), JSON.stringify(evidence, null, 2));
      }
    });
  });
}

test('M7-T1 city pauses outside the viewport and preserves manual pause after returning', async ({ page, baseURL }, info) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const network = watchNetwork(page, new URL(baseURL!).origin);
  expect((await page.goto('/en'))?.status()).toBe(200);
  await rejectOptional(page, 'en');
  const scene = page.getByTestId('brand-scene');
  const video = page.getByTestId('brand-scene-video');
  await expect(scene).toHaveAttribute('data-in-view', '0');
  expect(network.requests.some((src) => src.includes('industrial-city-v3-loop-') && src.endsWith('.mp4'))).toBe(false);
  await scene.getByRole('button').scrollIntoViewIfNeeded();
  await expect(video).toHaveAttribute('data-revealed', '1');
  await expect.poll(async () => (await videoState(video)).paused).toBe(false);

  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await expect(scene).toHaveAttribute('data-in-view', '0');
  await expect.poll(async () => (await videoState(video)).paused).toBe(true);
  await scene.getByRole('button').scrollIntoViewIfNeeded();
  await expect.poll(async () => (await videoState(video)).paused).toBe(false);
  await scene.getByRole('button').click();
  await expect(scene).toHaveAttribute('data-user-paused', '1');
  const before = await videoState(video);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await expect(scene).toHaveAttribute('data-in-view', '0');
  await scene.getByRole('button').scrollIntoViewIfNeeded();
  await expect(scene).toHaveAttribute('data-in-view', '1');
  await expect(scene).toHaveAttribute('data-page-visible', '1');
  await expect(scene).toHaveAttribute('data-user-paused', '1');
  const after = await videoState(video);
  expect(after).toEqual(before);
  await info.attach('city-lifecycle', {
    body: Buffer.from(JSON.stringify({ before, after }, null, 2)),
    contentType: 'application/json',
  });
});
