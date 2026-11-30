import assert from 'node:assert/strict';
import test from 'node:test';
import type { Page } from '@playwright/test';
import { openInbox } from '../e2e/operator-inbox';

test('inbox navigation reads a poll from the visible destination document', async () => {
  let atDestination = false;
  let headingVisible = false;
  const dto = { items: [], nextCursor: null, hasMore: false, unreadTotal: 0 };
  const page = {
    getByTestId: () => ({ click: async () => { atDestination = true; } }),
    waitForURL: async () => assert.equal(atDestination, true),
    getByRole: () => ({ waitFor: async () => { headingVisible = atDestination; } }),
    waitForResponse: async () => {
      const fromInbox = headingVisible;
      return {
        status: () => 200,
        json: async () => {
          if (!fromInbox) throw new Error('Previous document response body was released by navigation');
          return dto;
        },
      };
    },
  };
  assert.deepEqual(await openInbox(page as unknown as Page), dto);
});
