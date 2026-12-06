import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { test } from 'node:test';

test('Auth.js uses the page origin in the browser and keeps its server URL configuration', () => {
  // The public React entry computes its configuration once, during module initialization.
  const entry = `
    delete process.env.VERCEL_URL;
    delete process.env.NEXTAUTH_URL;
    delete process.env.NEXTAUTH_URL_INTERNAL;
    const [target, configured] = process.argv.slice(1);
    if (configured) process.env.NEXTAUTH_URL = configured;
    process.browser = target === 'browser';
    if (process.browser) globalThis.window = { location: new URL('https://shop.example:8443/admin-login') };
    const { __NEXTAUTH } = await import('next-auth/react');
    console.log(JSON.stringify([__NEXTAUTH.baseUrl, __NEXTAUTH.basePath]));
  `;
  function config(target: 'browser' | 'server', configured = '') {
    return JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', entry, target, configured], { encoding: 'utf8' }));
  }
  assert.deepEqual(config('browser'), ['https://shop.example:8443', '/api/auth']);
  assert.deepEqual(config('server'), ['http://localhost:3000', '/api/auth']);
  assert.deepEqual(config('server', 'https://shop.example/custom/auth/'), ['https://shop.example', '/custom/auth']);
});
