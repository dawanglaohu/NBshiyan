import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { sectionFrom, SETTINGS_SECTIONS } from '../src/components/admin/settings/SettingsSections';

const styles = ['settings.css', 'about-images.css'].map(name =>
  readFileSync(`src/components/admin/settings/${name}`, 'utf8').replace(/\/\*[\s\S]*?\*\//g, ''),
);

test('settings and image surfaces use shared colors and square borders', () => {
  for (const css of styles) {
    assert.match(css, /var\(--pj-border-width\)/);
    assert.match(css, /var\(--pj-radius\)/);
    assert.match(css, /var\(--pj-touch-target\)/);
    assert.doesNotMatch(css, /#[a-f\d]{3,8}\b|(?:linear|radial)-gradient\(|rgba?\(|var\(--(?:surface|ink|line|accent)\b/i);
    for (const match of css.matchAll(/box-shadow:\s*([^;}]+)/g)) assert.equal(match[1].trim(), 'var(--pj-shadow)');
  }
});

test('settings text and editor links use the shared foreground and accent', () => {
  const [settings] = styles;
  assert.match(settings, /\.st-unpub[^{}]*\{[^}]*color:\s*var\(--pj-fg\)/);
  assert.match(settings, /\.st-rich a[^{}]*\{[^}]*color:\s*var\(--pj-accent\)/);
});

test('ordinary settings links round-trip the original routes, with About as the default', () => {
  assert.deepEqual(SETTINGS_SECTIONS.map(s => s.href), ['/admin/settings', '/admin/settings?section=org', '/admin/settings?section=analytics']);
  for (const s of SETTINGS_SECTIONS) {
    const section = new URL(s.href, 'http://localhost').searchParams.get('section');
    assert.equal(sectionFrom(section ?? undefined), s.id);
  }
  assert.equal(sectionFrom(['org', 'analytics']), 'about');
});
