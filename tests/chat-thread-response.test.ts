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
    request: () => ({ method: () => method }),
    url: () => url,
    json: async () => { throw new Error('Network.getResponseBody: No data found for resource with given identifier'); },
  }) as unknown as Response;
  assert.deepEqual(await readResponseJson(evicted('GET'), context), dto);
  await assert.rejects(readResponseJson(evicted('POST'), context), /No data found/);
  assert.deepEqual(calls, [url]);
});
