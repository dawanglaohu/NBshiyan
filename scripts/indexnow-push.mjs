#!/usr/bin/env node
// 一键运维推送脚本：拉取站点 /sitemap.xml 并向 IndexNow 官方与 Yandex 端点批量提交站内可索引 URL。
//
// 用法：
//   INDEXNOW_KEY=<key> NEXT_PUBLIC_SITE_URL=https://geiom.com node scripts/indexnow-push.mjs
//   node scripts/indexnow-push.mjs --env-file .env.production
//   node scripts/indexnow-push.mjs --site https://geiom.com --dry-run
//
// 安全约定：
//   - 严禁通过 CLI 参数传入密钥（仅从 process.env.INDEXNOW_KEY 或 --env-file 读取）。
//   - 严禁在 stdout / stderr 输出密钥值或包含密钥的 keyLocation URL。
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const INDEXNOW_KEY_RE = /^[a-zA-Z0-9-]{8,128}$/;
export const INDEXNOW_ENDPOINTS = [
  'https://api.indexnow.org/indexnow',
  'https://yandex.com/indexnow',
];
export const PUBLISHED_LOCALES = ['en', 'ru'];
const PATH_RE = new RegExp(`^/(${PUBLISHED_LOCALES.join('|')})(/[a-z0-9-]+)*$`);
export const MAX_URLS_PER_BATCH = 10_000;
export const DEFAULT_TIMEOUT_MS = 15_000;

export const USAGE = `Usage: node scripts/indexnow-push.mjs [options]

Options:
  --site <url>         Override NEXT_PUBLIC_SITE_URL (must be https://...)
  --env-file <path>    Load INDEXNOW_KEY and NEXT_PUBLIC_SITE_URL from a .env file
  --dry-run            Fetch /sitemap.xml and print extracted URLs without submitting
  --timeout-ms <ms>    HTTP timeout per request (default: ${DEFAULT_TIMEOUT_MS})
  -h, --help           Show this help message

Environment:
  INDEXNOW_KEY             IndexNow key (8-128 chars, [a-zA-Z0-9-])
  NEXT_PUBLIC_SITE_URL     Production site origin (https://...)`;

/**
 * 解析简单 .env 文件（仅提取 KEY=VALUE 对，支持可选 export 前缀与单/双引号）。
 */
export function parseEnvContent(content) {
  const out = {};
  for (const rawLine of String(content).replace(/^\uFEFF/, '').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const stripped = line.startsWith('export ') ? line.slice(7).trim() : line;
    const eq = stripped.indexOf('=');
    if (eq <= 0) continue;
    const key = stripped.slice(0, eq).trim();
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) continue;
    let val = stripped.slice(eq + 1).trim();
    if (
      (val.startsWith('"') && val.endsWith('"') && val.length >= 2) ||
      (val.startsWith("'") && val.endsWith("'") && val.length >= 2)
    ) {
      val = val.slice(1, -1);
    } else {
      const commentIdx = val.indexOf(' #');
      if (commentIdx >= 0) val = val.slice(0, commentIdx).trim();
    }
    out[key] = val;
  }
  return out;
}

export function parseArgs(argv) {
  const opts = {
    site: null,
    envFile: null,
    dryRun: false,
    timeoutMs: DEFAULT_TIMEOUT_MS,
    help: false,
  };

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--dry-run') {
      opts.dryRun = true;
    } else if (arg === '--help' || arg === '-h') {
      opts.help = true;
    } else if (arg === '--key' || arg.startsWith('--key=')) {
      throw new Error('Refusing --key CLI flag; supply INDEXNOW_KEY via environment variable or --env-file.');
    } else if (arg === '--site') {
      const next = argv[++i];
      if (!next) throw new Error('Missing value for --site');
      opts.site = next;
    } else if (arg.startsWith('--site=')) {
      opts.site = arg.slice('--site='.length);
    } else if (arg === '--env-file') {
      const next = argv[++i];
      if (!next) throw new Error('Missing value for --env-file');
      opts.envFile = next;
    } else if (arg.startsWith('--env-file=')) {
      opts.envFile = arg.slice('--env-file='.length);
    } else if (arg === '--timeout-ms') {
      const next = argv[++i];
      if (!next) throw new Error('Missing value for --timeout-ms');
      opts.timeoutMs = Number(next);
    } else if (arg.startsWith('--timeout-ms=')) {
      opts.timeoutMs = Number(arg.slice('--timeout-ms='.length));
    } else {
      throw new Error(`Unknown option: ${arg}`);
    }
  }

  if (!Number.isFinite(opts.timeoutMs) || opts.timeoutMs < 100 || opts.timeoutMs > 120_000) {
    throw new Error('Invalid --timeout-ms (expected 100..120000).');
  }

  return opts;
}

function decodeBasicXmlEntities(input) {
  return input
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'");
}

/**
 * 与 src/lib/seo/indexnow.ts 保持一致：从 sitemap.xml 提取合法站内相对路径。
 */
export function extractSitemapPaths(xml, siteUrl) {
  if (!xml || !siteUrl) return [];
  let site;
  try {
    site = new URL(String(siteUrl).trim());
    if (site.protocol !== 'https:' || site.username || site.password) return [];
  } catch {
    return [];
  }

  const stripped = String(xml).replace(/<!--[\s\S]*?-->/g, '');
  const locRe = /<loc>\s*(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?\s*<\/loc>/gi;
  const seen = new Set();
  const paths = [];

  for (const match of stripped.matchAll(locRe)) {
    const raw = decodeBasicXmlEntities(match[1].trim());
    if (!raw || raw.includes('\\') || raw.includes('..')) continue;
    let parsed;
    try {
      parsed = new URL(raw);
    } catch {
      continue;
    }
    if (
      parsed.protocol !== 'https:' ||
      parsed.origin !== site.origin ||
      parsed.username ||
      parsed.password ||
      parsed.search ||
      parsed.hash
    ) {
      continue;
    }
    const normalizedPath = parsed.pathname.length > 1 ? parsed.pathname.replace(/\/+$/, '') : parsed.pathname;
    if (!PATH_RE.test(normalizedPath)) continue;
    if (seen.has(normalizedPath)) continue;
    seen.add(normalizedPath);
    paths.push(normalizedPath);
    if (paths.length >= MAX_URLS_PER_BATCH) break;
  }

  return paths;
}

/** 脱敏保护：防止异常消息意外带出密钥值。 */
export function redactSecret(message, secret) {
  const text = String(message ?? '');
  if (!secret) return text;
  return text.split(secret).join('[REDACTED]');
}

export function resolvePushConfig({ argv = [], env = process.env, readFile = (p) => readFileSync(p, 'utf8') } = {}) {
  const args = parseArgs(argv);
  if (args.help) return { help: true, args };

  let fileEnv = {};
  if (args.envFile) {
    fileEnv = parseEnvContent(readFile(args.envFile));
  }

  const rawSite = (args.site ?? fileEnv.NEXT_PUBLIC_SITE_URL ?? env.NEXT_PUBLIC_SITE_URL ?? '').trim();
  const key = (fileEnv.INDEXNOW_KEY ?? env.INDEXNOW_KEY ?? '').trim();

  let siteOrigin;
  let host;
  try {
    const parsed = new URL(rawSite);
    if (parsed.protocol !== 'https:' || parsed.username || parsed.password) {
      throw new Error('non-https');
    }
    siteOrigin = parsed.origin;
    host = parsed.host;
  } catch {
    throw new Error('Invalid or missing NEXT_PUBLIC_SITE_URL / --site (must be a valid https:// origin).');
  }

  if (key && !INDEXNOW_KEY_RE.test(key)) {
    throw new Error('Invalid INDEXNOW_KEY format (expected 8-128 chars matching [a-zA-Z0-9-]).');
  }
  if (!args.dryRun && !key) {
    throw new Error('Missing INDEXNOW_KEY (set process.env.INDEXNOW_KEY or pass --env-file).');
  }

  return {
    help: false,
    siteOrigin,
    host,
    key: key || null,
    dryRun: args.dryRun,
    timeoutMs: args.timeoutMs,
  };
}

export async function runIndexNowPush({
  siteOrigin,
  host,
  key,
  dryRun = false,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  endpoints = INDEXNOW_ENDPOINTS,
  fetchImpl = fetch,
  log = (msg) => console.log(msg),
  errorLog = (msg) => console.error(msg),
}) {
  const safeLog = (msg) => log(redactSecret(msg, key));
  const safeError = (msg) => errorLog(redactSecret(msg, key));

  const sitemapUrl = `${siteOrigin}/sitemap.xml`;
  let xml;
  try {
    const res = await fetchImpl(sitemapUrl, {
      method: 'GET',
      headers: { Accept: 'application/xml, text/xml;q=0.9, */*;q=0.1' },
      signal: AbortSignal.timeout(timeoutMs),
      cache: 'no-store',
    });
    if (!res.ok) {
      safeError(`[indexnow-push] Failed to fetch ${sitemapUrl}: HTTP ${res.status}`);
      return { ok: false, urlCount: 0, results: [] };
    }
    xml = await res.text();
  } catch (err) {
    const name = err instanceof Error ? err.name : 'Error';
    safeError(`[indexnow-push] Error fetching ${sitemapUrl}: ${name}`);
    return { ok: false, urlCount: 0, results: [] };
  }

  const paths = extractSitemapPaths(xml, siteOrigin);
  const urls = paths.map((p) => `${siteOrigin}${p}`);

  if (urls.length === 0) {
    safeError(`[indexnow-push] No valid site URLs extracted from ${sitemapUrl}.`);
    return { ok: false, urlCount: 0, results: [] };
  }

  safeLog(`[indexnow-push] Site: ${siteOrigin} | Extracted URLs: ${urls.length} | Key: ${key ? 'configured' : 'missing'}`);

  if (dryRun) {
    safeLog(`[indexnow-push] Dry run enabled. Target endpoints: ${endpoints.join(', ')}`);
    for (const url of urls) safeLog(`  - ${url}`);
    return { ok: true, dryRun: true, urlCount: urls.length, urls, results: [] };
  }

  if (!key || !INDEXNOW_KEY_RE.test(key)) {
    safeError('[indexnow-push] Missing or invalid INDEXNOW_KEY.');
    return { ok: false, urlCount: urls.length, results: [] };
  }

  const keyLocation = `${siteOrigin}/${key}.txt`;
  const results = [];
  let allOk = true;

  for (const endpoint of endpoints) {
    let endpointOk = true;
    let lastStatus = 0;
    for (let offset = 0; offset < urls.length; offset += MAX_URLS_PER_BATCH) {
      const chunk = urls.slice(offset, offset + MAX_URLS_PER_BATCH);
      try {
        const res = await fetchImpl(endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json; charset=utf-8' },
          body: JSON.stringify({
            host,
            key,
            keyLocation,
            urlList: chunk,
          }),
          signal: AbortSignal.timeout(timeoutMs),
          cache: 'no-store',
        });
        lastStatus = res.status;
        if (!res.ok) {
          endpointOk = false;
          allOk = false;
          safeError(`[indexnow-push] ${endpoint} rejected batch (${chunk.length} URLs): HTTP ${res.status}`);
          break;
        }
      } catch (err) {
        endpointOk = false;
        allOk = false;
        const name = err instanceof Error ? err.name : 'Error';
        safeError(`[indexnow-push] ${endpoint} request failed: ${name}`);
        break;
      }
    }
    if (endpointOk) {
      safeLog(`[indexnow-push] ${endpoint} accepted ${urls.length} URLs: HTTP ${lastStatus}`);
    }
    results.push({ endpoint, ok: endpointOk, status: lastStatus });
  }

  return { ok: allOk, dryRun: false, urlCount: urls.length, urls, results };
}

async function main() {
  let config;
  try {
    config = resolvePushConfig({ argv: process.argv.slice(2), env: process.env });
  } catch (err) {
    console.error(`[indexnow-push] ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
  if (config.help) {
    console.log(USAGE);
    process.exit(0);
  }
  const outcome = await runIndexNowPush(config);
  process.exit(outcome.ok ? 0 : 1);
}

const isMain =
  typeof process.argv[1] === 'string' &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isMain) {
  void main();
}
