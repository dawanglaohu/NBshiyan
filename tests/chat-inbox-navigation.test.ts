import assert from 'node:assert/strict';
import test from 'node:test';
import type { Page } from '@playwright/test';
import { openInbox } from '../e2e/operator-inbox';

test('inbox navigation reads a completed poll after the destination rendered its snapshot', async () => {
  let atDestination = false;
  let snapshotVisible = false;
  const dto = { items: [], nextCursor: null, hasMore: false, unreadTotal: 0 };
  const response = (available: boolean) => ({
    status: () => 200,
    json: async () => {
      if (!available) throw new Error('Response headers received without a retained body');
      return dto;
    },
  });
  const page = {
    getByTestId: () => ({ click: async () => { atDestination = true; } }),
    waitForURL: async () => assert.equal(atDestination, true),
    getByRole: () => ({ waitFor: async () => assert.equal(atDestination, true) }),
    getByText: () => ({}),
    locator: () => ({ or: () => ({ waitFor: async () => { snapshotVisible = atDestination; } }) }),
    waitForResponse: async () => response(false),
    waitForEvent: async (event: string) => {
      assert.equal(event, 'requestfinished');
      return { response: async () => response(snapshotVisible) };
    },
  };
  assert.deepEqual(await openInbox(page as unknown as Page), dto);
});
