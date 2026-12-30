import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const header = readFileSync(new URL('../src/components/layout/SiteHeader.tsx', import.meta.url), 'utf8');
const css = readFileSync(new URL('../src/app/globals.css', import.meta.url), 'utf8');
const heroCss = readFileSync(new URL('../src/components/layout/HeroCarousel.css', import.meta.url), 'utf8');

test('SiteHeader sets semantic data-header-tone for home hero, scrolled, and inner surface without inline style', () => {
  assert.match(header, /const isHome = pathname === '\/';/);
  assert.match(header, /const headerTone = isHome \? \(scrolled \? 'scrolled' : 'hero'\) : 'surface';/);
  assert.match(header, /<header className="site" data-header-tone=\{headerTone\}>/);
  assert.doesNotMatch(header, /style=\{/);
});

test('globals.css keeps home hero header transparent with high-contrast white text and frosted fallback on scroll/inner pages', () => {
  assert.match(css, /header\.site\[data-header-tone="hero"\],\s*header\.site\[data-header-tone="scrolled"\]\{\s*margin-bottom:calc\(-1 \* var\(--header-h\)\);/);
  assert.match(css, /header\.site\[data-header-tone="hero"\]\{[^}]*background-origin:border-box;[^}]*background-repeat:no-repeat;[^}]*border-bottom-color:transparent;[^}]*color:#ffffff;/);
  assert.match(css, /header\.site\[data-header-tone="hero"\] > \.nav-desktop \.lang-btn\{[^}]*color:#ffffff;/);
  assert.match(css, /header\.site\[data-header-tone="hero"\] > \.nav-desktop \.btn\.sm\{[^}]*background:#ffffff;[^}]*color:#000000;/);
  assert.match(css, /header\.site\{[^}]*backdrop-filter:blur\(12px\)/);
  assert.match(css, /@media \(max-width:767px\)\{\s*header\.site\{[^}]*background:transparent;/);
});

test('HeroCarousel.css offsets desktop copy below transparent overlay header without affecting mobile height', () => {
  assert.match(heroCss, /@media \(min-width: 768px\)\s*\{\s*\.hero-copy \{ padding-top:/);
});
