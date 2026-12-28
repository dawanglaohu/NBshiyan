import { IdSchema } from '@/lib/contracts/common';

export const CHAT_THREAD_STORAGE_KEY = 'pj-chat-conversation';
export const CHAT_THREAD_SYNC_EVENT = 'pj:chat-thread-sync';

export type ChatThreadSyncDetail = {
  source: 'product' | 'floating';
  conversationId: string | null;
  unread: boolean;
};

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export function readStoredConversationId(storage?: StorageLike | null): string | null {
  try {
    const store = storage === undefined ? (typeof window !== 'undefined' ? window.localStorage : null) : storage;
    if (!store) return null;
    const parsed = IdSchema.safeParse(store.getItem(CHAT_THREAD_STORAGE_KEY));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
}

export function writeStoredConversationId(
  id: string | null,
  previous: string | null = null,
  storage?: StorageLike | null,
): void {
  try {
    const store = storage === undefined ? (typeof window !== 'undefined' ? window.localStorage : null) : storage;
    if (!store) return;
    if (id) {
      const parsed = IdSchema.safeParse(id);
      if (parsed.success) store.setItem(CHAT_THREAD_STORAGE_KEY, parsed.data);
    } else if (!previous || store.getItem(CHAT_THREAD_STORAGE_KEY) === previous) {
      store.removeItem(CHAT_THREAD_STORAGE_KEY);
    }
  } catch {
    /* Reading history still requires the server-issued HttpOnly cookie. */
  }
}

export function dispatchChatThreadSync(detail: ChatThreadSyncDetail): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent<ChatThreadSyncDetail>(CHAT_THREAD_SYNC_EVENT, { detail }));
}

const DAY_INDEX: Record<string, number> = {
  sun: 0, mon: 1, tue: 2, wed: 3, thu: 4, fri: 5, sat: 6,
};

type ParsedBusinessHours = {
  offsetMinutes: number;
  startMinutes: number;
  endMinutes: number;
  days: Set<number>;
};

function parseDays(spec: string | undefined): Set<number> | null {
  if (!spec) return new Set([1, 2, 3, 4, 5]);
  const clean = spec.trim().toLowerCase();
  if (clean === 'daily' || clean === 'all') return new Set([0, 1, 2, 3, 4, 5, 6]);
  const result = new Set<number>();
  for (const part of clean.split(',').map((s) => s.trim()).filter(Boolean)) {
    const range = part.split('-').map((s) => s.trim());
    if (range.length === 1) {
      const d = DAY_INDEX[range[0]];
      if (d === undefined) return null;
      result.add(d);
    } else if (range.length === 2) {
      const a = DAY_INDEX[range[0]];
      const b = DAY_INDEX[range[1]];
      if (a === undefined || b === undefined) return null;
      let cur = a;
      for (let i = 0; i < 7; i++) {
        result.add(cur);
        if (cur === b) break;
        cur = (cur + 1) % 7;
      }
    } else {
      return null;
    }
  }
  return result.size > 0 ? result : null;
}

/**
 * 解析可选的工作时段字符串：例如 "UTC+8 09:00-18:00 Mon-Fri"、"UTC+03:00 08:30-17:30 Mon-Sat" 或 "09:00-18:00"。
 * 格式不合法时返回 null，避免因误配置错报离线。
 */
export function parseChatBusinessHours(raw: string | undefined): ParsedBusinessHours | null {
  const text = (raw ?? '').trim();
  if (!text) return null;
  const tokens = text.split(/\s+/);
  let offsetMinutes = 8 * 60;
  let timeToken: string | undefined;
  let daysToken: string | undefined;

  for (const token of tokens) {
    const tz = /^UTC([+-])(\d{1,2})(?::?(\d{2}))?$/i.exec(token);
    if (tz) {
      const sign = tz[1] === '-' ? -1 : 1;
      const h = Number(tz[2]);
      const m = Number(tz[3] ?? '0');
      if (h > 14 || m >= 60) return null;
      offsetMinutes = sign * (h * 60 + m);
      continue;
    }
    if (/^\d{2}:\d{2}-\d{2}:\d{2}$/.test(token)) {
      timeToken = token;
      continue;
    }
    if (/^(?:daily|all|(?:sun|mon|tue|wed|thu|fri|sat)(?:-(?:sun|mon|tue|wed|thu|fri|sat))?(?:,(?:sun|mon|tue|wed|thu|fri|sat)(?:-(?:sun|mon|tue|wed|thu|fri|sat))?)*)$/i.test(token)) {
      daysToken = token;
      continue;
    }
    return null;
  }

  if (!timeToken) return null;
  const [startStr, endStr] = timeToken.split('-');
  const [sh, sm] = startStr.split(':').map(Number);
  const [eh, em] = endStr.split(':').map(Number);
  if (sh > 23 || sm > 59 || eh > 24 || em > 59 || (eh === 24 && em > 0)) return null;
  const startMinutes = sh * 60 + sm;
  const endMinutes = eh * 60 + em;
  if (startMinutes === endMinutes) return null;
  const days = parseDays(daysToken);
  if (!days) return null;
  return { offsetMinutes, startMinutes, endMinutes, days };
}

export type ChatOfflineConfig = {
  forceOffline?: string;
  businessHours?: string;
  navigatorOffline?: boolean;
};

/**
 * 判断聊天是否处于离线/非工作时段提示态：
 * - 浏览器离线（navigator.onLine === false）→ 离线；
 * - NEXT_PUBLIC_CHAT_OFFLINE="1" → 离线；
 * - 配置了 NEXT_PUBLIC_CHAT_BUSINESS_HOURS 且当前不在营业时段内 → 离线；
 * - 未配置任何时段环境变量且联网 → 保持在线（绝不硬编码未确认营业时间）。
 */
export function isChatOfflineNow(now: Date = new Date(), config?: ChatOfflineConfig): boolean {
  const navOffline = config?.navigatorOffline ?? (typeof navigator !== 'undefined' && navigator.onLine === false);
  if (navOffline) return true;
  const forceOffline = config ? config.forceOffline : process.env.NEXT_PUBLIC_CHAT_OFFLINE;
  if ((forceOffline ?? '').trim() === '1') return true;
  const rawHours = config ? config.businessHours : process.env.NEXT_PUBLIC_CHAT_BUSINESS_HOURS;
  const schedule = parseChatBusinessHours(rawHours);
  if (!schedule) return false;

  const shifted = new Date(now.getTime() + schedule.offsetMinutes * 60_000);
  const day = shifted.getUTCDay();
  const minutes = shifted.getUTCHours() * 60 + shifted.getUTCMinutes();

  if (schedule.startMinutes < schedule.endMinutes) {
    return !(schedule.days.has(day) && minutes >= schedule.startMinutes && minutes < schedule.endMinutes);
  }
  // 跨午夜班次（如 20:00-04:00）
  const prevDay = (day + 6) % 7;
  const inTodayPart = schedule.days.has(day) && minutes >= schedule.startMinutes;
  const inPrevPart = schedule.days.has(prevDay) && minutes < schedule.endMinutes;
  return !(inTodayPart || inPrevPart);
}
