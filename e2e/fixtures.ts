import { test as base, expect, type BrowserContext, type Page, type Response } from '@playwright/test';

// 所有外部请求一律拦截（CI 无外网），Turnstile 脚本用本地桩替代。
// 桩按真实 API 行为：只有显式 render() 才会出控件（不再自动扫描 .cf-turnstile），这样 #181 这类重挂载问题能被测出来。
const TURNSTILE_STUB = `(() => { let n = 0; const w = {};
  const issue = (id) => { const x = w[id]; if (!x) return; x.input.value = 'XXXX.DUMMY.TOKEN.' + (++n); x.opts.callback && x.opts.callback(x.input.value); };
  window.turnstile = {
    render(el, opts) { const id = 'w' + (++n); const i = document.createElement('input'); i.type = 'hidden'; i.name = 'cf-turnstile-response'; el.appendChild(i); w[id] = { el, opts, input: i }; issue(id); return id; },
    reset(id) { if (id) issue(id); else Object.keys(w).forEach(issue); },
    remove(id) { const x = w[id]; if (x) { x.input.remove(); delete w[id]; } }
  }; })();`;

export type External = { urls: string[] };
export const test = base.extend<{ external: External }>({
  external: [async ({ page }, use) => {
    const ext: External = { urls: [] };
    await page.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (route) => {
      const url = route.request().url();
      ext.urls.push(url);
      if (url.startsWith('https://challenges.cloudflare.com/turnstile/v0/api.js')) return route.fulfill({ contentType: 'text/javascript', body: TURNSTILE_STUB });
      return route.abort();
    });
    await use(ext);
  }, { auto: true }]
});
export { expect };

// 测试夹具直接写 localStorage。产品里的新写入一律 chat:false；'all' 只打开分析。
export async function consent(page: Page, value: 'all' | 'none') {
  await page.evaluate((all) => {
    const value = { v: 2, analytics: all, chat: false, ts: Date.now() };
    localStorage.setItem('pj-consent', JSON.stringify(value));
    window.dispatchEvent(new CustomEvent('pj:consent', { detail: value }));
  }, value === 'all');
}

export async function closeRoutedContext(
  page: Pick<Page, 'unrouteAll'>,
  context: Pick<BrowserContext, 'close'>,
) {
  try {
    await page.unrouteAll({ behavior: 'wait' });
  } finally {
    await context.close();
  }
}

/**
 * 读取页面真实触发的接口 JSON；当页面在拿到 200 后立刻触发整页跳转（如 window.location.assign）
 * 导致 CDP 回收旧文档响应体时，使用同一已登录浏览器上下文的真实 cookie 重放同一 URL 读取。
 */
export async function readResponseJson(response: Response, context: BrowserContext): Promise<unknown> {
  try {
    return await response.json();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (response.request().method() !== 'GET' ||
        !/Network\.getResponseBody.*(?:No data found for resource with given identifier|No resource with given identifier found)|Response body is not available for a response that was navigated away from/i.test(message)) throw error;
    const replay = await context.request.get(response.url());
    expect(replay.status()).toBe(200);
    return replay.json();
  }
}
