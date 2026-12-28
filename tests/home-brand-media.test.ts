import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { dirname, delimiter } from 'node:path';
import { execFileSync } from 'node:child_process';
import { BRAND_MEDIA } from '../src/lib/home/brandMedia';
const approved = [
  'packjoyu-industrial-city-v3.png',
  'packjoyu-industrial-city-v3-loop.gif',
  'packjoyu-industrial-city-v3-loop-poster.png',
  'video2-packjoyu-products-v3.mp4',
  'video2-packjoyu-products-web-720p60-v3.mp4',
  'video2-packjoyu-products-v3-poster-12233ms.jpg',
];

test('every public brand release copy retains the exact approved media bytes', () => {
  const hash = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex');
  for (const name of approved) {
    assert.equal(hash(`public/brand/${name}`), hash(`docs/brand-media/static/held/${name}`), name);
  }
});

test('city pause still publishes the delivered responsive webp pair and keeps the png', () => {
  assert.equal(statSync('public/brand/packjoyu-industrial-city-v3-loop-poster-1384.webp').size, 160922);
  assert.equal(statSync('public/brand/packjoyu-industrial-city-v3-loop-poster-2000.webp').size, 294336);
  assert.equal(statSync('public/brand/packjoyu-industrial-city-v3-loop-poster.png').size, statSync('docs/brand-media/static/held/packjoyu-industrial-city-v3-loop-poster.png').size);
});

test('home share-image renderer reads the selected website poster instead of a reference-hero regex', () => {
  const require = createRequire(import.meta.url);
  const playwrightModules = dirname(dirname(require.resolve('playwright/package.json', { paths: [require.resolve('@playwright/test/package.json')] })));
  const result = execFileSync(process.execPath, ['--input-type=module', '-e', "import * as renderer from './design/og-src/render-og.mjs'; process.stdout.write(renderer.HOME_POSTER_SOURCE ?? 'missing-selected-poster');"], {
    encoding: 'utf8', env: { ...process.env, NODE_PATH: [playwrightModules, process.env.NODE_PATH].filter(Boolean).join(delimiter) },
  });
  assert.equal(result, BRAND_MEDIA.video.poster);
});

test('hero city scene uses lightweight MP4 loops and delays the product film instead of loading the 13.5 MB GIF', () => {
  const gifSize = statSync(`public${BRAND_MEDIA.scene.gif}`).size;
  const mp4Size = statSync(`public${BRAND_MEDIA.scene.mp4}`).size;
  const largeMp4Size = statSync(`public${BRAND_MEDIA.scene.largeMp4}`).size;
  assert.equal(BRAND_MEDIA.scene.mp4, '/brand/packjoyu-industrial-city-v3-loop-1384.mp4');
  assert.equal(BRAND_MEDIA.scene.largeMp4, '/brand/packjoyu-industrial-city-v3-loop-2000.mp4');
  assert.ok(mp4Size > 0 && mp4Size < 1_200_000, `expected <1.2 MB 1384 MP4, got ${mp4Size}`);
  assert.ok(largeMp4Size > mp4Size && largeMp4Size < 2_200_000, `expected <2.2 MB 2000 MP4, got ${largeMp4Size}`);
  assert.ok(largeMp4Size * 5 < gifSize, 'MP4 loops must stay dramatically smaller than the original GIF');

  const heroSrc = readFileSync('src/components/layout/HeroCarousel.tsx', 'utf8');
  assert.doesNotMatch(heroSrc, /BRAND_MEDIA\.scene\.gif/, 'HeroCarousel must not render the 13.5 MB GIF');
  assert.match(heroSrc, /<video[^>]*className="hero-city-motion"[^>]*src=\{BRAND_MEDIA\.scene\[profile\.city\]\}/);
  assert.match(heroSrc, /className="hero-film"[\s\S]*?src=\{filmArmed && profile \? BRAND_MEDIA\.video\[profile\.video\] : undefined\}[\s\S]*?preload="none"/);
  assert.doesNotMatch(heroSrc, /className="hero-film"[\s\S]*?preload="auto"/);

  const heroCss = readFileSync('src/components/layout/HeroCarousel.css', 'utf8');
  assert.match(heroCss, /\.hero-city-motion[\s\S]*object-fit:\s*contain/);
});
