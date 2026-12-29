import { IdSchema } from '@/lib/contracts/common';
import type { ChatRetryNoticeKind, MessageSubmission } from '@/lib/client/chat-retry';

export const CHAT_THREAD_STORAGE_KEY = 'pj-chat-conversation';
export const CHAT_THREAD_SYNC_EVENT = 'pj:chat-thread-sync';
export const NEW_CHAT_THREAD_DRAFT_KEY = '__new__';

export type RetainedChatRetry = {
  conversationId: string | null;
  email: string;
  bodyText: string;
  clientConversationId: string;
  clientMessageId: string;
  pendingRetry: MessageSubmission;
  retryNotice: ChatRetryNoticeKind;
  submitError: string;
};

export type RetainedChatDraft = {
  conversationId: string | null;
  email: string;
  bodyText: string;
  clientConversationId: string;
  clientMessageId: string;
};

export type ChatDraftSnapshot = {
  conversationId?: string | null;
  email: string;
  bodyText: string;
  clientConversationId: string;
  clientMessageId: string;
  pendingRetry: MessageSubmission | null;
  retryNotice: ChatRetryNoticeKind | null;
  submitError: string | null;
  retainedRetries?: Record<string, RetainedChatRetry>;
  retainedDrafts?: Record<string, RetainedChatDraft>;
};

export type RestoredChatDraft = {
  email: string;
  bodyText: string;
  clientConversationId: string | null;
  clientMessageId: string | null;
  pendingRetry: MessageSubmission | null;
  retryNotice: ChatRetryNoticeKind | null;
  submitError: string | null;
};

const EMPTY_RESTORED_DRAFT: RestoredChatDraft = {
  email: '',
  bodyText: '',
  clientConversationId: null,
  clientMessageId: null,
  pendingRetry: null,
  retryNotice: null,
  submitError: null,
};

export function chatThreadDraftKey(conversationId: string | null): string {
  return conversationId ?? NEW_CHAT_THREAD_DRAFT_KEY;
}

export function getRetryConversationId(submission: MessageSubmission): string | null {
  return 'conversationId' in submission ? submission.conversationId : null;
}

export function doesRetryMatchConversation(
  submission: MessageSubmission,
  conversationId: string | null,
): boolean {
  return getRetryConversationId(submission) === conversationId;
}

function hasOrdinaryDraftContent(fields: { email: string; bodyText: string }): boolean {
  return fields.bodyText.length > 0 || fields.email.length > 0;
}

/**
 * 按原会话线程键保存待确认重试载荷，避免切换到其他会话时丢失原载荷或被错误重放到新会话。
 */
export function retainChatRetryInDraft(
  previous: ChatDraftSnapshot | null | undefined,
  entry: RetainedChatRetry,
): ChatDraftSnapshot {
  const retryConversationId = getRetryConversationId(entry.pendingRetry);
  const key = chatThreadDraftKey(retryConversationId);
  const nextRetained: Record<string, RetainedChatRetry> = {
    ...(previous?.retainedRetries ?? {}),
    [key]: { ...entry, conversationId: retryConversationId },
  };
  const nextRetainedDrafts = { ...(previous?.retainedDrafts ?? {}) };
  delete nextRetainedDrafts[key];
  const retainedDrafts = Object.keys(nextRetainedDrafts).length > 0 ? nextRetainedDrafts : undefined;
  if (previous) {
    return {
      ...previous,
      retainedRetries: nextRetained,
      retainedDrafts,
    };
  }
  return {
    conversationId: retryConversationId,
    email: entry.email,
    bodyText: entry.bodyText,
    clientConversationId: entry.clientConversationId,
    clientMessageId: entry.clientMessageId,
    pendingRetry: entry.pendingRetry,
    retryNotice: entry.retryNotice,
    submitError: entry.submitError,
    retainedRetries: nextRetained,
    retainedDrafts,
  };
}

/**
 * 按原会话线程键保存或清理普通未发送输入框草稿，切换会话时既不泄漏到新会话也不丢失原会话归属。
 */
export function retainChatDraftInDraft(
  previous: ChatDraftSnapshot | null | undefined,
  entry: RetainedChatDraft,
): ChatDraftSnapshot | null {
  const key = chatThreadDraftKey(entry.conversationId);
  const nextRetainedDrafts: Record<string, RetainedChatDraft> = {
    ...(previous?.retainedDrafts ?? {}),
  };
  if (hasOrdinaryDraftContent(entry)) {
    nextRetainedDrafts[key] = { ...entry };
  } else {
    delete nextRetainedDrafts[key];
  }
  const retainedDrafts = Object.keys(nextRetainedDrafts).length > 0 ? nextRetainedDrafts : undefined;
  if (previous) {
    return {
      ...previous,
      conversationId: previous.conversationId === undefined ? entry.conversationId : previous.conversationId,
      retainedDrafts,
    };
  }
  if (!retainedDrafts) return null;
  return {
    conversationId: entry.conversationId,
    email: entry.email,
    bodyText: entry.bodyText,
    clientConversationId: entry.clientConversationId,
    clientMessageId: entry.clientMessageId,
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    retainedDrafts,
  };
}

/**
 * 清除指定会话线程的普通未发送草稿保留记录（发送成功、终态停止或开启新会话时调用）。
 */
export function clearRetainedChatDraft(
  previous: ChatDraftSnapshot | null | undefined,
  conversationId: string | null,
): ChatDraftSnapshot | null {
  if (!previous) return null;
  const key = chatThreadDraftKey(conversationId);
  const nextRetainedDrafts = { ...(previous.retainedDrafts ?? {}) };
  delete nextRetainedDrafts[key];
  const dropTopLevel = previous.pendingRetry === null && previous.conversationId === conversationId;
  return {
    ...previous,
    email: dropTopLevel ? '' : previous.email,
    bodyText: dropTopLevel ? '' : previous.bodyText,
    retainedDrafts: Object.keys(nextRetainedDrafts).length > 0 ? nextRetainedDrafts : undefined,
  };
}

/**
 * 清除指定会话线程的待确认重试保留记录（重试成功、终态停止、409 冲突或开启新会话时调用）。
 */
export function clearRetainedChatRetry(
  previous: ChatDraftSnapshot | null | undefined,
  conversationId: string | null,
): ChatDraftSnapshot | null {
  if (!previous) return null;
  const key = chatThreadDraftKey(conversationId);
  const nextRetained = { ...(previous.retainedRetries ?? {}) };
  delete nextRetained[key];
  const dropTopLevel =
    previous.pendingRetry !== null && doesRetryMatchConversation(previous.pendingRetry, conversationId);
  return {
    ...previous,
    pendingRetry: dropTopLevel ? null : previous.pendingRetry,
    retryNotice: dropTopLevel ? null : previous.retryNotice,
    submitError: dropTopLevel ? null : previous.submitError,
    retainedRetries: Object.keys(nextRetained).length > 0 ? nextRetained : undefined,
  };
}

/**
 * 按目标会话 ID 安全恢复草稿与未确认重试载荷：
 * - 优先从 retainedRetries 中按原会话精确恢复，支持切回原会话时继续安全幂等重试；
 * - 若顶层存在待确认重试，仅在其绑定会话与 targetConversationId 严格一致时允许恢复；
 * - 否则按目标会话从 retainedDrafts 恢复自身普通草稿；
 * - 若顶层普通草稿显式绑定到其他会话，同样不串台到当前目标会话。
 */
export function restoreChatDraftForConversation(
  draft: ChatDraftSnapshot | null | undefined,
  targetConversationId: string | null,
): RestoredChatDraft {
  if (!draft) return EMPTY_RESTORED_DRAFT;

  const targetKey = chatThreadDraftKey(targetConversationId);
  const retained = draft.retainedRetries?.[targetKey];
  if (retained && doesRetryMatchConversation(retained.pendingRetry, targetConversationId)) {
    return {
      email: retained.email,
      bodyText: retained.bodyText,
      clientConversationId: retained.clientConversationId,
      clientMessageId: retained.clientMessageId,
      pendingRetry: retained.pendingRetry,
      retryNotice: retained.retryNotice,
      submitError: retained.submitError,
    };
  }

  if (draft.pendingRetry !== null && doesRetryMatchConversation(draft.pendingRetry, targetConversationId)) {
    return {
      email: draft.email,
      bodyText: draft.bodyText,
      clientConversationId: draft.clientConversationId,
      clientMessageId: draft.clientMessageId,
      pendingRetry: draft.pendingRetry,
      retryNotice: draft.retryNotice,
      submitError: draft.submitError,
    };
  }

  const retainedOrdinary = draft.retainedDrafts?.[targetKey];
  if (retainedOrdinary && hasOrdinaryDraftContent(retainedOrdinary)) {
    return {
      email: retainedOrdinary.email,
      bodyText: retainedOrdinary.bodyText,
      clientConversationId: retainedOrdinary.clientConversationId,
      clientMessageId: retainedOrdinary.clientMessageId,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    };
  }

  if (draft.pendingRetry !== null) {
    return EMPTY_RESTORED_DRAFT;
  }

  if (draft.conversationId !== undefined && draft.conversationId !== targetConversationId) {
    return EMPTY_RESTORED_DRAFT;
  }

  return {
    email: draft.email,
    bodyText: draft.bodyText,
    clientConversationId: draft.clientConversationId,
    clientMessageId: draft.clientMessageId,
    pendingRetry: null,
    retryNotice: draft.retryNotice,
    submitError: draft.submitError,
  };
}

/**
 * 将当前视图草稿同步写回 draftRef，同时无损保留其他会话线程已有的待确认重试载荷与普通草稿。
 */
export function persistChatDraftForConversation(
  previous: ChatDraftSnapshot | null | undefined,
  current: {
    conversationId: string | null;
    email: string;
    bodyText: string;
    clientConversationId: string;
    clientMessageId: string;
    pendingRetry: MessageSubmission | null;
    retryNotice: ChatRetryNoticeKind | null;
    submitError: string | null;
    fallbackRetryError: string;
  },
): ChatDraftSnapshot {
  const nextRetained: Record<string, RetainedChatRetry> = {
    ...(previous?.retainedRetries ?? {}),
  };
  const nextRetainedDrafts: Record<string, RetainedChatDraft> = {
    ...(previous?.retainedDrafts ?? {}),
  };

  if (previous?.pendingRetry) {
    const prevRetryConvId = getRetryConversationId(previous.pendingRetry);
    const prevKey = chatThreadDraftKey(prevRetryConvId);
    if (!nextRetained[prevKey]) {
      nextRetained[prevKey] = {
        conversationId: prevRetryConvId,
        email: previous.email,
        bodyText: previous.bodyText,
        clientConversationId: previous.clientConversationId,
        clientMessageId: previous.clientMessageId,
        pendingRetry: previous.pendingRetry,
        retryNotice: previous.retryNotice ?? 'unconfirmed',
        submitError: previous.submitError ?? current.fallbackRetryError,
      };
    }
    delete nextRetainedDrafts[prevKey];
  } else if (
    previous &&
    previous.conversationId !== undefined &&
    previous.conversationId !== current.conversationId &&
    hasOrdinaryDraftContent(previous)
  ) {
    const prevKey = chatThreadDraftKey(previous.conversationId);
    if (!nextRetainedDrafts[prevKey]) {
      nextRetainedDrafts[prevKey] = {
        conversationId: previous.conversationId,
        email: previous.email,
        bodyText: previous.bodyText,
        clientConversationId: previous.clientConversationId,
        clientMessageId: previous.clientMessageId,
      };
    }
  }

  if (current.pendingRetry !== null) {
    const retryConvId = getRetryConversationId(current.pendingRetry);
    const retryKey = chatThreadDraftKey(retryConvId);
    nextRetained[retryKey] = {
      conversationId: retryConvId,
      email: current.email,
      bodyText: current.bodyText,
      clientConversationId: current.clientConversationId,
      clientMessageId: current.clientMessageId,
      pendingRetry: current.pendingRetry,
      retryNotice: current.retryNotice ?? 'unconfirmed',
      submitError: current.submitError ?? current.fallbackRetryError,
    };
    delete nextRetainedDrafts[retryKey];
  } else {
    const currentKey = chatThreadDraftKey(current.conversationId);
    if (hasOrdinaryDraftContent(current)) {
      nextRetainedDrafts[currentKey] = {
        conversationId: current.conversationId,
        email: current.email,
        bodyText: current.bodyText,
        clientConversationId: current.clientConversationId,
        clientMessageId: current.clientMessageId,
      };
    } else {
      delete nextRetainedDrafts[currentKey];
    }
  }

  return {
    conversationId: current.conversationId,
    email: current.email,
    bodyText: current.bodyText,
    clientConversationId: current.clientConversationId,
    clientMessageId: current.clientMessageId,
    pendingRetry: current.pendingRetry,
    retryNotice: current.retryNotice,
    submitError: current.submitError,
    retainedRetries: Object.keys(nextRetained).length > 0 ? nextRetained : undefined,
    retainedDrafts: Object.keys(nextRetainedDrafts).length > 0 ? nextRetainedDrafts : undefined,
  };
}

export type ActiveComposerFields = {
  conversationId: string | null;
  email: string;
  bodyText: string;
  clientConversationId: string;
  clientMessageId: string;
  pendingRetry: MessageSubmission | null;
  retryNotice: ChatRetryNoticeKind | null;
  submitError: string | null;
};

export type ComposerConversationSwitchResult = {
  nextDraft: ChatDraftSnapshot | null;
  abortInFlight: boolean;
  updateComposer: boolean;
  composer: {
    email: string;
    bodyText: string;
    clientConversationId: string | null;
    clientMessageId: string | null;
    pendingRetry: MessageSubmission | null;
    retryNotice: ChatRetryNoticeKind | null;
    submitError: string | null;
    resetFieldErrors: boolean;
  };
};

/**
 * 会话切换/恢复时同步普通输入框草稿与 pendingRetry 状态：
 * - 若切换到不同会话（conversationId 变化）：归档原会话的待重试载荷或未发送普通草稿，
 *   并恢复目标会话自身的待重试/草稿；若目标会话无草稿则重置输入框为空，防止原会话草稿误发到新会话。
 * - 若仍在同一会话内：保持当前输入框普通草稿不变，仅在尚未加载该会话的 pendingRetry 时补恢复。
 */
export function resolveComposerDraftOnConversationSwitch(input: {
  draft: ChatDraftSnapshot | null | undefined;
  current: ActiveComposerFields;
  inFlightSubmission: MessageSubmission | null;
  targetConversationId: string | null;
  fallbackRetryError: string;
}): ComposerConversationSwitchResult {
  const { draft, current, inFlightSubmission, targetConversationId, fallbackRetryError } = input;
  const activeRetry = inFlightSubmission ?? current.pendingRetry;
  const retryBelongsElsewhere =
    activeRetry !== null && !doesRetryMatchConversation(activeRetry, targetConversationId);
  const draftBelongsElsewhere = current.conversationId !== targetConversationId;

  let nextDraft: ChatDraftSnapshot | null = draft ?? null;

  if (retryBelongsElsewhere) {
    nextDraft = retainChatRetryInDraft(nextDraft, {
      conversationId: getRetryConversationId(activeRetry),
      email: current.email,
      bodyText: current.bodyText,
      clientConversationId: current.clientConversationId,
      clientMessageId: current.clientMessageId,
      pendingRetry: activeRetry,
      retryNotice: inFlightSubmission ? 'unconfirmed' : (current.retryNotice ?? 'unconfirmed'),
      submitError: inFlightSubmission ? fallbackRetryError : (current.submitError ?? fallbackRetryError),
    });
  } else if (draftBelongsElsewhere) {
    nextDraft = retainChatDraftInDraft(nextDraft, {
      conversationId: current.conversationId,
      email: current.email,
      bodyText: current.bodyText,
      clientConversationId: current.clientConversationId,
      clientMessageId: current.clientMessageId,
    });
  }

  const restored = restoreChatDraftForConversation(nextDraft, targetConversationId);

  if (retryBelongsElsewhere || draftBelongsElsewhere) {
    return {
      nextDraft,
      abortInFlight: retryBelongsElsewhere,
      updateComposer: true,
      composer: {
        email: restored.email,
        bodyText: restored.bodyText,
        clientConversationId: restored.clientConversationId,
        clientMessageId: restored.clientMessageId,
        pendingRetry: restored.pendingRetry,
        retryNotice: restored.retryNotice,
        submitError: restored.submitError,
        resetFieldErrors: true,
      },
    };
  }

  if (restored.pendingRetry !== null && current.pendingRetry === null) {
    return {
      nextDraft,
      abortInFlight: false,
      updateComposer: true,
      composer: {
        email: restored.email,
        bodyText: restored.bodyText,
        clientConversationId: restored.clientConversationId,
        clientMessageId: restored.clientMessageId,
        pendingRetry: restored.pendingRetry,
        retryNotice: restored.retryNotice,
        submitError: restored.submitError,
        resetFieldErrors: false,
      },
    };
  }

  return {
    nextDraft,
    abortInFlight: false,
    updateComposer: false,
    composer: {
      email: current.email,
      bodyText: current.bodyText,
      clientConversationId: current.clientConversationId,
      clientMessageId: current.clientMessageId,
      pendingRetry: current.pendingRetry,
      retryNotice: current.retryNotice,
      submitError: current.submitError,
      resetFieldErrors: false,
    },
  };
}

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

export type ChatSessionSyncPhase = 'idle' | 'checking' | 'ready' | 'unavailable';

export type ResumeSyncCheckInput = {
  resumeConversationId: string | null | undefined;
  ignoredResumeId: string | null;
  currentConversationId: string | null;
  inFlightResumeId: string | null;
  phase: ChatSessionSyncPhase;
};

/**
 * 判断已挂载的 ChatContainer 是否需要因外部同步而加载或切换到新的 resumeConversationId：
 * - 空值、已显式忽略的会话、当前已加载的同一会话以及正在飞行中的同一目标拉取均不重复触发；
 * - 当外部同步传入与当前会话不同的新会话 B（即使容器已持有旧会话 A）时返回 true。
 */
export function shouldSyncResumeConversation(input: ResumeSyncCheckInput): boolean {
  const target = input.resumeConversationId ?? null;
  if (!target) return false;
  if (target === input.ignoredResumeId) return false;
  if (target === input.currentConversationId) return false;
  if (input.phase === 'checking' && input.inFlightResumeId === target) return false;
  return input.phase !== 'idle';
}

export type PendingExternalThreadSync = {
  active: boolean;
  expectedId: string | null;
  staleId: string | null;
};

export const IDLE_EXTERNAL_THREAD_SYNC: PendingExternalThreadSync = {
  active: false,
  expectedId: null,
  staleId: null,
};

/**
 * 防止全局悬浮容器在切换到外部同步的新会话 B 完成之前，由旧会话 A 的残留轮询/已读回调
 * 把 A 反向写回共享存储并覆盖 B。
 */
export function resolveFloatingThreadChange(input: {
  incomingId: string | null;
  pendingSync: PendingExternalThreadSync;
}): { ignore: boolean; nextPendingSync: PendingExternalThreadSync } {
  const { incomingId, pendingSync } = input;
  if (!pendingSync.active) {
    return { ignore: false, nextPendingSync: IDLE_EXTERNAL_THREAD_SYNC };
  }
  if (incomingId === pendingSync.expectedId) {
    return { ignore: false, nextPendingSync: IDLE_EXTERNAL_THREAD_SYNC };
  }
  if (incomingId !== null && incomingId === pendingSync.staleId) {
    return { ignore: true, nextPendingSync: pendingSync };
  }
  return { ignore: false, nextPendingSync: IDLE_EXTERNAL_THREAD_SYNC };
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
