import { buildLlmsTxt, LLMS_TXT_CACHE_CONTROL } from '@/lib/seo/llmsTxt';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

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
