import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, mkdtemp, rename, rm, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import type { APIRequestContext, Page } from '@playwright/test';
import { PrismaClient } from '@prisma/client';
import { authenticator } from 'otplib';
import { BASE } from './base-url';
import { expect, readResponseJson, test } from './fixtures';
import { loadRunAuth } from './run-auth';
import { E2E_TOTP } from './shared-admin';
import { E2E_EDGE_AUTH_SECRET } from '../scripts/e2e-edge-auth';
import { StatsDTOSchema, type StatsDTO, type StatsSource } from '../src/lib/contracts/ops';

const statsPath = '/api/admin/stats';

function source(dto: StatsDTO, name: StatsSource) {
  const found = dto.sources.find((entry) => entry.source === name);
  if (!found) throw new Error('Missing stats source ' + name);
  return found;
}

async function refresh(page: Page, action: () => Promise<void>) {
  const [response] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === 'GET' && new URL(response.url()).pathname === statsPath),
    action(),
  ]);
  expect(response.status()).toBe(200);
  return StatsDTOSchema.parse(await readResponseJson(response, page.context()));
}
async function verifyHttpCoverage(api: APIRequestContext, db: PrismaClient, cronSecret: string) {
  const countsUrl = statsPath + '?sources=api_requests,api_errors';
  const beforeResponse = await api.get(countsUrl);
  expect(beforeResponse.status()).toBe(200);
  const before = StatsDTOSchema.parse(await beforeResponse.json());
  expect((await api.get('/api/auth/csrf')).status()).toBe(200);
  expect((await api.get(statsPath + '?unsupported=1')).status()).toBe(400);
  // A database fault confined to the reporter's table drives a real instrumented 5xx.
  await db.$executeRaw`ALTER TABLE "OpsSourceSnapshot" RENAME TO "M7T7OfflineOpsSourceSnapshot"`;
  try {
    const unavailable = await api.post('/api/internal/ops-report', {
      headers: { authorization: 'Bearer ' + cronSecret },
      data: { source: 'STORAGE', status: 'FAILED', measuredAt: new Date().toISOString() },
    });
    expect(unavailable.status()).toBeGreaterThanOrEqual(500);
    expect(unavailable.status()).toBeLessThan(600);
  } finally {
    await db.$executeRaw`ALTER TABLE "M7T7OfflineOpsSourceSnapshot" RENAME TO "OpsSourceSnapshot"`;
  }
  const afterResponse = await api.get(countsUrl);
  expect(afterResponse.status()).toBe(200);
  const after = StatsDTOSchema.parse(await afterResponse.json());
  const baselineRequests = source(before, 'api_requests').value;
  const baselineErrors = source(before, 'api_errors').value;
  const requests = source(after, 'api_requests').value;
  const errors = source(after, 'api_errors').value;
  if (baselineRequests === null || baselineErrors === null || requests === null || errors === null) {
    throw new Error('The instrumented HTTP counters must be available for both snapshots');
  }
  const requestDelta = requests - baselineRequests;
  const errorDelta = errors - baselineErrors;
  expect(requestDelta).toBe(3);
  expect(errorDelta).toBe(1);
  expect(after.apiErrorRate).toEqual({
    scope: 'instrumented_routes', coverage: 'partial',
    value: errors / requests,
  });
  return { requestDelta, errorDelta, rate: after.apiErrorRate };
}

// This scenario owns its database and filesystem inputs. A3 uses its own fixed fixture matrix.
if (process.env.M7T7_OPERATIONS_ACCEPTANCE === '1') {
  test.use({ locale: 'zh-CN' });
  test('M7-T7 E-64/E-65/E-67: real ops reporter, HTTP coverage and per-source outage', async ({ page, playwright }, info) => {
    test.setTimeout(90_000);
    const dbUrl = new URL(process.env.DATABASE_URL ?? '');
    expect(['localhost', '127.0.0.1']).toContain(dbUrl.hostname);
    expect(dbUrl.pathname).toMatch(/^\/m7t7_[a-z0-9_]+$/);
    const runtime = process.env.M7T7_RUNTIME_DIR;
    if (!runtime || resolve(runtime) !== runtime) throw new Error('Set an absolute private M7T7_RUNTIME_DIR');
    const cronSecret = process.env.CRON_SECRET;
    if (!cronSecret || !/^[a-zA-Z0-9_-]{32,}$/.test(cronSecret)) throw new Error('Use an isolated CRON_SECRET');
    const dir = await mkdtemp(join(runtime, 'ops-'));
    const db = new PrismaClient();
    try {
      expect(await db.opsSourceSnapshot.count(), 'Use a fresh schema').toBe(0);
      const storageState = await loadRunAuth('shell-main', BASE, playwright.request);
      const api = await playwright.request.newContext({ baseURL: BASE, storageState });
      // The shell polls the operator inbox. Measure HTTP deltas before opening it.
      const http = await verifyHttpCoverage(api, db, cronSecret).finally(() => api.dispose());

      const email = 'e2e-m7t7-' + randomUUID() + '@example.test';
      const password = 'e2e-only-M7T7-Passw0rd!';
      execFileSync(process.execPath, ['scripts/create-admin.mjs'], {
        stdio: 'ignore',
        env: { ...process.env, ADMIN_SEED_EMAIL: email, ADMIN_SEED_PASSWORD: password,
          ADMIN_SEED_NAME: 'E2E M7-T7', ADMIN_SEED_ROLE: 'ADMIN', ADMIN_SEED_TOTP_SECRET: E2E_TOTP },
      });
      await page.goto('/admin-login?callbackUrl=%2Fadmin%2Finquiries');
      await page.getByTestId('login-mode-password').click();
      await page.getByTestId('login-email').fill(email);
      await page.getByTestId('login-password').fill(password);
      await page.getByTestId('login-totp').fill(authenticator.generate(E2E_TOTP));
      await page.getByTestId('login-submit').click();
      await expect(page).toHaveURL(/\/admin\/inquiries$/);

      const visit = await page.request.post('/api/inquiries', {
        headers: { 'x-edge-auth': E2E_EDGE_AUTH_SECRET, 'cf-connecting-ip': '198.18.10.78' },
        data: { source: 'FORM', locale: 'en', message: 'M7-T7 isolated inquiry', turnstileToken: 'XXXX.DUMMY.TOKEN.1', contact: { name: 'M7-T7 Buyer', email: 'm7t7-inquiry@example.test', region: 'DE' } },
      });
      expect(visit.status()).toBe(201);
      const uploads = join(dir, 'uploads');
      const backupDir = join(dir, 'backup');
      await mkdir(uploads);
      await writeFile(join(uploads, 'synthetic.bin'), Buffer.alloc(2048));
      await writeFile(join(dir, '.env'), 'CRON_SECRET=' + cronSecret + '\n', { mode: 0o600 });
      function report(name: 'storage' | 'backup', expected: 'OK' | 'FAILED' | 'NOT_CONNECTED') {
        const result = execFileSync('python3', ['deploy/ops-report.py', '--source', name], {
          encoding: 'utf8', timeout: 20_000, stdio: ['ignore', 'pipe', 'pipe'],
          env: { ...process.env, NBSHIYAN_DATA_DIR: dir, NBSHIYAN_APP_ENV_FILE: join(dir, '.env'),
            OPS_REPORT_URL: 'http://127.0.0.1:' + new URL(BASE).port + '/api/internal/ops-report' },
        });
        expect(result.trim()).toBe('ops-report source=' + name.toUpperCase() + ' status=' + expected + ' http=200 accepted=true');
      }

      report('storage', 'OK');
      report('backup', 'NOT_CONNECTED');
      const initial = await refresh(page, async () => { await page.getByRole('navigation', { name: '后台导航' }).getByTestId('stats-link').click(); });
      await expect(page).toHaveURL(/\/admin\/stats$/);
      const storage = source(initial, 'storage');
      expect(storage).toMatchObject({ state: 'ok', value: 2048, coverage: 'full' });
      expect(storage.lastSucceededAt).toBeTruthy();
      expect(source(initial, 'backup')).toMatchObject({ state: 'not_connected', value: null, lastSucceededAt: null });
      await expect(page.getByTestId('stats-value-backup')).toContainText('Not connected');
      expect(source(initial, 'inquiries')).toMatchObject({ state: 'ok', value: 1 });
      const visitors = source(initial, 'visitors');
      expect(['ok', 'zero', 'no_data']).toContain(visitors.state);

      const archive = 'nbshiyan-daily-20000101-0000.dump';
      const completionTime = new Date(Date.now() - 120_000).toISOString();
      await mkdir(backupDir);
      await writeFile(join(backupDir, archive), 'Synthetic metadata fixture for an unverified archive');
      await writeFile(join(backupDir, 'backup-meta.json'), JSON.stringify({
        archiveName: archive, backupCompletedAt: completionTime, restoreVerified: false,
      }));
      report('backup', 'OK');

      // The reporter rejects a non-directory at the same configured source path.
      await rename(uploads, join(dir, 'offline-uploads'));
      await writeFile(uploads, 'blocked source');
      report('storage', 'FAILED');
      const current = await refresh(page, async () => { await page.getByTestId('stats-refresh').click(); });
      expect(source(current, 'storage')).toMatchObject({
        state: 'stale', value: 2048, dataThrough: storage.dataThrough, lastSucceededAt: storage.lastSucceededAt,
      });
      expect(source(current, 'backup')).toMatchObject({
        state: 'ok', dataThrough: completionTime, coverage: 'partial',
      });
      expect(source(current, 'inquiries')).toMatchObject({ state: 'ok', value: 1 });
      expect(source(current, 'visitors')).toMatchObject({ state: visitors.state, value: visitors.value });
      const storageCard = page.getByTestId('stats-source-storage');
      await expect(storageCard).toHaveAttribute('data-source-state', 'stale');
      await expect(storageCard.getByText('最近成功：', { exact: true }).locator('..').locator('time')).toHaveAttribute('datetime', storage.lastSucceededAt!);
      await expect(page.getByTestId('stats-value-storage')).toContainText('2.0 KiB');
      const backupCard = page.getByTestId('stats-source-backup');
      await expect(backupCard).toContainText('部分覆盖（partial）');
      await expect(backupCard).not.toContainText(/可恢复|完整覆盖|recoverable|restore verified/i);

      await info.attach('operations-source-evidence', { contentType: 'application/json', body: JSON.stringify({
        before: storage, after: source(current, 'storage'), backup: source(current, 'backup'),
        inquiries: source(current, 'inquiries'), visitors: source(current, 'visitors'),
        http,
      }, null, 2) });
    } finally {
      await db.$disconnect();
      await rm(dir, { recursive: true, force: true });
    }
  });
}
