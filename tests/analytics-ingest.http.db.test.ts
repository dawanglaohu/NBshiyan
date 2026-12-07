// POST /api/analytics/events 在隔离 schema 的真实 PostgreSQL 上验收。
// 没有 DATABASE_URL 时只跑契约形状检查，HTTP 用例跳过，避免连上别的库。
import http from 'node:http';
import { request as httpRequest } from 'node:http';
import type { AddressInfo } from 'node:net';
import { after, before, beforeEach, describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { PrismaClient } from '@prisma/client';
import * as eventsRoute from '../src/app/api/analytics/events/route';
import { createEventsPost } from '../src/app/api/analytics/events/post';
import { AnalyticsReceiptDTOSchema } from '../src/lib/contracts/analytics';
import { AppErrorDTOSchema } from '../src/lib/contracts/errors';
import { CONSENT_VERSION } from '../src/lib/consent';
import { createAnalyticsConsentService } from '../src/lib/server/analytics/consent';
import { CATALOG_CATEGORY_KEYS } from '../src/lib/catalog/catalog';
import {
  ANALYTICS_EVENTS_COOKIE_LIMIT,
  ANALYTICS_EVENTS_IP_LIMIT,
  ANALYTICS_EVENTS_MAX_BYTES,
  ANALYTICS_EVENTS_RETRY_AFTER_SECONDS,
  CATALOG_PRODUCT_SLUGS,
} from '../src/lib/server/analytics/ingest';
import { loadServerConfig } from '../src/lib/server/config';
import { MemoryStore, setRateLimitStore } from '../src/lib/server/ratelimit';

const PLANTED_EMAIL = 'planted-m5t6@example.com';
const PLANTED_IP = '203.0.113.44';
const PLANTED_BODY = 'planted chat body should never be stored';
const PLANTED_FINGERPRINT = 'cross-site-fingerprint-m5t6';
const PLANTED_TOKEN = 'sensitive-query-token-m5t6';
const SECRET = Buffer.from('b'.repeat(32));
const EDGE = 'e'.repeat(32);
const PUBLISHED = 'corrugated-boxes';
const OTHER = 'gift-boxes';
const DRAFT = 'draft-boxes';
const PROCESSING = 'processing-boxes';
const NOW = Date.parse('2026-06-15T12:00:00.000Z');
const PAST_MS = 48 * 60 * 60 * 1000;
const FUTURE_MS = 5 * 60 * 1000;
const base = process.env.DATABASE_URL;
const SCHEMA = `m5t6_${process.pid}`;
const url = base?.startsWith('postgres')
  ? `${base}${base.includes('?') ? '&' : '?'}schema=${encodeURIComponent(SCHEMA)}&connection_limit=5&pool_timeout=10`
  : null;
const db = url ? new PrismaClient({ datasources: { db: { url } } }) : null;
const skip = !db && 'no DATABASE_URL';
const config = loadServerConfig({ APP_ENV: 'test' });
const testEnv = { APP_ENV: 'test', EDGE_AUTH_SECRET: EDGE };

/**
 * 把真实块注释/行注释替换为等长空格（保留换行与偏移）；字符串里的注释符号原样保留。
 * 不做全局正则替换，避免误删字符串内容或让注释里的伪模型改变定位。
 */
function stripComments(source: string): string {
  const out = source.split('');
  let i = 0;
  while (i < source.length) {
    if (source[i] === '"') {
      i += 1;
      while (i < source.length) {
        if (source[i] === '\\') { i += 2; continue; }
        if (source[i] === '"') { i += 1; break; }
        i += 1;
      }
      continue;
    }
    if (source[i] === '/' && source[i + 1] === '/') {
      while (i < source.length && source[i] !== '\n') { out[i] = ' '; i += 1; }
      continue;
    }
    if (source[i] === '/' && source[i + 1] === '*') {
      out[i] = ' '; out[i + 1] = ' ';
      i += 2;
      while (i < source.length && !(source[i] === '*' && source[i + 1] === '/')) {
        if (source[i] !== '\n') out[i] = ' ';
        i += 1;
      }
      if (i < source.length) { out[i] = ' '; out[i + 1] = ' '; i += 2; }
      continue;
    }
    i += 1;
  }
  return out.join('');
}

/** 块内至少一行真实字段声明；忽略空白、行注释、块注释与 @@ 模型属性。 */
function hasFieldDeclaration(block: string): boolean {
  const body = block
    .slice(block.indexOf('{') + 1, block.lastIndexOf('}'))
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/\/\/.*$/gm, '');
  return body.split(/\r?\n/).some((line) => {
    const text = line.trim();
    return text.length > 0 && !text.startsWith('@@');
  });
}

/**
 * 只取目标模型块：在剥掉真实注释后的文本上按行首 `model X {` 定位，到首个行首 `}` 结束。
 * 注释里的伪模型不参与定位；目标缺失/未闭合/空块/块内混入相邻模型都直接失败。
 */
function modelBlock(schema: string, name: string): string {
  const code = stripComments(schema);
  const start = new RegExp(`^model ${name} \\{`, 'm').exec(code)?.index;
  assert.ok(start !== undefined && start >= 0, `model ${name} missing`);
  const end = code.indexOf('\n}', start);
  assert.ok(end > start, `model ${name} block not closed`);
  const block = code.slice(start, end + 2);
  assert.ok(hasFieldDeclaration(block), `model ${name} block has no field declarations`);
  assert.equal((block.match(/^model /gm) ?? []).length, 1, `model ${name} block must not include an adjacent model`);
  return block;
}

/** 隐私门禁：原必填字段与禁字段 regex 不变，作用域收窄到 AnalyticsEvent 模型块。 */
function assertAnalyticsEventPrivacy(schema: string): void {
  const block = modelBlock(schema, 'AnalyticsEvent');
  assert.match(block, /model AnalyticsEvent \{[^}]*eventId\s+String\s+@id[^}]*semanticKey\s+String\s+@unique[^}]*payloadHash[^}]*browserHash[^}]*occurredAt[^}]*receivedAt[^}]*@@index\(\[productSlug, occurredAt\]\)[^}]*@@index\(\[viewId\]\)/s);
  assert.doesNotMatch(block, /email|userAgent|fingerprint|bodyText|\bip\b/i);
}

test('AnalyticsEvent 进入 schema，并由 deploy.sh 现有 db push 消费', () => {
  const schema = readFileSync('prisma/schema.prisma', 'utf8');
  const deploy = readFileSync('deploy/deploy.sh', 'utf8');
  assert.match(schema, /enum AnalyticsEventKind \{[^}]*page_view[^}]*product_view[^}]*model_view_start[^}]*model_load_success[^}]*model_load_failure[^}]*chat_start/s);
  assertAnalyticsEventPrivacy(schema);
  const receipts = modelBlock(schema, 'AnalyticsEventReceipt');
  assert.match(receipts, /eventId\s+String\s+@id/);
  assert.match(receipts, /@relation\(fields: \[canonicalEventId\], references: \[eventId\], onDelete: Cascade\)/);
  assert.deepEqual([...receipts.matchAll(/^[ \t]+(\w+)[ \t]+\w+/gm)].map((match) => match[1]),
    ['eventId', 'canonicalEventId', 'event']);
  const push = deploy.split(/\r?\n/).find((line) => line.includes('migrate db push'));
  assert.ok(push);
  assert.match(push, /db push --skip-generate --schema prisma\/schema\.prisma/);
  assert.doesNotMatch(push, /accept-data-loss/);
  const repo = readFileSync('src/lib/server/analytics/event-repo.ts', 'utf8');
  const ingest = readFileSync('src/lib/server/analytics/ingest.ts', 'utf8');
  assert.match(repo, /ON CONFLICT DO NOTHING/);
  assert.match(repo, /::timestamptz AT TIME ZONE 'UTC'/);
  assert.doesNotMatch(repo, /queryRawUnsafe|NextResponse|process\.env|clientIp/);
  assert.doesNotMatch(ingest, /queryRawUnsafe|NextResponse|process\.env|clientIp/);
  assert.equal(ANALYTICS_EVENTS_COOKIE_LIMIT, 120);
  assert.equal(ANALYTICS_EVENTS_IP_LIMIT, 300);
  assert.equal(ANALYTICS_EVENTS_RETRY_AFTER_SECONDS, 60);
});

test('AnalyticsEvent 隐私守卫负控：目标泄漏/缺失/空块/未闭合失败，相邻模型与 CRLF 不误报', () => {
  const fixture = [
    'model AnalyticsEvent {',
    '  eventId     String   @id',
    '  semanticKey String   @unique',
    '  payloadHash String',
    '  browserHash String',
    '  occurredAt  DateTime',
    '  receivedAt  DateTime',
    '  @@index([productSlug, occurredAt])',
    '  @@index([viewId])',
    '}',
  ].join('\n');
  assertAnalyticsEventPrivacy(fixture);

  // 目标模型内加禁字段必须失败（原 doesNotMatch 未放宽）
  const leaked = fixture.replace('  payloadHash String', '  payloadHash String\n  email String?');
  assert.throws(() => assertAnalyticsEventPrivacy(leaked));

  // 目标缺失/未闭合都必须失败；空块、仅注释、仅模型属性必须由 modelBlock 自身拒绝
  assert.throws(() => modelBlock('model ChatMessage {\n  bodyText String\n}', 'AnalyticsEvent'), /missing/);
  assert.throws(() => modelBlock('model AnalyticsEvent {\n  eventId String @id\n', 'AnalyticsEvent'), /not closed/);
  assert.throws(() => modelBlock('model AnalyticsEvent {\n}\n', 'AnalyticsEvent'), /no field declarations/);
  assert.throws(
    () => modelBlock('model AnalyticsEvent {\n  // email String?\n  /// doc comment\n  /* block */\n}\n', 'AnalyticsEvent'),
    /no field declarations/,
  );
  assert.throws(
    () => modelBlock('model AnalyticsEvent {\n  @@index([viewId])\n  @@map("analytics")\n}\n', 'AnalyticsEvent'),
    /no field declarations/,
  );

  // 块注释里的干净复制品不得骗过定位：真实模型含 email 必须被抓住
  const commentedCopy = `/*\n${fixture}\n*/\n`;
  assert.throws(
    () => assertAnalyticsEventPrivacy(`${commentedCopy}${fixture.replace('  payloadHash String', '  payloadHash String\n  email String?')}`),
  );
  // 只有块注释复制品、真实目标缺失 → missing（注释不能冒充模型）
  assert.throws(() => modelBlock(commentedCopy, 'AnalyticsEvent'), /missing/);
  // 字符串里的注释符号不改变模型定位（不能被当成注释吞掉后续真实模型）
  const trickyString = `model ChatMessage {\n  note String @default("/* // decoy")\n}\n${fixture}`;
  assert.match(modelBlock(trickyString, 'AnalyticsEvent'), /eventId/);
  assertAnalyticsEventPrivacy(trickyString);

  // 相邻模型含 email/bodyText 不得误报；注释里的示例不得被当成目标模型
  assertAnalyticsEventPrivacy(`${fixture}\nmodel ChatMessage {\n  email String?\n  bodyText String\n}`);
  assertAnalyticsEventPrivacy(`// model AnalyticsEvent {\n//   email String?\n// }\n${fixture}`);

  // 模型前后顺序与 LF/CRLF 不改变结果
  assertAnalyticsEventPrivacy(fixture.replace(/\n/g, '\r\n'));
  assertAnalyticsEventPrivacy(`model ChatMessage {\r\n  bodyText String\r\n}\r\n${fixture.replace(/\n/g, '\r\n')}`);
});

type HttpResult = { status: number; text: string; body: unknown; headers: http.IncomingHttpHeaders };

let now = new Date(NOW);
let port = 0;
let server: http.Server | undefined;
let handler: (request: Request) => Promise<Response> = async () => new Response(null, { status: 500 });
let consentCookie = '';

function iso(offsetMs: number): string {
  return new Date(NOW + offsetMs).toISOString();
}

function makePost() {
  assert.ok(db);
  return createEventsPost({ db, config, clock: () => now, env: testEnv, secret: SECRET });
}

function grantCookie(): string {
  const outcome = createAnalyticsConsentService({ secret: SECRET, clock: () => now }).apply({
    analytics: true,
    consentVersion: CONSENT_VERSION,
    secure: false,
  });
  assert.equal(outcome.ok, true);
  if (!outcome.ok) throw new Error('consent');
  return outcome.setCookie.split(';', 1)[0];
}

function cookieValue(cookie: string): string {
  return cookie.slice('pj_analytics='.length);
}

function page(extra: Record<string, unknown> = {}, navigationId: string = randomUUID(), eventId: string = randomUUID()) {
  return { kind: 'page_view', eventId, navigationId, occurredAt: iso(0), locale: 'en', path: '/en', ...extra };
}

function product(extra: Record<string, unknown> = {}, navigationId: string = randomUUID(), eventId: string = randomUUID()) {
  return { kind: 'product_view', eventId, navigationId, occurredAt: iso(0), locale: 'en', productSlug: PUBLISHED, path: '/en/products', ...extra };
}

function start(extra: Record<string, unknown> = {}, viewId: string = randomUUID(), eventId: string = randomUUID()) {
  return {
    kind: 'model_view_start', eventId, navigationId: randomUUID(), viewId, occurredAt: iso(0),
    locale: 'en', productSlug: PUBLISHED, path: '/en/products', ...extra,
  };
}

function success(viewId: string, extra: Record<string, unknown> = {}, eventId: string = randomUUID()) {
  return {
    kind: 'model_load_success', eventId, navigationId: randomUUID(), viewId, occurredAt: iso(0),
    locale: 'en', productSlug: PUBLISHED, durationMs: 40, ...extra,
  };
}

function failure(viewId: string, extra: Record<string, unknown> = {}, eventId: string = randomUUID()) {
  return {
    kind: 'model_load_failure', eventId, navigationId: randomUUID(), viewId, occurredAt: iso(0),
    locale: 'en', productSlug: PUBLISHED, durationMs: 40, failureReason: 'LOAD_ERROR', ...extra,
  };
}

function chat(extra: Record<string, unknown> = {}, navigationId: string = randomUUID(), eventId: string = randomUUID()) {
  return { kind: 'chat_start', eventId, navigationId, occurredAt: iso(0), locale: 'ru', path: '/ru/contact', ...extra };
}

function httpPost(options: { json?: unknown; raw?: string | Buffer; cookie?: string | null; origin?: string | null } = {}): Promise<HttpResult> {
  const payload = options.raw !== undefined
    ? (Buffer.isBuffer(options.raw) ? options.raw : Buffer.from(options.raw))
    : Buffer.from(JSON.stringify(options.json ?? { events: [page()] }));
  const headers: Record<string, string> = {
    'content-type': 'application/json',
    'content-length': String(payload.length),
    'x-edge-auth': EDGE,
    'cf-connecting-ip': PLANTED_IP,
    'x-forwarded-for': PLANTED_IP,
    'x-planted-email': PLANTED_EMAIL,
    'x-fingerprint': PLANTED_FINGERPRINT,
  };
  if (options.origin !== null) headers.origin = options.origin ?? `http://127.0.0.1:${port}`;
  if (options.cookie) headers.cookie = options.cookie;
  return new Promise((resolve, reject) => {
    const req = httpRequest({ hostname: '127.0.0.1', port, path: '/api/analytics/events', method: 'POST', headers }, (res) => {
      const chunks: Buffer[] = [];
      res.on('data', (chunk: Buffer) => chunks.push(Buffer.from(chunk)));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let body: unknown = null;
        try { body = text ? JSON.parse(text) : null; } catch { body = text; }
        resolve({ status: res.statusCode ?? 0, text, body, headers: res.headers });
      });
    });
    req.setTimeout(15_000, () => req.destroy(new Error('events http timeout')));
    req.on('error', reject);
    req.end(payload);
  });
}

function assertNoPlanted(result: HttpResult) {
  for (const secret of [PLANTED_EMAIL, PLANTED_IP, PLANTED_BODY, PLANTED_FINGERPRINT, PLANTED_TOKEN, EDGE]) {
    assert.equal(result.text.includes(secret), false, secret);
    assert.equal(JSON.stringify(result.headers).includes(secret), false, secret);
  }
}

async function countEvents(): Promise<number> {
  assert.ok(db);
  return db.analyticsEvent.count();
}

async function expectCode(json: unknown, status: number, code: string, cookie: string | null = consentCookie) {
  const beforeCount = await countEvents();
  const result = await httpPost({ json, cookie });
  assert.equal(result.status, status, result.text);
  const body = AppErrorDTOSchema.parse(result.body);
  assert.equal(body.error, code);
  assert.equal(await countEvents(), beforeCount);
  assertNoPlanted(result);
  assert.equal(result.headers['cache-control'], 'private, no-store');
  return body;
}

async function accept(events: unknown[], cookie = consentCookie) {
  const result = await httpPost({ json: { events }, cookie });
  assert.equal(result.status, 200, result.text);
  const receipt = AnalyticsReceiptDTOSchema.parse(result.body);
  assertNoPlanted(result);
  assert.equal(result.headers['cache-control'], 'private, no-store');
  return receipt;
}

describe('POST /api/analytics/events', { concurrency: false, skip }, () => {
  before(async () => {
    assert.ok(db);
    const ddl = spawnSync(process.execPath, ['node_modules/prisma/build/index.js', 'migrate', 'diff', '--from-empty', '--to-schema-datamodel', 'prisma/schema.prisma', '--script'], {
      encoding: 'utf8',
      env: { PATH: process.env.PATH ?? '', DATABASE_URL: 'postgresql://dummy:dummy@127.0.0.1:1/dummy', PRISMA_HIDE_UPDATE_MESSAGE: '1' } as unknown as NodeJS.ProcessEnv,
      timeout: 60_000,
    });
    const detail = `${ddl.stderr ?? ''}`.replace(/postgres(?:ql)?:\/\/\S+/gi, 'postgresql://redacted');
    assert.equal(ddl.status, 0, detail.slice(0, 500));
    assert.match(SCHEMA, /^m5t6_\d+$/);
    await db.$executeRawUnsafe(`CREATE SCHEMA IF NOT EXISTS "${SCHEMA}"`);
    const statements = ddl.stdout.split(/;\s*$/m).map((statement) => statement.replace(/^\s*--.*$/gm, '').trim()).filter(Boolean);
    for (const statement of statements) await db.$executeRawUnsafe(statement);
    server = http.createServer(async (req, res) => {
      try {
        const chunks: Buffer[] = [];
        for await (const chunk of req) chunks.push(Buffer.from(chunk));
        const body = Buffer.concat(chunks);
        const headers = new Headers();
        for (const [key, value] of Object.entries(req.headers)) {
          if (value === undefined) continue;
          if (Array.isArray(value)) for (const item of value) headers.append(key, item);
          else headers.set(key, value);
        }
        const request = new Request(`http://127.0.0.1:${port}${req.url ?? '/'}`, {
          method: req.method,
          headers,
          body: body.length > 0 ? body : undefined,
        });
        const response = await handler(request);
        res.statusCode = response.status;
        response.headers.forEach((value, key) => {
          if (key !== 'set-cookie') res.setHeader(key, value);
        });
        res.end(Buffer.from(await response.arrayBuffer()));
      } catch {
        if (!res.headersSent) res.statusCode = 500;
        res.end('{}');
      }
    });
    await new Promise<void>((resolve) => {
      server?.listen(0, '127.0.0.1', () => {
        port = (server?.address() as AddressInfo | null)?.port ?? 0;
        resolve();
      });
    });
  });

  beforeEach(async () => {
    assert.ok(db);
    now = new Date(NOW);
    setRateLimitStore(new MemoryStore());
    handler = makePost();
    consentCookie = grantCookie();
    await db.analyticsEvent.deleteMany();
    await db.apiDailyCounter.deleteMany();
    await db.model3D.deleteMany();
    await db.model3D.createMany({
      data: [
        { id: 'ready-published', productSlug: PUBLISHED, category: PUBLISHED, sourceKey: 'src-a', status: 'READY', published: true },
        { id: 'ready-other', productSlug: OTHER, category: OTHER, sourceKey: 'src-b', status: 'READY', published: true },
        { id: 'ready-draft', productSlug: DRAFT, category: DRAFT, sourceKey: 'src-c', status: 'READY', published: false },
        { id: 'processing-published', productSlug: PROCESSING, category: PROCESSING, sourceKey: 'src-d', status: 'PROCESSING', published: true },
      ],
    });
  });

  after(async () => {
    setRateLimitStore(undefined);
    await new Promise<void>((resolve) => {
      if (!server) { resolve(); return; }
      server.close(() => resolve());
    });
    if (!db) return;
    assert.match(SCHEMA, /^m5t6_\d+$/);
    await db.$executeRawUnsafe(`DROP SCHEMA IF EXISTS "${SCHEMA}" CASCADE`);
    await db.$disconnect();
  });

  test('route registers only POST', () => {
    assert.equal(typeof eventsRoute.POST, 'function');
    assert.equal(eventsRoute.runtime, 'nodejs');
    assert.equal('GET' in eventsRoute, false);
    assert.equal('createEventsPost' in eventsRoute, false);
  });

  test('six kinds persist required fields and leave private fields out of the row', async () => {
    assert.ok(db);
    const viewId = randomUUID();
    const events = [page(), product(), start(), success(viewId), failure(randomUUID()), chat({ productSlug: OTHER })];
    for (const event of events) {
      const receipt = await accept([event]);
      assert.deepEqual(receipt.acceptedIds, [event.eventId]);
      assert.deepEqual(receipt.duplicateIds, []);
      now = new Date(now.getTime() + 1);
    }
    assert.equal(await countEvents(), 6);
    const rows = await db.analyticsEvent.findMany();
    const byKind = new Map(rows.map((row) => [row.kind, row]));
    assert.deepEqual([...byKind.keys()].sort(), [
      'chat_start', 'model_load_failure', 'model_load_success', 'model_view_start', 'page_view', 'product_view',
    ]);
    assert.equal(byKind.get('product_view')?.productSlug, PUBLISHED);
    assert.equal(byKind.get('model_load_success')?.viewId, viewId);
    assert.equal(byKind.get('model_load_success')?.durationMs, 40);
    assert.equal(byKind.get('model_load_success')?.failureReason, null);
    assert.equal(byKind.get('model_load_failure')?.failureReason, 'LOAD_ERROR');
    assert.equal(byKind.get('model_load_failure')?.kind, 'model_load_failure');
    assert.equal(byKind.get('chat_start')?.productSlug, OTHER);
    assert.equal(byKind.get('chat_start')?.locale, 'ru');
    const verified = createAnalyticsConsentService({ secret: SECRET, clock: () => now }).verifyValue(cookieValue(consentCookie));
    assert.ok(verified);
    for (const row of rows) {
      assert.equal(row.browserHash, verified?.browserHash);
      assert.equal(row.navigationId?.length, 36);
    }
    const columns = await db.$queryRaw<{ column_name: string }[]>`
      SELECT column_name FROM information_schema.columns
      WHERE table_schema = current_schema() AND table_name = 'AnalyticsEvent'
    `;
    const names = columns.map((column) => column.column_name).sort();
    assert.deepEqual(names, [
      'browserHash', 'durationMs', 'eventId', 'failureReason', 'kind', 'locale', 'navigationId',
      'occurredAt', 'path', 'payloadHash', 'productSlug', 'receivedAt', 'semanticKey', 'viewId',
    ]);
    const stored = JSON.stringify(rows);
    for (const secret of [PLANTED_EMAIL, PLANTED_IP, PLANTED_BODY, PLANTED_FINGERPRINT, PLANTED_TOKEN, cookieValue(consentCookie)]) {
      assert.equal(stored.includes(secret), false, secret);
    }
  });

  test('a catalog internal key is stored without a Model3D row, and en/ru paths keep that key', async () => {
    assert.ok(db);
    assert.equal(await db.model3D.count({ where: { productSlug: 'gift-cards' } }), 0);
    const en = product({ productSlug: 'gift-cards', locale: 'en', path: '/en/products/custom-greeting-cards' });
    const ru = product({ productSlug: 'gift-cards', locale: 'ru', path: '/ru/products/otkrytki-na-zakaz' });
    const receipt = await accept([en, ru]);
    assert.deepEqual([...receipt.acceptedIds].sort(), [en.eventId, ru.eventId].sort());
    const rows = await db.analyticsEvent.findMany({ where: { productSlug: 'gift-cards' } });
    assert.equal(rows.length, 2);
    assert.deepEqual(rows.map((row) => row.productSlug), ['gift-cards', 'gift-cards']);
    assert.deepEqual(new Set(rows.map((row) => row.path)), new Set(['/en/products/custom-greeting-cards', '/ru/products/otkrytki-na-zakaz']));
    assert.deepEqual(new Set(rows.map((row) => row.locale)), new Set(['en', 'ru']));
    await expectCode({ events: [page(), product({ productSlug: 'custom-greeting-cards' })] }, 400, 'invalid');
    await expectCode({ events: [page(), product({ productSlug: 'not-a-product' })] }, 400, 'invalid');
  });

  test('missing required fields, unknown kinds, overlong values, unpublished products and sensitive URLs do not insert', async () => {
    const viewId = randomUUID();
    const path200 = `/en/${'a'.repeat(196)}`;
    const offCatalog = 'orphan-sku';
    const overlongSlug = 'c'.repeat(121);
    assert.equal(path200.length, 200);
    assert.equal(overlongSlug.length, 121);
    assert.equal(CATALOG_CATEGORY_KEYS.has(offCatalog), false);
    assert.equal(CATALOG_PRODUCT_SLUGS.has(offCatalog), false);
    assert.equal(CATALOG_PRODUCT_SLUGS.has('gift-cards'), true);
    assert.ok(db);
    await db.model3D.create({
      data: { id: 'off-catalog', productSlug: offCatalog, category: offCatalog, sourceKey: 'src-off', status: 'READY', published: true },
    });
    const hidden = await expectCode({ events: [page(), product({ productSlug: offCatalog })] }, 400, 'invalid');
    assert.equal(hidden.fieldErrors?.productSlug, 'Must be a published product.');
    assert.equal(await db.model3D.count({ where: { category: offCatalog, status: 'READY', published: true } }), 1);
    const receipt = await accept([
      page({ path: path200 }),
      product({ productSlug: 'gift-cards' }),
      success(viewId, { durationMs: 0 }),
      failure(randomUUID(), { durationMs: 600_000, failureReason: 'TIMEOUT' }),
    ]);
    assert.equal(receipt.acceptedIds.length, 4);
    const cases: unknown[] = [
      { events: [page({ navigationId: undefined })] },
      { events: [page({ path: undefined })] },
      { events: [product({ navigationId: undefined })] },
      { events: [product({ productSlug: undefined })] },
      { events: [start({ viewId: undefined })] },
      { events: [start({ productSlug: undefined })] },
      { events: [start({ navigationId: undefined })] },
      { events: [success(viewId, { viewId: undefined })] },
      { events: [success(viewId, { productSlug: undefined })] },
      { events: [success(viewId, { durationMs: undefined })] },
      { events: [failure(viewId, { failureReason: undefined })] },
      { events: [failure(viewId, { durationMs: undefined })] },
      { events: [chat({ navigationId: undefined })] },
      { events: [page({ kind: 'click' })] },
      { events: [page({ path: `/en/${'a'.repeat(197)}` })] },
      { events: [product({ productSlug: overlongSlug })] },
      { events: [success(randomUUID(), { durationMs: 600_001 })] },
      { events: [success(randomUUID(), { durationMs: -1 })] },
      { events: [] },
      { events: Array.from({ length: 21 }, () => page()) },
      { events: [product({ productSlug: 'not-a-product' })] },
      { events: [product({ productSlug: DRAFT })] },
      { events: [start({ productSlug: PROCESSING })] },
      { events: [chat({ productSlug: DRAFT })] },
      { events: [page({ path: `https://example.com/en?email=${PLANTED_EMAIL}&token=${PLANTED_TOKEN}` })] },
      { events: [page({ path: `/en?email=${PLANTED_EMAIL}` })] },
      { events: [page({ email: PLANTED_EMAIL })] },
      { events: [page({ bodyText: PLANTED_BODY })] },
      { events: [page({ fingerprint: PLANTED_FINGERPRINT })] },
      { events: [page({ ip: PLANTED_IP })] },
      { events: [chat({ conversationId: randomUUID(), bodyText: PLANTED_BODY })] },
      { events: [page(), page({ kind: 'click' })] },
    ];
    for (const body of cases) await expectCode(body, 400, 'invalid');
    const overlong = await expectCode({ events: [product({ productSlug: overlongSlug })] }, 400, 'invalid');
    assert.equal(overlong.fieldErrors?.events, 'Events must match the strict whitelist.');
    assert.equal(overlong.fieldErrors?.productSlug, undefined);
    const timed = [
      page({ occurredAt: iso(-PAST_MS - 1) }),
      page({ occurredAt: iso(FUTURE_MS + 1) }),
    ];
    for (const event of timed) await expectCode({ events: [event] }, 400, 'event_time_out_of_range');
    const edges = await accept([
      page({ occurredAt: iso(-PAST_MS) }),
      page({ occurredAt: iso(FUTURE_MS) }),
    ]);
    assert.equal(edges.acceptedIds.length, 2);
    const forged = await expectCode({ events: [product({ productSlug: 'not-a-product' })] }, 400, 'invalid');
    assert.equal(forged.fieldErrors?.productSlug, 'Must be a published product.');
    assert.equal(await countEvents(), 6);
  });

  test('same payload is one row, a different payload conflicts, and terminals share one outcome', async () => {
    assert.ok(db);
    const first = page();
    const again = await accept([first]);
    const retry = await accept([first]);
    assert.deepEqual(again.acceptedIds, [first.eventId]);
    assert.deepEqual(retry.duplicateIds, [first.eventId]);
    assert.deepEqual(retry.acceptedIds, []);
    const sameSemantic = page({ path: first.path, occurredAt: first.occurredAt, locale: 'en' }, first.navigationId as string);
    const duplicateSemantic = await accept([sameSemantic]);
    assert.deepEqual(duplicateSemantic.duplicateIds, [sameSemantic.eventId]);
    assert.equal(await countEvents(), 1);
    await expectCode({ events: [page({ path: '/ru' }, first.navigationId as string)] }, 409, 'idempotency_conflict');
    await expectCode({ events: [{ ...first, path: '/ru/about' }] }, 409, 'idempotency_conflict');
    const fresh = page();
    await expectCode({ events: [fresh, page({ path: '/ru' }, first.navigationId as string)] }, 409, 'idempotency_conflict');
    assert.equal(await db.analyticsEvent.count({ where: { eventId: fresh.eventId as string } }), 0);
    const navigationId = randomUUID();
    await accept([product({}, navigationId), start({ navigationId })]);
    assert.equal(await countEvents(), 3);
    const won = randomUUID();
    await accept([success(won)]);
    await expectCode({ events: [failure(won)] }, 409, 'idempotency_conflict');
    const failed = await db.analyticsEvent.findFirst({ where: { viewId: won } });
    assert.equal(failed?.kind, 'model_load_success');
    assert.equal(failed?.failureReason, null);
    const lost = randomUUID();
    await accept([failure(lost, { failureReason: 'WEBGL_UNAVAILABLE' })]);
    await expectCode({ events: [success(lost)] }, 409, 'idempotency_conflict');
    const kept = await db.analyticsEvent.findFirst({ where: { viewId: lost } });
    assert.equal(kept?.kind, 'model_load_failure');
    assert.equal(kept?.failureReason, 'WEBGL_UNAVAILABLE');
    const chatNavigation = randomUUID();
    await accept([chat({}, chatNavigation)]);
    await expectCode({ events: [chat({ productSlug: OTHER }, chatNavigation)] }, 409, 'idempotency_conflict');
    const chatRow = await db.analyticsEvent.findFirst({ where: { navigationId: chatNavigation, kind: 'chat_start' } });
    assert.equal(chatRow?.productSlug, null);
    assert.equal(await countEvents(), 6);
  });

  test('repeated event IDs get one receipt entry on initial submission and retry', async () => {
    const first = page();
    const second = page();
    const events = [first, second, first];
    const initial = await httpPost({ json: { events }, cookie: consentCookie });
    assert.equal(await countEvents(), 2);
    assert.equal(initial.status, 200, initial.text);
    const receipt = AnalyticsReceiptDTOSchema.parse(initial.body);
    assert.deepEqual(receipt.acceptedIds, [first.eventId, second.eventId]);
    assert.deepEqual(receipt.duplicateIds, []);

    const retry = await accept(events);
    assert.deepEqual(retry.acceptedIds, []);
    assert.deepEqual(retry.duplicateIds, [first.eventId, second.eventId]);
    assert.equal(await countEvents(), 2);
  });

  test('a repeated ID with changed content rolls back even after a semantic duplicate', async () => {
    const stored = page();
    await accept([stored]);
    const alias = { ...stored, eventId: randomUUID() };
    await expectCode({ events: [page(), alias, page({}, randomUUID(), alias.eventId)] }, 409, 'idempotency_conflict');
  });

  test('a duplicate receipt binds its event ID across HTTP requests and rolls back a conflicting batch', async () => {
    assert.ok(db);
    const event = page();
    const alias = { ...event, eventId: randomUUID() };
    assert.deepEqual((await accept([event])).acceptedIds, [event.eventId]);
    assert.deepEqual((await accept([alias])).duplicateIds, [alias.eventId]);
    handler = makePost();
    assert.deepEqual((await accept([alias])).duplicateIds, [alias.eventId]);
    assert.equal(await countEvents(), 1);

    const markers = await db.analyticsDayChange.findMany({ orderBy: { utcDate: 'asc' } });
    const newEvent = page({ occurredAt: iso(-24 * 60 * 60 * 1000) });
    const anotherAlias = { ...event, eventId: randomUUID() };
    await expectCode({ events: [newEvent, anotherAlias, page({}, randomUUID(), alias.eventId)] }, 409, 'idempotency_conflict');
    assert.deepEqual(await db.analyticsDayChange.findMany({ orderBy: { utcDate: 'asc' } }), markers);
    await expectCode({ events: [alias] }, 409, 'idempotency_conflict', grantCookie());
    assert.deepEqual((await accept([page({}, randomUUID(), anotherAlias.eventId)])).acceptedIds, [anotherAlias.eventId]);
  });

  test('concurrent semantic duplicates cannot bind one event ID to two canonical events', async () => {
    const left = page();
    const right = page();
    await accept([left, right]);
    const eventId = randomUUID();
    const claims = [{ ...left, eventId }, { ...right, eventId }];
    const results = await Promise.all(claims.map((event) => httpPost({ json: { events: [event] }, cookie: consentCookie })));
    assert.deepEqual(results.map((result) => result.status).sort(), [200, 409]);
    const winningIndex = results.findIndex((result) => result.status === 200);
    assert.deepEqual(AnalyticsReceiptDTOSchema.parse(results[winningIndex].body).duplicateIds, [eventId]);
    assert.equal(AppErrorDTOSchema.parse(results[1 - winningIndex].body).error, 'idempotency_conflict');
    assert.deepEqual((await accept([claims[winningIndex]])).duplicateIds, [eventId]);
    await expectCode({ events: [claims[1 - winningIndex]] }, 409, 'idempotency_conflict');
    assert.equal(await countEvents(), 2);
  });

  test('a concurrent primary and alias claim share the same event ID', async () => {
    const canonical = page();
    await accept([canonical]);
    const fresh = page();
    const alias = { ...canonical, eventId: fresh.eventId };
    const claims = [fresh, alias];
    const results = await Promise.all(claims.map((event) => httpPost({ json: { events: [event] }, cookie: consentCookie })));
    assert.deepEqual(results.map((result) => result.status).sort(), [200, 409]);
    const winningIndex = results.findIndex((result) => result.status === 200);
    const receipt = AnalyticsReceiptDTOSchema.parse(results[winningIndex].body);
    assert.deepEqual(winningIndex === 0 ? receipt.acceptedIds : receipt.duplicateIds, [fresh.eventId]);
    assert.equal(AppErrorDTOSchema.parse(results[1 - winningIndex].body).error, 'idempotency_conflict');
    assert.deepEqual((await accept([claims[winningIndex]])).duplicateIds, [fresh.eventId]);
    await expectCode({ events: [claims[1 - winningIndex]] }, 409, 'idempotency_conflict');
    assert.equal(await countEvents(), winningIndex === 0 ? 2 : 1);
  });

  test('additive db push preserves legacy primary IDs and allows new duplicate receipts', async () => {
    assert.ok(db);
    assert.ok(url);
    const legacy = page();
    const alias = { ...legacy, eventId: randomUUID() };
    await accept([legacy]);
    const legacyRow = await db.analyticsEvent.findUniqueOrThrow({ where: { eventId: legacy.eventId as string } });

    // 模拟只持久化主事件的升级前测试库，包括已返回但未留存的别名。
    await accept([alias]);
    await db.$executeRaw`DROP TABLE "AnalyticsEventReceipt"`;
    const push = spawnSync(process.execPath, ['node_modules/prisma/build/index.js', 'db', 'push', '--skip-generate'], {
      encoding: 'utf8',
      env: { ...process.env, DATABASE_URL: url, PRISMA_HIDE_UPDATE_MESSAGE: '1' },
      timeout: 60_000,
    });
    assert.equal(push.status, 0, `${push.stderr}`.replace(/postgres(?:ql)?:\/\/\S+/gi, 'postgresql://redacted'));
    assert.deepEqual(await db.analyticsEvent.findMany(), [legacyRow]);
    assert.equal(await db.analyticsEventReceipt.count(), 0);

    assert.deepEqual((await accept([legacy])).duplicateIds, [legacy.eventId]);
    await expectCode({ events: [page({}, randomUUID(), legacyRow.eventId)] }, 409, 'idempotency_conflict');
    assert.deepEqual((await accept([alias])).duplicateIds, [alias.eventId]);
    assert.deepEqual(await db.analyticsEventReceipt.findMany(), [{ eventId: alias.eventId, canonicalEventId: legacyRow.eventId }]);
    await expectCode({ events: [page({}, randomUUID(), alias.eventId)] }, 409, 'idempotency_conflict');
    assert.deepEqual(await db.analyticsEvent.findMany(), [legacyRow]);
  });

  test('a concurrent duplicate insert is duplicate, not 500', async () => {
    const event = page();
    const [left, right] = await Promise.all([
      httpPost({ json: { events: [event] }, cookie: consentCookie }),
      httpPost({ json: { events: [event] }, cookie: consentCookie }),
    ]);
    assert.equal(left.status, 200, left.text);
    assert.equal(right.status, 200, right.text);
    assert.equal(left.headers['cache-control'], 'private, no-store');
    assert.equal(right.headers['cache-control'], 'private, no-store');
    const receipts = [AnalyticsReceiptDTOSchema.parse(left.body), AnalyticsReceiptDTOSchema.parse(right.body)];
    const accepted = receipts.reduce((count, receipt) => count + receipt.acceptedIds.length, 0);
    const duplicated = receipts.reduce((count, receipt) => count + receipt.duplicateIds.length, 0);
    assert.equal(accepted, 1);
    assert.equal(duplicated, 1);
    assert.equal(await countEvents(), 1);
    assertNoPlanted(left);
    assertNoPlanted(right);
  });

  test('cookie 121 and IP-HMAC 301 are rejected with Retry-After and are not stored', async () => {
    async function fill(cookie: string, total: number) {
      let left = total;
      while (left > 0) {
        const batch = Math.min(20, left);
        const receipt = await accept(Array.from({ length: batch }, () => page()), cookie);
        assert.equal(receipt.acceptedIds.length, batch);
        left -= batch;
      }
    }
    await fill(consentCookie, ANALYTICS_EVENTS_COOKIE_LIMIT);
    assert.equal(await countEvents(), 120);
    const limited = await httpPost({ json: { events: [page()] }, cookie: consentCookie });
    assert.equal(limited.status, 429, limited.text);
    assert.equal(limited.headers['retry-after'], String(ANALYTICS_EVENTS_RETRY_AFTER_SECONDS));
    assert.equal(AppErrorDTOSchema.parse(limited.body).error, 'rate_limited');
    assertNoPlanted(limited);
    assert.equal(await countEvents(), 120);
    setRateLimitStore(new MemoryStore());
    await db?.analyticsEvent.deleteMany();
    const cookies = [consentCookie, grantCookie(), grantCookie()];
    await fill(cookies[0], 120);
    await fill(cookies[1], 120);
    await fill(cookies[2], 60);
    assert.equal(await countEvents(), 300);
    const ipLimited = await httpPost({ json: { events: [page()] }, cookie: cookies[2] });
    assert.equal(ipLimited.status, 429, ipLimited.text);
    assert.equal(ipLimited.headers['retry-after'], '60');
    assert.equal(await countEvents(), 300);
  });

  test('a withdrawn cookie is forbidden and does not change the row count', async () => {
    await accept([page()]);
    assert.equal(await countEvents(), 1);
    await expectCode({ events: [page()] }, 403, 'analytics_consent_required', null);
    await expectCode({ events: [page()] }, 403, 'analytics_consent_required', 'pj_analytics=');
    await expectCode({ events: [page()] }, 403, 'analytics_consent_required', 'pj_analytics=not-a-signed-cookie');
    const cleared = createAnalyticsConsentService({ secret: SECRET, clock: () => now }).apply({
      analytics: false, consentVersion: CONSENT_VERSION, secure: false,
    });
    assert.equal(cleared.ok, true);
    if (!cleared.ok) return;
    await expectCode({ events: [page()] }, 403, 'analytics_consent_required', cleared.setCookie.split(';', 1)[0]);
    const missing = await httpPost({ json: { events: [page()] }, cookie: consentCookie, origin: null });
    assert.equal(missing.status, 403);
    assert.equal(AppErrorDTOSchema.parse(missing.body).error, 'forbidden_origin');
    const evil = await httpPost({ json: { events: [page()] }, cookie: consentCookie, origin: 'https://evil.example' });
    assert.equal(evil.status, 403);
    assert.equal(AppErrorDTOSchema.parse(evil.body).error, 'forbidden_origin');
    const huge = await httpPost({ raw: 'x'.repeat(ANALYTICS_EVENTS_MAX_BYTES + 1), cookie: consentCookie });
    assert.equal(huge.status, 413);
    assert.equal(AppErrorDTOSchema.parse(huge.body).error, 'too_large');
    assert.equal(await countEvents(), 1);
  });
});
