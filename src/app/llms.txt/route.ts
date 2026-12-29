import { buildLlmsTxt } from '@/lib/seo/llmsTxt';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export const LLMS_TXT_CACHE_CONTROL = 'public, s-maxage=3600, stale-while-revalidate=86400';

export function GET() {
  const body = buildLlmsTxt();
  return new Response(body, {
    status: 200,
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': LLMS_TXT_CACHE_CONTROL,
    },
  });
}
