// Types for scripts/indexnow-push.mjs (used by tests/indexnow.test.ts).
export const INDEXNOW_KEY_RE: RegExp;
export const INDEXNOW_ENDPOINTS: readonly string[];
export const PUBLISHED_LOCALES: readonly string[];
export const MAX_URLS_PER_BATCH: number;
export const DEFAULT_TIMEOUT_MS: number;
export const USAGE: string;

export type ParsedPushArgs = {
  site: string | null;
  envFile: string | null;
  dryRun: boolean;
  timeoutMs: number;
  help: boolean;
};

export type ResolvedPushConfig =
  | { help: true; args: ParsedPushArgs }
  | {
      help: false;
      siteOrigin: string;
      host: string;
      key: string | null;
      dryRun: boolean;
      timeoutMs: number;
    };

export type IndexNowPushEndpointResult = {
  endpoint: string;
  ok: boolean;
  status: number;
};

export type IndexNowPushOutcome = {
  ok: boolean;
  dryRun?: boolean;
  urlCount: number;
  urls?: string[];
  results: IndexNowPushEndpointResult[];
};

export function parseEnvContent(content: string): Record<string, string>;
export function parseArgs(argv: string[]): ParsedPushArgs;
export function extractSitemapPaths(xml: string, siteUrl: string): string[];
export function redactSecret(message: unknown, secret?: string | null): string;
export function resolvePushConfig(options?: {
  argv?: string[];
  env?: Record<string, string | undefined>;
  readFile?: (filePath: string) => string;
}): ResolvedPushConfig;
export function runIndexNowPush(options: {
  siteOrigin: string;
  host: string;
  key: string | null;
  dryRun?: boolean;
  timeoutMs?: number;
  endpoints?: readonly string[];
  fetchImpl?: typeof fetch;
  log?: (msg: string) => void;
  errorLog?: (msg: string) => void;
}): Promise<IndexNowPushOutcome>;
