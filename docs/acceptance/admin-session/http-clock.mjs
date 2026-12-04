import { mock } from 'node:test';

process.on('message', ({ now }) => {
  if (!Number.isSafeInteger(now)) throw new Error('Expected an epoch in milliseconds');
  if (!process.send) throw new Error('Expected an isolated HTTP test process');
  if (!process.env.M7T2_HTTP_CLOCK) throw new Error('HTTP test clock is disabled');
  mock.timers.reset();
  mock.timers.enable({ apis: ['Date'], now });
  process.send({ now });
});
