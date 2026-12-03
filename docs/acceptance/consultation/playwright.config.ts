import path from 'node:path';
import { defineConfig } from '@playwright/test';
import standalone from '../../../playwright.config';

process.env.M7T4_ACCEPTANCE = '1';
const root = path.resolve(__dirname, '../../..');
const turnstilePort = process.env.M7T4_TURNSTILE_PORT ?? '3984';
const turnstile = 'http://127.0.0.1:' + turnstilePort;
const webServer = [standalone.webServer!].flat().map((server) => {
  const env: Record<string, string> = { ...server.env };
  const isChallenge = server.command === 'node e2e/turnstile-mock.mjs';
  if (isChallenge) env.TURNSTILE_MOCK_PORT = turnstilePort;
  else env.TURNSTILE_VERIFY_URL = turnstile + '/siteverify';
  return { ...server, cwd: root, url: isChallenge ? turnstile + '/health' : server.url, env };
});

export default defineConfig({
  ...standalone,
  testDir: path.join(root, 'e2e'),
  testMatch: 'visitor-consultation-integration.spec.ts',
  globalSetup: process.env.M7T4_DEPLOY_MODE === 'disabled' ? undefined : path.join(root, 'e2e/global-setup.ts'),
  outputDir: path.join(process.env.M7T4_EVIDENCE_DIR ?? path.join(root, 'test-results'), 'consultation'),
  webServer,
  workers: 1,
  retries: 0,
});