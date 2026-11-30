import assert from 'node:assert/strict';
import test from 'node:test';
import type { BrowserContext, Response } from '@playwright/test';
import { readResponseJson } from '../e2e/fixtures';

test('an evicted thread GET re-reads the original cursor URL in the same context, without replaying writes', async () => {
  const url = 'http://localhost/api/admin/chat/conversations/thread?afterSeq=0&limit=50';
  const dto = { messages: [{ seq: 1, bodyText: 'Sample carton' }] };
  const calls: string[] = [];
  const context = { request: { get: async (target: string) => {
    calls.push(target);
    return { status: () => 200, json: async () => dto };
  } } } as unknown as BrowserContext;
  const evicted = (method: string) => ({
    status: () => 200,
    request: () => ({ method: () => method }),
    url: () => url,
    json: async () => { throw new Error('Network.getResponseBody: No data found for resource with given identifier'); },
  }) as unknown as Response;
  assert.deepEqual(await readResponseJson(evicted('GET'), context), dto);
  await assert.rejects(readResponseJson(evicted('POST'), context), /No data found/);
  assert.deepEqual(calls, [url]);
});

test('a discarded denial must be confirmed with the same HTTP status', async () => {
  const url = 'http://localhost/api/admin/chat/conversations';
  const response = {
    url: () => url, status: () => 403, request: () => ({ method: () => 'GET' }),
    json: async () => { throw new Error('Response body is not available for a response that was navigated away from'); },
  } as unknown as Response;
  const context = (status: number) => ({ request: { get: async (target: string) => {
    assert.equal(target, url);
    return { status: () => status, json: async () => ({ error: 'forbidden' }) };
  } } }) as unknown as BrowserContext;
  assert.deepEqual(await readResponseJson(response, context(403)), { error: 'forbidden' });
  await assert.rejects(readResponseJson(response, context(200)));
});
