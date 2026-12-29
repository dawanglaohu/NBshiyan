import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  type SanityWebhookDoc,
  INDEXNOW_ENDPOINT,
  INDEXNOW_LIVE_TYPES,
  activeIndexNowKey,
  extractSitemapPaths,
  indexNowDedupeStore,
  pathsForModelPublish,
  pathsForSanityDoc,
  submitIndexNow,
} from '../src/lib/seo/indexnow';
import {
  INDEXNOW_ENDPOINTS,
  extractSitemapPaths as extractSitemapPathsScript,
  parseArgs,
  parseEnvContent,
  resolvePushConfig,
  runIndexNowPush,
} from '../scripts/indexnow-push.mjs';
import { MemoryStore } from '../src/lib/server/ratelimit';

const KEY = 'abcDEF12-3456';
const PROD = { APP_ENV: 'production', INDEXNOW_KEY: KEY, NEXT_PUBLIC_SITE_URL: 'https://packjoyu.example' };
const LIVE = { product: { live: true, prefix: 'products' }, article: { live: false, prefix: 'articles' } };

test('key: only in production with valid format', () => {
  assert.equal(activeIndexNowKey(PROD), KEY);
  assert.equal(activeIndexNowKey({ ...PROD, APP_ENV: 'preview' }), null);
  assert.equal(activeIndexNowKey({ ...PROD, APP_ENV: undefined, VERCEL_ENV: 'production' }), null);
  assert.equal(activeIndexNowKey({ ...PROD, INDEXNOW_KEY: undefined }), null);
  for (const bad of ['short', 'has space 12345', 'a'.repeat(129), 'bad_underscore1', '../etc/passwd'])
    assert.equal(activeIndexNowKey({ ...PROD, INDEXNOW_KEY: bad }), null, bad);
});

test('paths: only live locales for products, skips noindex / not-live / bad slug', () => {
  const doc = { _type: 'product', slug: { en: { current: 'custom-gift-boxes' }, ru: { current: 'podarochnye-korobki' } } };
  // fix1 口径：品类页只上 en，未上线的 ru 路径不推送给搜索引擎。
  assert.deepEqual(pathsForSanityDoc(doc, LIVE), ['/en/products/custom-gift-boxes']);
  assert.deepEqual(pathsForSanityDoc({ ...doc, seo: { noindex: true } }, LIVE), []);
  assert.deepEqual(pathsForSanityDoc({ ...doc, _type: 'article' }, LIVE), []);
  assert.deepEqual(pathsForSanityDoc({ ...doc, _type: 'unknown' }, LIVE), []);
  assert.deepEqual(pathsForSanityDoc({ _type: 'product', slug: { en: { current: 'Bad Slug/../x' } } }, LIVE), []);
  assert.deepEqual(pathsForSanityDoc(doc), ['/en/products/custom-gift-boxes']);
  assert.deepEqual(pathsForSanityDoc(doc, { product: { live: false, prefix: 'products' }, solution: { live: false, prefix: 'solutions' }, article: { live: false, prefix: 'articles' } }), []);
  // 3D 目录列表页两种语言都存在，仍按原样推送。
  assert.deepEqual(pathsForModelPublish(), ['/en/products', '/ru/products']);
});

type IndexNowBody = { host: string; key: string; keyLocation: string; urlList: string[] };

function fakeFetch(status = 200) {
  const calls: { url: string; body: IndexNowBody }[] = [];
  const f = (async (url: string, init: RequestInit) => { calls.push({ url, body: JSON.parse(String(init.body)) as IndexNowBody }); return new Response(null, { status }); }) as unknown as typeof fetch;
  return { f, calls };
}

test('submit: one batched POST, dedupe within window', async () => {
  const { f, calls } = fakeFetch();
  const store = new MemoryStore();
  const n = await submitIndexNow(['/en/products/a', '/ru/products/b', '/en/products/a'], { env: PROD, store, fetchImpl: f, log: () => {} });
  assert.equal(n, 2);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, INDEXNOW_ENDPOINT);
  assert.deepEqual(calls[0].body, { host: 'packjoyu.example', key: KEY, keyLocation: `https://packjoyu.example/${KEY}.txt`, urlList: ['https://packjoyu.example/en/products/a', 'https://packjoyu.example/ru/products/b'] });
  assert.equal(await submitIndexNow(['/en/products/a'], { env: PROD, store, fetchImpl: f, log: () => {} }), 0);
  assert.equal(calls.length, 1);
});

test('submit: off outside production, non-https site or junk paths', async () => {
  const { f, calls } = fakeFetch();
  const d = { store: new MemoryStore(), fetchImpl: f, log: () => {} };
  assert.equal(await submitIndexNow(['/en/x'], { ...d, env: { ...PROD, APP_ENV: 'preview' } }), 0);
  assert.equal(await submitIndexNow(['/en/x'], { ...d, env: { ...PROD, NEXT_PUBLIC_SITE_URL: 'http://a.example' } }), 0);
  assert.equal(await submitIndexNow(['https://evil.example/x', '/de/x', '/en/../admin'], { ...d, env: PROD }), 0);
  assert.equal(calls.length, 0);
});

test('submit: never throws, logs only error type without secrets', async () => {
  const logs: string[] = [];
  const boom = (async () => { throw Object.assign(new Error(`secret ${KEY}`), { name: 'TimeoutError' }); }) as unknown as typeof fetch;
  assert.equal(await submitIndexNow(['/en/a'], { env: PROD, store: new MemoryStore(), fetchImpl: boom, log: (m) => logs.push(m) }), 0);
  const { f } = fakeFetch(429);
  assert.equal(await submitIndexNow(['/en/b'], { env: PROD, store: new MemoryStore(), fetchImpl: f, log: (m) => logs.push(m) }), 0);
  assert.deepEqual(logs, ['[indexnow] errorSummary=TimeoutError', '[indexnow] errorSummary=http_429']);
  assert.ok(logs.every((l) => !l.includes(KEY)));
});

test('dedupe store: Upstash only; off without it; upstash failure = no push', async () => {
  assert.equal(indexNowDedupeStore({ RATE_LIMIT_STORE: 'memory' }), null);
  assert.equal(indexNowDedupeStore({ RATE_LIMIT_STORE: 'redis', REDIS_URL: 'redis://:<password>@127.0.0.1:1', UPSTASH_REDIS_REST_URL: 'https://127.0.0.1:1', UPSTASH_REDIS_REST_TOKEN: 't' }), null);
  assert.equal(indexNowDedupeStore({ RATE_LIMIT_STORE: 'upstash', UPSTASH_REDIS_REST_URL: 'http://x', UPSTASH_REDIS_REST_TOKEN: 't' }), null);
  const { f, calls } = fakeFetch();
  // 没有 Upstash 时整个功能关闭
  assert.equal(await submitIndexNow(['/en/a'], { env: { ...PROD, RATE_LIMIT_STORE: 'memory' }, fetchImpl: f, log: () => {} }), 0);
  assert.equal(calls.length, 0);
  const st = indexNowDedupeStore({ RATE_LIMIT_STORE: 'upstash', UPSTASH_REDIS_REST_URL: 'https://127.0.0.1:1', UPSTASH_REDIS_REST_TOKEN: 't' })!;
  const err = console.error; console.error = () => {};
  try { assert.equal(await st.hit('https://packjoyu.example/en/a', 1, 1000), false); } finally { console.error = err; }
});

test('urls only from NEXT_PUBLIC_SITE_URL, endpoint fixed', async () => {
  const { f, calls } = fakeFetch();
  const doc = { _type: 'product', slug: { en: { current: 'x-evil-example' } }, host: 'evil.example', url: 'https://evil.example/' } satisfies SanityWebhookDoc & { host: string; url: string };
  await submitIndexNow(pathsForSanityDoc(doc, LIVE), { env: PROD, store: new MemoryStore(), fetchImpl: f, log: () => {} });
  assert.equal(calls[0].url, 'https://api.indexnow.org/indexnow');
  assert.equal(calls[0].body.host, 'packjoyu.example');
  assert.ok(calls[0].body.urlList.every((u: string) => u.startsWith('https://packjoyu.example/en/')));
});

test('submit: hanging endpoint is aborted by timeout, logged without secrets, never throws', async () => {
  const logs: string[] = [];
  let sawSignal = false;
  const hang = ((_u: string, init: RequestInit) => new Promise((_res, rej) => {
    sawSignal = init.signal instanceof AbortSignal;
    // AbortSignal.timeout() 的计时器是 unref 的；模拟真实 fetch 的挂起连接保持事件循环，否则 node:test 会把本用例判为 cancelled
    const keepAlive = setInterval(() => {}, 1000);
    init.signal?.addEventListener('abort', () => { clearInterval(keepAlive); rej(init.signal?.reason); });
  })) as unknown as typeof fetch;
  const n = await submitIndexNow(['/en/a'], { env: PROD, store: new MemoryStore(), fetchImpl: hang, log: (m) => logs.push(m), timeoutMs: 50 });
  assert.equal(n, 0);
  assert.ok(sawSignal);
  assert.deepEqual(logs, ['[indexnow] errorSummary=TimeoutError']);
  assert.ok(logs.every((l) => !l.includes(KEY)));
});

test('submit: 5xx and network errors return 0; protocol-relative / backslash paths never pushed', async () => {
  const logs: string[] = [];
  const { f, calls } = fakeFetch(503);
  assert.equal(await submitIndexNow(['/en/a'], { env: PROD, store: new MemoryStore(), fetchImpl: f, log: (m) => logs.push(m) }), 0);
  const net = (async () => { throw new TypeError('fetch failed'); }) as unknown as typeof fetch;
  await assert.doesNotReject(submitIndexNow(['/en/b'], { env: PROD, store: new MemoryStore(), fetchImpl: net, log: (m) => logs.push(m) }));
  assert.deepEqual(logs, ['[indexnow] errorSummary=http_503', '[indexnow] errorSummary=TypeError']);
  const before = calls.length;
  assert.equal(await submitIndexNow(['//evil.com/x', '/\\evil.com/x', '/en//evil.com'], { env: PROD, store: new MemoryStore(), fetchImpl: f, log: () => {} }), 0);
  assert.equal(calls.length, before);
});

test('INDEXNOW_LIVE_TYPES: article is live for both en and ru while solution stays off', () => {
  assert.equal(INDEXNOW_LIVE_TYPES.product.live, true);
  assert.equal(INDEXNOW_LIVE_TYPES.article.live, true);
  assert.equal(INDEXNOW_LIVE_TYPES.solution.live, false);

  const articleDoc: SanityWebhookDoc = {
    _type: 'article',
    slug: {
      en: { current: 'cmyk-vs-pantone-packaging' },
      ru: { current: 'cmyk-ili-pantone' },
    },
  };
  assert.deepEqual(pathsForSanityDoc(articleDoc), [
    '/en/articles/cmyk-vs-pantone-packaging',
    '/ru/articles/cmyk-ili-pantone',
  ]);
  assert.deepEqual(pathsForSanityDoc({ ...articleDoc, seo: { noindex: true } }), []);
  assert.deepEqual(
    pathsForSanityDoc({ _type: 'article', slug: { en: { current: 'Bad/Slug' }, ru: { current: 'ok-slug' } } }),
    ['/ru/articles/ok-slug'],
  );
  assert.deepEqual(
    pathsForSanityDoc({ _type: 'solution', slug: { en: { current: 'retail-packaging' } } }),
    [],
  );
});

test('extractSitemapPaths: parses valid same-origin localized paths, dedupes, and blocks unsafe URLs', () => {
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
  <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">
    <!-- <url><loc>https://geiom.com/en/commented-out</loc></url> -->
    <url>
      <loc>https://geiom.com/en</loc>
      <xhtml:link rel="alternate" hreflang="ru" href="https://geiom.com/ru/not-a-loc"/>
    </url>
    <url><loc>https://geiom.com/ru/</loc></url>
    <url><loc>https://geiom.com/en/products/custom-gift-boxes</loc></url>
    <url><loc>https://geiom.com/en/articles/cmyk-vs-pantone-packaging</loc></url>
    <url><loc>https://geiom.com/ru/articles/cmyk-ili-pantone</loc></url>
    <url><loc>https://geiom.com/en/tools/box-calculator</loc></url>
    <url><loc>https://geiom.com/en/products/custom-gift-boxes</loc></url>
    <url><loc>https://evil.example/en/products/custom-gift-boxes</loc></url>
    <url><loc>http://geiom.com/en/contact</loc></url>
    <url><loc>https://geiom.com/de/products</loc></url>
    <url><loc>https://geiom.com/admin/inquiries</loc></url>
    <url><loc>https://geiom.com/api/health</loc></url>
    <url><loc>https://geiom.com/en/contact?utm=1</loc></url>
    <url><loc>https://geiom.com/en/contact#form</loc></url>
    <url><loc>https://geiom.com/en/../admin</loc></url>
    <url><loc>https://user:pass@geiom.com/en/contact</loc></url>
  </urlset>`;

  const expected = [
    '/en',
    '/ru',
    '/en/products/custom-gift-boxes',
    '/en/articles/cmyk-vs-pantone-packaging',
    '/ru/articles/cmyk-ili-pantone',
    '/en/tools/box-calculator',
  ];

  assert.deepEqual(extractSitemapPaths(xml, 'https://geiom.com'), expected);
  assert.deepEqual(extractSitemapPaths(xml, 'https://geiom.com/'), expected);
  assert.deepEqual(extractSitemapPathsScript(xml, 'https://geiom.com'), expected);
  assert.deepEqual(extractSitemapPaths(xml, 'http://geiom.com'), []);
  assert.deepEqual(extractSitemapPaths(xml, 'not-a-url'), []);
});

test('scripts/indexnow-push.mjs: arg/env parsing, dry-run, multi-endpoint push, and zero key leakage', async () => {
  // 拒绝 --key 命令行参数
  assert.throws(() => parseArgs(['--key', KEY]), /--key/);
  assert.throws(() => parseArgs([`--key=${KEY}`]), /--key/);

  // 解析 .env 文件与 --site 优先级
  const parsedEnv = parseEnvContent(`
    # comment
    export INDEXNOW_KEY="${KEY}"
    NEXT_PUBLIC_SITE_URL='https://geiom.com/'
  `);
  assert.equal(parsedEnv.INDEXNOW_KEY, KEY);
  assert.equal(parsedEnv.NEXT_PUBLIC_SITE_URL, 'https://geiom.com/');

  const cfg = resolvePushConfig({
    argv: ['--env-file', '.env.prod', '--site', 'https://override.geiom.com'],
    env: {},
    readFile: () => `INDEXNOW_KEY=${KEY}\nNEXT_PUBLIC_SITE_URL=https://geiom.com\n`,
  });
  assert.equal(cfg.help, false);
  if (cfg.help) throw new Error('expected non-help config');
  assert.equal(cfg.siteOrigin, 'https://override.geiom.com');
  assert.equal(cfg.host, 'override.geiom.com');
  assert.equal(cfg.key, KEY);

  const sampleXml = `<?xml version="1.0"?><urlset>
    <url><loc>https://geiom.com/en</loc></url>
    <url><loc>https://geiom.com/ru/articles/cmyk-ili-pantone</loc></url>
  </urlset>`;

  // 1) --dry-run 只拉取 sitemap，不发 POST，日志不含密钥
  const dryLogs: string[] = [];
  const dryCalls: Array<{ url: string; method: string }> = [];
  const dryFetch = (async (url: string, init?: RequestInit) => {
    dryCalls.push({ url, method: init?.method ?? 'GET' });
    return new Response(sampleXml, { status: 200 });
  }) as unknown as typeof fetch;

  const dryOut = await runIndexNowPush({
    siteOrigin: 'https://geiom.com',
    host: 'geiom.com',
    key: KEY,
    dryRun: true,
    fetchImpl: dryFetch,
    log: (m: string) => dryLogs.push(m),
    errorLog: (m: string) => dryLogs.push(m),
  });
  assert.equal(dryOut.ok, true);
  assert.equal(dryOut.urlCount, 2);
  assert.deepEqual(dryCalls, [{ url: 'https://geiom.com/sitemap.xml', method: 'GET' }]);
  assert.ok(dryLogs.every((l) => !l.includes(KEY)), 'dry-run logs leaked INDEXNOW_KEY');

  // 2) 正式推送：向 api.indexnow.org 与 yandex.com 两个端点批量提交，不泄露密钥
  const pushLogs: string[] = [];
  const posts: Array<{ url: string; body: IndexNowBody }> = [];
  const pushFetch = (async (url: string, init?: RequestInit) => {
    if ((init?.method ?? 'GET') === 'GET') {
      return new Response(sampleXml, { status: 200 });
    }
    posts.push({ url, body: JSON.parse(String(init?.body)) as IndexNowBody });
    return new Response(null, { status: 202 });
  }) as unknown as typeof fetch;

  const pushOut = await runIndexNowPush({
    siteOrigin: 'https://geiom.com',
    host: 'geiom.com',
    key: KEY,
    dryRun: false,
    fetchImpl: pushFetch,
    log: (m: string) => pushLogs.push(m),
    errorLog: (m: string) => pushLogs.push(m),
  });
  assert.equal(pushOut.ok, true);
  assert.equal(posts.length, 2);
  assert.deepEqual(
    posts.map((p) => p.url),
    INDEXNOW_ENDPOINTS,
  );
  for (const post of posts) {
    assert.deepEqual(post.body, {
      host: 'geiom.com',
      key: KEY,
      keyLocation: `https://geiom.com/${KEY}.txt`,
      urlList: ['https://geiom.com/en', 'https://geiom.com/ru/articles/cmyk-ili-pantone'],
    });
  }
  assert.ok(pushLogs.every((l) => !l.includes(KEY)), 'push logs leaked INDEXNOW_KEY');

  // 3) 端点抛错包含密钥时，错误日志仍不得泄露密钥
  const errLogs: string[] = [];
  const errFetch = (async (url: string, init?: RequestInit) => {
    if ((init?.method ?? 'GET') === 'GET') return new Response(sampleXml, { status: 200 });
    throw Object.assign(new Error(`failed for https://geiom.com/${KEY}.txt`), { name: 'AbortError' });
  }) as unknown as typeof fetch;

  const errOut = await runIndexNowPush({
    siteOrigin: 'https://geiom.com',
    host: 'geiom.com',
    key: KEY,
    dryRun: false,
    fetchImpl: errFetch,
    log: (m: string) => errLogs.push(m),
    errorLog: (m: string) => errLogs.push(m),
  });
  assert.equal(errOut.ok, false);
  assert.ok(errLogs.length > 0);
  assert.ok(errLogs.every((l) => !l.includes(KEY)), 'error logs leaked INDEXNOW_KEY');
});
