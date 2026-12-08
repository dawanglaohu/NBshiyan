import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8');
const css = read('../src/app/globals.css');
const fab = read('../src/components/quote/FloatingActions.tsx');

const narrowPad = 'padding-bottom:calc(var(--fab-h, 0px) + var(--footer-chat-clearance, 0px) + 16px + env(safe-area-inset-bottom))';

test('footer clearance at ≤480px accounts for the measured FAB and the chat launcher', () => {
  assert.match(css, /@media \(max-width:480px\)\{\s*\.site-footer\{padding-bottom:calc\(var\(--fab-h, 0px\) \+ var\(--footer-chat-clearance, 0px\) \+ 16px \+ env\(safe-area-inset-bottom\)\)\}/);
  assert.match(css, /body:has\(#floating-human-contact\) \.site-footer\{--footer-chat-clearance:62px\}/);
  assert.match(css, /body:has\(\.fab-quote\):has\(#floating-human-contact\) \.site-footer\{--footer-chat-clearance:78px\}/);
  const wide = css.indexOf('.site-footer{margin-top:64px;padding:48px 0 24px;');
  const phone96 = css.indexOf('.site-footer{padding-bottom:96px}');
  const narrow = css.indexOf(narrowPad);
  assert.ok(wide > -1 && phone96 > wide && narrow > phone96, '窄屏底边距写在原 24px / 96px 规则之后，≤480 才能盖过 96px');
  assert.match(css, /@media \(max-width:480px\)\{[\s\S]*\.site-footer ul\.cats a\{display:block\}/);
  assert.doesNotMatch(css.slice(0, css.indexOf('@media (max-width:480px)')), /\.site-footer ul\.cats a\{display:block\}/);
});

test('collapsed FAB items keep their layout instead of display:none', () => {
  assert.match(css, /@media \(max-width:767px\)\{\.fab \.toggle\{display:flex;background:var\(--accent\);color:var\(--on-accent\)\}\.fab:not\(\.open\) \.item\{visibility:hidden;opacity:0;pointer-events:none\}/);
  assert.doesNotMatch(css, /\.fab:not\(\.open\) \.item\{[^}]*display:\s*none/);
});

test('collapsed FAB container lets clicks pass through to the page', () => {
  assert.match(css, /\.fab\{pointer-events:none\}\.fab>\*\{pointer-events:auto\}/);
  const pass = css.indexOf('.fab{pointer-events:none}.fab>*{pointer-events:auto}');
  const hidden = css.indexOf('.fab:not(.open) .item{visibility:hidden;opacity:0;pointer-events:none}');
  assert.ok(pass > -1 && hidden > pass, '隐藏项的 pointer-events:none 写在容器规则之后');
});

test('FloatingActions writes the expanded height and clears it on unmount', () => {
  assert.match(fab, /new ResizeObserver\(write\)/);
  assert.match(fab, /setProperty\('--fab-h', `\$\{h\}px`\)/);
  assert.match(fab, /if \(h > 0\)/);
  assert.match(fab, /if \(h > 0\) root\.style\.setProperty\('--fab-h', `\$\{h\}px`\);\r?\n\s*else root\.style\.removeProperty\('--fab-h'\)/);
  assert.match(fab, /ro\.disconnect\(\); root\.style\.removeProperty\('--fab-h'\)/);
  assert.match(fab, /const menuHidden = narrow && !expanded/);
  assert.match(fab, /aria-hidden=\{menuHidden \|\| undefined\}/);
  assert.match(fab, /inert=\{menuHidden \|\| undefined\}/);
  assert.doesNotMatch(fab, /\{expanded &&/);
});
