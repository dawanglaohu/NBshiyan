'use client';

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type RefObject,
} from 'react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/Button';
import { Status } from '@/components/ui/Status';
import type { ClientLocale } from '@/lib/client/api-errors';
import {
  appendChatMessage,
  chatStartTracker,
  classifyChatFailureTerminal,
  contiguousMessageSeq,
  createChatConversation,
  fetchChatConversationUpdates,
  isConversationTerminalStatus,
  markChatRead,
  mergeChatAuthors,
  mergeChatMessages,
  mergeConversationSnapshot,
  openChatSession,
  randomChatUuid,
  resolveReadAckTargetSeq,
  selectMaxVisibleContiguousSeq,
  validateVisitorComposer,
  type ChatFieldErrorCode,
  type ChatTerminalReason,
  type ChatUpdatesSnapshot,
} from '@/lib/client/chat';
import { createChatPoller, type ChatPoller } from '@/lib/client/chat-poller';
import {
  isNavigatorOffline,
  resolveChatSendFailure,
  selectChatSubmissionPayload,
  type ChatRetryNoticeKind,
  type MessageSubmission,
} from '@/lib/client/chat-retry';
import type {
  ChatAuthorReferenceDTO,
  ChatConversationDTO,
  ChatMessageDTO,
} from '@/lib/contracts/chat';
import { INQUIRY_EMAIL_EVENT } from '@/lib/inquiry/events';
import { readPublicContactChannels } from '@/components/inquiry/contact-channels';
import Composer from './Composer';
import MessageList, { type ChatReceiptBanner } from './MessageList';
import {
  clearRetainedChatDraft,
  clearRetainedChatRetry,
  doesRetryMatchConversation,
  getRetryConversationId,
  isChatOfflineNow,
  persistChatDraftForConversation,
  resolveComposerDraftOnConversationSwitch,
  restoreChatDraftForConversation,
  retainChatRetryInDraft,
  shouldSyncResumeConversation,
  type ChatDraftSnapshot,
} from './chat-storage';

export type PersistedChatThreadState = {
  conversation: ChatConversationDTO;
  messages: ChatMessageDTO[];
  authors: ChatAuthorReferenceDTO[];
  lastSeq: number;
  lastReadSeq?: number;
  receipt: ChatReceiptBanner | null;
  receivedAtEntries: Array<[string, string]>;
  terminalReason: ChatTerminalReason | null;
};

export type ChatDraft = ChatDraftSnapshot;

type ThreadSnapshot = {
  conversation: ChatConversationDTO | null;
  messages: ChatMessageDTO[];
  authors: ChatAuthorReferenceDTO[];
  lastSeq: number;
  lastReadSeq: number;
  receipt: ChatReceiptBanner | null;
  receivedAtByMessageId: Map<string, string>;
  terminalReason: ChatTerminalReason | null;
};

type ChatContainerProps = {
  panelId: string;
  locale: ClientLocale;
  productSlug?: string;
  sourcePath?: string;
  persistedThread: PersistedChatThreadState | null;
  onThreadChange: (next: PersistedChatThreadState | null) => void;
  onClose: () => void;
  entryButtonRef: RefObject<HTMLButtonElement | null>;
  draftRef?: RefObject<ChatDraft | null>;
  productName?: string;
  quoteProducts?: string;
  onInquiryFallback?: () => void;
  visible?: boolean;
  deferSession?: boolean;
  focusRequest?: number;
  resumeConversationId?: string | null;
};

type SessionPhase = 'idle' | 'checking' | 'ready' | 'unavailable';

function createInitialThread(persisted: PersistedChatThreadState | null): ThreadSnapshot {
  if (!persisted) {
    return {
      conversation: null,
      messages: [],
      authors: [],
      lastSeq: 0,
      lastReadSeq: 0,
      receipt: null,
      receivedAtByMessageId: new Map(),
      terminalReason: null,
    };
  }
  return {
    conversation: persisted.conversation,
    messages: persisted.messages,
    authors: persisted.authors,
    lastSeq: contiguousMessageSeq(persisted.messages),
    lastReadSeq: persisted.lastReadSeq ?? 0,
    receipt: persisted.receipt,
    receivedAtByMessageId: new Map(persisted.receivedAtEntries),
    terminalReason: persisted.terminalReason,
  };
}

function pickLatestReceipt(
  current: ChatReceiptBanner | null,
  incoming: ChatReceiptBanner,
): ChatReceiptBanner {
  if (!current) return incoming;
  if (current.conversationId !== incoming.conversationId) return incoming;
  return incoming.seq >= current.seq ? incoming : current;
}

function toPersistedState(snapshot: ThreadSnapshot): PersistedChatThreadState | null {
  if (!snapshot.conversation) return null;
  return {
    conversation: snapshot.conversation,
    messages: snapshot.messages,
    authors: snapshot.authors,
    lastSeq: snapshot.lastSeq,
    lastReadSeq: snapshot.lastReadSeq,
    receipt: snapshot.receipt,
    receivedAtEntries: Array.from(snapshot.receivedAtByMessageId.entries()),
    terminalReason: snapshot.terminalReason,
  };
}

function isContainerNearBottom(container: HTMLElement): boolean {
  if (container.scrollHeight <= container.clientHeight + 8) return true;
  return container.scrollHeight - container.scrollTop - container.clientHeight <= 32;
}

export default function ChatContainer({
  panelId,
  locale,
  productSlug,
  sourcePath,
  persistedThread,
  onThreadChange,
  onClose,
  entryButtonRef,
  draftRef,
  productName,
  quoteProducts,
  onInquiryFallback,
  visible = true,
  deferSession = false,
  focusRequest = 0,
  resumeConversationId = null,
}: ChatContainerProps) {
  const t = useTranslations('Chat');
  const titleId = useId();
  const panelRef = useRef<HTMLElement | null>(null);
  const bodyScrollRef = useRef<HTMLDivElement | null>(null);
  const emailInputRef = useRef<HTMLInputElement | null>(null);
  const bodyInputRef = useRef<HTMLTextAreaElement | null>(null);
  const mountedRef = useRef(true);
  const epochRef = useRef(0);
  const sessionAbortRef = useRef<AbortController | null>(null);
  const sendAbortRef = useRef<AbortController | null>(null);
  const inFlightSubmissionRef = useRef<MessageSubmission | null>(null);
  const readSyncAbortRef = useRef<AbortController | null>(null);
  const readSyncRafRef = useRef<number | null>(null);
  const pollerRef = useRef<ChatPoller | null>(null);
  const submittingRef = useRef(false);
  const refreshingRef = useRef(false);
  const startingNewRef = useRef(false);
  const confirmedReadSeqRef = useRef(persistedThread?.lastReadSeq ?? 0);
  const pendingReadTargetRef = useRef<{ conversationId: string; seq: number } | null>(null);
  const readSyncInFlightRef = useRef(0);
  const scrolledUpRef = useRef(false);
  const scrollToBottomPendingRef = useRef(false);

  const [thread, setThread] = useState<ThreadSnapshot>(() => createInitialThread(persistedThread));
  const threadRef = useRef<ThreadSnapshot>(thread);
  threadRef.current = thread;

  const [sessionPhase, setSessionPhase] = useState<SessionPhase>(deferSession ? 'idle' : 'checking');
  const sessionPhaseRef = useRef<SessionPhase>(sessionPhase);
  sessionPhaseRef.current = sessionPhase;
  const visibleRef = useRef(visible);
  visibleRef.current = visible;
  const ignoredResumeId = useRef<string | null>(null);
  const inFlightResumeIdRef = useRef<string | null>(null);
  const resumeIdRef = useRef(resumeConversationId);
  resumeIdRef.current = resumeConversationId;
  const localeRef = useRef<ClientLocale>(locale);
  localeRef.current = locale;

  const [sessionError, setSessionError] = useState<string | null>(null);
  const [vvVars, setVvVars] = useState<{ height?: string; offsetBottom?: string }>({});
  // 客户端计算非工作时段或离线状态（SSR 固定为 false，避免水合不一致）
  const [offlineHours, setOfflineHours] = useState(false);
  const directChannels = readPublicContactChannels();

  useEffect(() => {
    const syncOffline = () => setOfflineHours(isChatOfflineNow());
    syncOffline();
    const interval = window.setInterval(syncOffline, 60_000);
    window.addEventListener('online', syncOffline);
    window.addEventListener('offline', syncOffline);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener('online', syncOffline);
      window.removeEventListener('offline', syncOffline);
    };
  }, []);

  const initialDraftTargetId = persistedThread?.conversation.id ?? resumeConversationId ?? null;
  const draftConversationIdRef = useRef<string | null>(initialDraftTargetId);
  const initialDraftRef = useRef<ReturnType<typeof restoreChatDraftForConversation> | null>(null);
  if (initialDraftRef.current === null) {
    initialDraftRef.current = restoreChatDraftForConversation(draftRef?.current, initialDraftTargetId);
  }
  const initialDraft = initialDraftRef.current;

  const [email, setEmail] = useState(() => initialDraft.email);
  const [bodyText, setBodyText] = useState(() => initialDraft.bodyText);
  const [fieldErrors, setFieldErrors] = useState<{ bodyText?: string; email?: string }>({});
  const [submitError, setSubmitError] = useState(() => initialDraft.submitError);
  const [pendingRetry, setPendingRetry] = useState(() => initialDraft.pendingRetry);
  const [retryNotice, setRetryNotice] = useState(() => initialDraft.retryNotice);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const [syncFailures, setSyncFailures] = useState(0);
  const [hasNewMessages, setHasNewMessages] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [startingNew, setStartingNew] = useState(false);

  const [clientConversationId, setClientConversationId] = useState(
    () => initialDraft.clientConversationId ?? randomChatUuid(),
  );
  const [clientMessageId, setClientMessageId] = useState(
    () => initialDraft.clientMessageId ?? randomChatUuid(),
  );

  const draftFieldsRef = useRef({
    email,
    bodyText,
    clientConversationId,
    clientMessageId,
    pendingRetry,
    retryNotice,
    submitError,
  });
  draftFieldsRef.current = {
    email,
    bodyText,
    clientConversationId,
    clientMessageId,
    pendingRetry,
    retryNotice,
    submitError,
  };

  useLayoutEffect(() => {
    if (!draftRef) return;
    const inFlight = inFlightSubmissionRef.current;
    const activeRetry = inFlight ?? pendingRetry;
    const activeConversationId =
      activeRetry !== null ? getRetryConversationId(activeRetry) : draftConversationIdRef.current;
    // Closing the panel aborts the transport, so a write in flight still needs its original payload,
    // bound to its original conversation while preserving retained retries and ordinary drafts for other conversations.
    draftRef.current = persistChatDraftForConversation(draftRef.current, {
      conversationId: activeConversationId,
      email,
      bodyText,
      clientConversationId,
      clientMessageId,
      pendingRetry: activeRetry,
      retryNotice: inFlight ? 'unconfirmed' : retryNotice,
      submitError: inFlight ? t('sendUnconfirmed') : submitError,
      fallbackRetryError: t('sendUnconfirmed'),
    });
  }, [
    draftRef,
    email,
    bodyText,
    clientConversationId,
    clientMessageId,
    pendingRetry,
    retryNotice,
    submitError,
    submitting,
    thread.conversation?.id,
    t,
  ]);

  const commitThread = useCallback(
    (updater: (prev: ThreadSnapshot) => ThreadSnapshot): ThreadSnapshot => {
      const next = updater(threadRef.current);
      threadRef.current = next;
      setThread(next);
      onThreadChange(toPersistedState(next));
      return next;
    },
    [onThreadChange],
  );

  const translateFieldCode = useCallback(
    (code: ChatFieldErrorCode): string => {
      switch (code) {
        case 'body_required':
          return t('errorBodyRequired');
        case 'body_too_long':
          return t('errorBodyTooLong');
        case 'body_html_disallowed':
          return t('errorBodyHtml');
        case 'body_invalid':
          return t('errorBodyInvalid');
        case 'email_too_long':
          return t('errorEmailTooLong');
        case 'email_invalid':
          return t('errorEmailInvalid');
      }
    },
    [t],
  );

  const handleTerminalStop = useCallback(
    (reason: ChatTerminalReason) => {
      pollerRef.current?.markTerminal(reason);
      const stoppedSubmission = inFlightSubmissionRef.current ?? draftFieldsRef.current.pendingRetry;
      if (draftRef) {
        if (threadRef.current.conversation?.id) {
          draftRef.current = clearRetainedChatRetry(draftRef.current, threadRef.current.conversation.id);
          draftRef.current = clearRetainedChatDraft(draftRef.current, threadRef.current.conversation.id);
        }
        if (stoppedSubmission) {
          draftRef.current = clearRetainedChatRetry(draftRef.current, getRetryConversationId(stoppedSubmission));
        }
      }
      sendAbortRef.current?.abort();
      inFlightSubmissionRef.current = null;
      readSyncAbortRef.current?.abort();
      submittingRef.current = false;
      refreshingRef.current = false;
      readSyncInFlightRef.current = 0;
      pendingReadTargetRef.current = null;
      setSubmitting(false);
      setRefreshing(false);
      setPendingRetry(null);
      setRetryNotice(null);
      setSubmitError(null);
      setRefreshError(null);
      setSyncNotice(null);
      setSyncFailures(0);
      setHasNewMessages(false);
      commitThread((prev) => ({
        ...prev,
        terminalReason: prev.terminalReason ?? reason,
      }));
    },
    [commitThread, draftRef],
  );

  const handleTerminalStopRef = useRef(handleTerminalStop);
  handleTerminalStopRef.current = handleTerminalStop;

  const syncVisibleReadNow = useCallback(async () => {
    if (!mountedRef.current || !visibleRef.current) return;
    const snap = threadRef.current;
    const container = bodyScrollRef.current;
    if (
      !snap.conversation ||
      (snap.terminalReason !== null && snap.terminalReason !== 'closed') ||
      sessionPhaseRef.current !== 'ready' ||
      !container
    ) {
      return;
    }

    const targetConversationId = snap.conversation.id;
    const attemptEpoch = epochRef.current;
    const contiguousSeq = contiguousMessageSeq(snap.messages);
    if (contiguousSeq <= 0) return;

    const containerRect = container.getBoundingClientRect();
    const viewport = window.visualViewport;
    const viewportTop = viewport?.offsetTop ?? 0;
    const viewportBottom = viewportTop + (viewport?.height ?? document.documentElement.clientHeight);
    const items = Array.from(
      container.querySelectorAll<HTMLElement>('[data-testid="chat-message-item"][data-seq]'),
    ).map((el) => {
      const rect = el.getBoundingClientRect();
      return { seq: Number(el.dataset.seq), top: rect.top, bottom: rect.bottom };
    });

    const visibilityState: 'visible' | 'hidden' =
      typeof document !== 'undefined' && document.visibilityState === 'hidden' ? 'hidden' : 'visible';

    const maxVisibleSeq = selectMaxVisibleContiguousSeq({
      contiguousSeq,
      visibilityState,
      containerTop: Math.max(containerRect.top, viewportTop),
      containerBottom: Math.min(containerRect.bottom, viewportBottom),
      items,
    });

    const existingPending = pendingReadTargetRef.current;
    const pendingReadSeq =
      existingPending && existingPending.conversationId === targetConversationId
        ? existingPending.seq
        : 0;
    if (visibilityState === 'visible' && pendingReadSeq > 0 && confirmedReadSeqRef.current >= pendingReadSeq) {
      pendingReadTargetRef.current = null;
    }

    const targetReadSeq = resolveReadAckTargetSeq({
      visibilityState,
      contiguousSeq,
      maxVisibleSeq,
      pendingReadSeq,
      confirmedReadSeq: confirmedReadSeqRef.current,
      inFlightReadSeq: readSyncInFlightRef.current,
    });
    if (targetReadSeq <= 0) return;

    pendingReadTargetRef.current = {
      conversationId: targetConversationId,
      seq: Math.max(pendingReadSeq, targetReadSeq),
    };
    readSyncInFlightRef.current = targetReadSeq;
    readSyncAbortRef.current?.abort();
    const controller = new AbortController();
    readSyncAbortRef.current = controller;

    const res = await markChatRead(targetConversationId, targetReadSeq, localeRef.current, {
      signal: controller.signal,
    });

    if (readSyncAbortRef.current !== controller) return;
    readSyncAbortRef.current = null;
    readSyncInFlightRef.current = 0;
    if (!mountedRef.current || controller.signal.aborted || attemptEpoch !== epochRef.current) return;

    const latestSnap = threadRef.current;
    if (!latestSnap.conversation || latestSnap.conversation.id !== targetConversationId) return;

    if (!res.ok) {
      const terminal = classifyChatFailureTerminal(res, { audience: 'visitor' });
      if (terminal) {
        handleTerminalStopRef.current(terminal);
      }
      return;
    }

    const nextConfirmed = Math.max(confirmedReadSeqRef.current, res.data.lastReadSeq);
    confirmedReadSeqRef.current = nextConfirmed;
    if (
      pendingReadTargetRef.current?.conversationId === targetConversationId &&
      nextConfirmed >= pendingReadTargetRef.current.seq
    ) {
      pendingReadTargetRef.current = null;
    }
    if (nextConfirmed > latestSnap.lastReadSeq) {
      commitThread((prev) => {
        if (!prev.conversation || prev.conversation.id !== targetConversationId) return prev;
        return {
          ...prev,
          lastReadSeq: Math.max(prev.lastReadSeq, nextConfirmed),
        };
      });
    }
  }, [commitThread]);

  const scheduleVisibleReadSync = useCallback(() => {
    if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      void syncVisibleReadNow();
      return;
    }
    if (readSyncRafRef.current !== null) {
      window.cancelAnimationFrame(readSyncRafRef.current);
    }
    readSyncRafRef.current = window.requestAnimationFrame(() => {
      readSyncRafRef.current = null;
      void syncVisibleReadNow();
    });
  }, [syncVisibleReadNow]);

  const scheduleVisibleReadRef = useRef(scheduleVisibleReadSync);
  scheduleVisibleReadRef.current = scheduleVisibleReadSync;

  const applyUpdatesSnapshot = useCallback(
    (targetConversationId: string, snapshot: ChatUpdatesSnapshot, options?: { replace?: boolean }) => {
      const replace = options?.replace === true;
      const prevMaxSeq = replace ? 0 : threadRef.current.messages.reduce((max, item) => Math.max(max, item.seq), 0);
      const container = bodyScrollRef.current;
      const wasScrolledUp = replace ? false : (container ? !isContainerNearBottom(container) : scrolledUpRef.current);
      scrolledUpRef.current = wasScrolledUp;

      const nextConfirmedRead = replace
        ? snapshot.read.lastReadSeq
        : Math.max(confirmedReadSeqRef.current, snapshot.read.lastReadSeq);
      confirmedReadSeqRef.current = nextConfirmedRead;
      if (
        replace ||
        (pendingReadTargetRef.current?.conversationId === targetConversationId &&
          nextConfirmedRead >= pendingReadTargetRef.current.seq)
      ) {
        pendingReadTargetRef.current = null;
      }

      const nextSnapshot = commitThread((prev) => {
        if (!replace && prev.conversation && prev.conversation.id !== targetConversationId) return prev;
        const baseConversation = replace ? null : prev.conversation;
        const baseMessages = replace ? [] : prev.messages;
        const baseAuthors = replace ? [] : prev.authors;
        const nextConversation = mergeConversationSnapshot(baseConversation, snapshot.conversation);
        const nextMessages = mergeChatMessages(baseMessages, snapshot.messages);
        const nextAuthors = mergeChatAuthors(baseAuthors, snapshot.authors);
        const nextMap = replace ? new Map<string, string>() : new Map(prev.receivedAtByMessageId);
        for (const msg of snapshot.messages) {
          if (!nextMap.has(msg.id)) {
            nextMap.set(msg.id, msg.createdAt);
          }
        }
        const nextTerminal: ChatTerminalReason | null = isConversationTerminalStatus(nextConversation)
          ? (nextConversation.anonymizedAt !== null ? 'anonymized' : 'closed')
          : (replace ? null : prev.terminalReason);
        return {
          conversation: nextConversation,
          messages: nextMessages,
          authors: nextAuthors,
          lastSeq: contiguousMessageSeq(nextMessages),
          lastReadSeq: replace ? nextConfirmedRead : Math.max(prev.lastReadSeq, nextConfirmedRead),
          receipt: replace ? null : prev.receipt,
          receivedAtByMessageId: nextMap,
          terminalReason: nextTerminal,
        };
      });

      const nextMaxSeq = nextSnapshot.messages.reduce((max, item) => Math.max(max, item.seq), 0);
      if (replace || nextMaxSeq > prevMaxSeq) {
        if (wasScrolledUp) {
          setHasNewMessages(true);
        } else {
          scrollToBottomPendingRef.current = true;
          setHasNewMessages(false);
        }
      }
    },
    [commitThread],
  );

  const applyUpdatesRef = useRef(applyUpdatesSnapshot);
  applyUpdatesRef.current = applyUpdatesSnapshot;

  const translateRef = useRef(t);
  translateRef.current = t;

  const syncRetryStateForConversation = useCallback(
    (targetConversationId: string | null) => {
      const fields = draftFieldsRef.current;
      const transition = resolveComposerDraftOnConversationSwitch({
        draft: draftRef?.current,
        current: {
          conversationId: draftConversationIdRef.current,
          ...fields,
        },
        inFlightSubmission: inFlightSubmissionRef.current,
        targetConversationId,
        fallbackRetryError: translateRef.current('sendUnconfirmed'),
      });

      if (draftRef) {
        draftRef.current = transition.nextDraft;
      }
      draftConversationIdRef.current = targetConversationId;

      if (transition.abortInFlight) {
        sendAbortRef.current?.abort();
        inFlightSubmissionRef.current = null;
        submittingRef.current = false;
        setSubmitting(false);
      }

      if (transition.updateComposer) {
        setEmail(transition.composer.email);
        setBodyText(transition.composer.bodyText);
        if (transition.composer.clientConversationId) {
          setClientConversationId(transition.composer.clientConversationId);
        }
        setClientMessageId(transition.composer.clientMessageId ?? randomChatUuid());
        setPendingRetry(transition.composer.pendingRetry);
        setRetryNotice(transition.composer.retryNotice);
        setSubmitError(transition.composer.submitError);
        if (transition.composer.resetFieldErrors) {
          setFieldErrors({});
        }
      }
    },
    [draftRef],
  );

  const runSessionCheck = useCallback(
    async (options?: { resetTerminal?: boolean }) => {
      sessionAbortRef.current?.abort();
      const controller = new AbortController();
      sessionAbortRef.current = controller;

      const currentConversationId = threadRef.current.conversation?.id ?? null;
      const candidateResumeId = resumeIdRef.current;
      const resumeId =
        options?.resetTerminal ||
        !candidateResumeId ||
        candidateResumeId === ignoredResumeId.current ||
        candidateResumeId === currentConversationId
          ? null
          : candidateResumeId;
      const isSwitchingConversation = Boolean(resumeId && currentConversationId && currentConversationId !== resumeId);

      // 切换至外部同步的新会话 B 时，立刻递增 epoch 并中止旧会话 A 的轮询与已读同步，防止 A 的异步回调覆盖 B。
      if (isSwitchingConversation) {
        epochRef.current += 1;
        readSyncAbortRef.current?.abort();
        readSyncAbortRef.current = null;
        readSyncInFlightRef.current = 0;
        pollerRef.current?.reset();
      }
      const attemptEpoch = epochRef.current;
      inFlightResumeIdRef.current = resumeId;

      sessionPhaseRef.current = 'checking';
      setSessionPhase('checking');
      setSessionError(null);
      if (options?.resetTerminal) {
        commitThread((prev) => ({ ...prev, terminalReason: null }));
      }

      const result = await (resumeId
        ? fetchChatConversationUpdates(resumeId, 0, locale, { signal: controller.signal })
        : openChatSession(locale, { signal: controller.signal }));
      if (sessionAbortRef.current === controller) {
        inFlightResumeIdRef.current = null;
      }
      if (!mountedRef.current || controller.signal.aborted || attemptEpoch !== epochRef.current) return false;

      if (!result.ok) {
        const terminal = classifyChatFailureTerminal(result, { audience: 'visitor' });
        if (terminal) {
          if (isSwitchingConversation) {
            // 切换目标会话不可恢复时，静默清空本地旧会话状态（不调用 onThreadChange，绝不把旧会话 A 反向写回覆盖共享存储）。
            ignoredResumeId.current = resumeId;
            syncRetryStateForConversation(null);
            const emptyThread = createInitialThread(null);
            threadRef.current = emptyThread;
            setThread(emptyThread);
            confirmedReadSeqRef.current = 0;
            pendingReadTargetRef.current = null;
            sessionPhaseRef.current = 'unavailable';
            setSessionPhase('unavailable');
            setSessionError(result.text || t('sessionUnavailable'));
            return false;
          }
          if (resumeId && draftRef) {
            draftRef.current = clearRetainedChatRetry(draftRef.current, resumeId);
          }
          handleTerminalStopRef.current(terminal);
          setSessionPhase('unavailable');
          return false;
        }
        sessionPhaseRef.current = 'unavailable';
        setSessionPhase('unavailable');
        setSessionError(result.text || t('sessionUnavailable'));
        return false;
      }

      if ('conversation' in result.data) {
        // A product link must never append to an unrelated conversation restored from this browser.
        if (productSlug && result.data.conversation.productSlug !== productSlug) {
          ignoredResumeId.current = resumeId;
          if (isSwitchingConversation) {
            sessionPhaseRef.current = 'ready';
            setSessionPhase('ready');
            return false;
          }
          syncRetryStateForConversation(null);
          sessionPhaseRef.current = 'idle';
          setSessionPhase('idle');
          return false;
        }
        const loadedConversationId = result.data.conversation.id;
        syncRetryStateForConversation(loadedConversationId);
        if (isSwitchingConversation) {
          refreshingRef.current = false;
          pendingReadTargetRef.current = null;
          setRefreshing(false);
          setRefreshError(null);
          setSyncNotice(null);
          setSyncFailures(0);
          setHasNewMessages(false);
          pollerRef.current?.reset();
        }
        applyUpdatesRef.current(loadedConversationId, result.data, { replace: isSwitchingConversation });
      } else if (!result.data.available) {
        sessionPhaseRef.current = 'unavailable';
        setSessionPhase('unavailable');
        setSessionError(t('sessionUnavailable'));
        return false;
      }

      sessionPhaseRef.current = 'ready';
      setSessionPhase('ready');
      setSessionError(null);
      return true;
    },
    [commitThread, draftRef, locale, productSlug, syncRetryStateForConversation, t],
  );

  useEffect(() => {
    mountedRef.current = true;

    const poller = createChatPoller({
      audience: 'visitor',
      getTarget: () => {
        if (!mountedRef.current) return null;
        if (sessionPhaseRef.current !== 'ready') return null;
        const snap = threadRef.current;
        if (!snap.conversation || snap.terminalReason !== null) return null;
        return {
          conversationId: snap.conversation.id,
          afterSeq: contiguousMessageSeq(snap.messages),
        };
      },
      fetchUpdates: (target, signal) =>
        fetchChatConversationUpdates(target.conversationId, target.afterSeq, localeRef.current, {
          signal,
        }),
      detectTerminal: (updates) =>
        isConversationTerminalStatus(updates.conversation)
          ? (updates.conversation.anonymizedAt !== null ? 'anonymized' : 'closed')
          : null,
      onUpdates: (updates, ctx) => {
        if (!mountedRef.current) return;
        setRefreshError(null);
        setSyncNotice(null);
        setSyncFailures(0);
        applyUpdatesRef.current(ctx.conversationId, updates);
        const pendingRead = pendingReadTargetRef.current;
        if (
          pendingRead &&
          pendingRead.conversationId === ctx.conversationId &&
          pendingRead.seq > confirmedReadSeqRef.current
        ) {
          scheduleVisibleReadRef.current();
        }
      },
      onTerminal: (reason) => {
        if (!mountedRef.current) return;
        handleTerminalStopRef.current(reason);
      },
      onError: (failure, snapshot) => {
        if (!mountedRef.current) return;
        setSyncNotice(translateRef.current('syncRetryingNotice'));
        setSyncFailures(snapshot.consecutiveFailures);
        if (refreshingRef.current) {
          setRefreshError(failure.text || translateRef.current('refreshFailed'));
        }
      },
    });
    pollerRef.current = poller;
    poller.start();

    return () => {
      mountedRef.current = false;
      if (draftRef && inFlightSubmissionRef.current) {
        const fields = draftFieldsRef.current;
        draftRef.current = retainChatRetryInDraft(draftRef.current, {
          conversationId: getRetryConversationId(inFlightSubmissionRef.current),
          email: fields.email,
          bodyText: fields.bodyText,
          clientConversationId: fields.clientConversationId,
          clientMessageId: fields.clientMessageId,
          pendingRetry: inFlightSubmissionRef.current,
          retryNotice: 'unconfirmed',
          submitError: translateRef.current('sendUnconfirmed'),
        });
      }
      if (readSyncRafRef.current !== null && typeof window !== 'undefined') {
        window.cancelAnimationFrame(readSyncRafRef.current);
        readSyncRafRef.current = null;
      }
      sessionAbortRef.current?.abort();
      sendAbortRef.current?.abort();
      readSyncAbortRef.current?.abort();
      if (pollerRef.current === poller) {
        pollerRef.current = null;
      }
      poller.dispose();
    };
  }, [draftRef]);

  useEffect(() => {
    const phase = sessionPhaseRef.current;
    const request = sessionAbortRef.current;
    const needsCheck = phase === 'idle' || (phase === 'checking' && (!request || request.signal.aborted));
    // 产品卡创建了新会话并同步回全局悬浮球时，即使悬浮容器已持有旧会话 A，也要安全切换加载至新会话 B。
    const needsSyncResume = shouldSyncResumeConversation({
      resumeConversationId,
      ignoredResumeId: ignoredResumeId.current,
      currentConversationId: threadRef.current.conversation?.id ?? null,
      inFlightResumeId: inFlightResumeIdRef.current,
      phase,
    });
    if (((!deferSession || resumeConversationId || focusRequest > 0) && needsCheck) || needsSyncResume) {
      void runSessionCheck();
    }
  }, [deferSession, focusRequest, resumeConversationId, runSessionCheck]);

  useEffect(() => {
    if (visible && (!deferSession || focusRequest > 0)) panelRef.current?.focus({ preventScroll: true });
  }, [deferSession, focusRequest, visible]);

  const lastFocusedRequest = useRef(0);
  useEffect(() => {
    if (!visible || focusRequest <= lastFocusedRequest.current || sessionPhase !== 'ready') return;
    lastFocusedRequest.current = focusRequest;
    if (panelRef.current === document.activeElement && window.matchMedia('(pointer: fine)').matches) {
      bodyInputRef.current?.focus({ preventScroll: true });
    }
  }, [focusRequest, sessionPhase, visible]);

  useEffect(() => {
    pollerRef.current?.syncTarget();
  }, [locale, sessionPhase, thread.conversation?.id, thread.terminalReason]);

  useEffect(() => {
    const container = bodyScrollRef.current;
    if (visible && container && scrollToBottomPendingRef.current) {
      scrollToBottomPendingRef.current = false;
      container.scrollTop = container.scrollHeight;
      scrolledUpRef.current = false;
      setHasNewMessages(false);
    }
    scheduleVisibleReadSync();
  }, [
    thread.conversation?.id,
    thread.lastSeq,
    thread.messages.length,
    sessionPhase,
    thread.terminalReason,
    scheduleVisibleReadSync,
    visible,
  ]);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        readSyncAbortRef.current?.abort();
        readSyncAbortRef.current = null;
        readSyncInFlightRef.current = 0;
        return;
      }
      scheduleVisibleReadSync();
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => document.removeEventListener('visibilitychange', onVisibilityChange);
  }, [scheduleVisibleReadSync]);

  useEffect(() => {
    if (!visible) return;
    const viewport = window.visualViewport;
    window.addEventListener('scroll', scheduleVisibleReadSync, { passive: true });
    window.addEventListener('resize', scheduleVisibleReadSync);
    viewport?.addEventListener('scroll', scheduleVisibleReadSync, { passive: true });
    viewport?.addEventListener('resize', scheduleVisibleReadSync);
    return () => {
      window.removeEventListener('scroll', scheduleVisibleReadSync);
      window.removeEventListener('resize', scheduleVisibleReadSync);
      viewport?.removeEventListener('scroll', scheduleVisibleReadSync);
      viewport?.removeEventListener('resize', scheduleVisibleReadSync);
    };
  }, [scheduleVisibleReadSync, visible]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || !visible) return;
      event.preventDefault();
      onClose();
      entryButtonRef.current?.focus({ preventScroll: true });
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [entryButtonRef, onClose, visible]);

  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const updateViewport = () => {
      const height = Math.max(260, Math.round(vv.height));
      const offsetBottom = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
      setVvVars({
        height: `${height}px`,
        offsetBottom: `${offsetBottom}px`,
      });
    };
    updateViewport();
    vv.addEventListener('resize', updateViewport);
    vv.addEventListener('scroll', updateViewport);
    window.addEventListener('resize', updateViewport);
    return () => {
      vv.removeEventListener('resize', updateViewport);
      vv.removeEventListener('scroll', updateViewport);
      window.removeEventListener('resize', updateViewport);
    };
  }, []);

  const handleCloseClick = () => {
    onClose();
    entryButtonRef.current?.focus({ preventScroll: true });
  };

  const handleFallbackEmail = () => {
    onClose();
    if (onInquiryFallback) onInquiryFallback();
    else window.dispatchEvent(new Event(INQUIRY_EMAIL_EVENT));
  };

  const handleBodyScroll = () => {
    const container = bodyScrollRef.current;
    if (!container) return;
    const nearBottom = isContainerNearBottom(container);
    scrolledUpRef.current = !nearBottom;
    if (nearBottom) {
      setHasNewMessages(false);
    }
    scheduleVisibleReadSync();
  };

  const handleJumpToNewMessages = () => {
    const container = bodyScrollRef.current;
    if (container) {
      container.scrollTop = container.scrollHeight;
    }
    scrolledUpRef.current = false;
    setHasNewMessages(false);
    scheduleVisibleReadSync();
  };

  const handleStartNewConversation = async () => {
    if (startingNewRef.current) return;
    startingNewRef.current = true;
    epochRef.current += 1;

    sendAbortRef.current?.abort();
    readSyncAbortRef.current?.abort();
    submittingRef.current = false;
    refreshingRef.current = false;
    readSyncInFlightRef.current = 0;
    confirmedReadSeqRef.current = 0;
    pendingReadTargetRef.current = null;
    scrolledUpRef.current = false;
    scrollToBottomPendingRef.current = false;
    setSubmitting(false);
    setRefreshing(false);
    setStartingNew(true);

    if (draftRef) {
      draftRef.current = clearRetainedChatRetry(draftRef.current, threadRef.current.conversation?.id ?? null);
      draftRef.current = clearRetainedChatDraft(draftRef.current, threadRef.current.conversation?.id ?? null);
      draftRef.current = clearRetainedChatRetry(draftRef.current, null);
      draftRef.current = clearRetainedChatDraft(draftRef.current, null);
    }
    draftConversationIdRef.current = null;

    const emptyThread: ThreadSnapshot = {
      conversation: null,
      messages: [],
      authors: [],
      lastSeq: 0,
      lastReadSeq: 0,
      receipt: null,
      receivedAtByMessageId: new Map(),
      terminalReason: null,
    };
    threadRef.current = emptyThread;
    setThread(emptyThread);
    onThreadChange(null);

    setEmail('');
    setBodyText('');
    setFieldErrors({});
    setSubmitError(null);
    setRefreshError(null);
    setSyncNotice(null);
    setSyncFailures(0);
    setHasNewMessages(false);
    setClientConversationId(randomChatUuid());
    setClientMessageId(randomChatUuid());
    setPendingRetry(null);
    setRetryNotice(null);
    pollerRef.current?.reset();

    await runSessionCheck({ resetTerminal: true });
    if (mountedRef.current) {
      startingNewRef.current = false;
      setStartingNew(false);
    }
  };

  const translateFailureNotice = (notice: ChatRetryNoticeKind): string => {
    switch (notice) {
      case 'unconfirmed':
        return t('sendUnconfirmed');
      case 'offline_retryable':
        return t('offlineFailedNotice');
      case 'idempotency_conflict':
        return t('idempotencyConflictNotice');
      case 'retryable':
        return t('sendFailedNotice');
    }
  };

  const executeSubmission = async () => {
    const activeThread = threadRef.current;
    if (submittingRef.current || !['idle', 'ready'].includes(sessionPhaseRef.current) || activeThread.terminalReason !== null) {
      return;
    }

    const activeConversationId = activeThread.conversation?.id ?? null;
    let submission: MessageSubmission;
    if (pendingRetry !== null) {
      if (!doesRetryMatchConversation(pendingRetry, activeConversationId)) {
        // 绝不允许在显示其他会话时重放属于原会话的待确认重试载荷；原载荷保留在 retainedRetries 供切回原会话恢复。
        syncRetryStateForConversation(activeConversationId);
        return;
      }
      submission = pendingRetry;
    } else {
      const includeEmail = activeThread.conversation === null;
      const validation = validateVisitorComposer({
        bodyText,
        email,
        includeEmail,
      });

      if (!validation.valid) {
        const nextErrors: { bodyText?: string; email?: string } = {};
        if (validation.errors.email) {
          nextErrors.email = translateFieldCode(validation.errors.email);
        }
        if (validation.errors.bodyText) {
          nextErrors.bodyText = translateFieldCode(validation.errors.bodyText);
        }
        setFieldErrors(nextErrors);
        setSubmitError(null);
        setRetryNotice(null);
        if (nextErrors.email) {
          emailInputRef.current?.focus();
        } else if (nextErrors.bodyText) {
          bodyInputRef.current?.focus();
        }
        return;
      }

      submission = selectChatSubmissionPayload({
        pendingRetry: null,
        conversationId: activeConversationId,
        clientConversationId,
        clientMessageId,
        locale,
        bodyText: validation.bodyText,
        email: validation.email,
        productSlug,
        sourcePath,
      });
    }

    setFieldErrors({});
    setSubmitError(null);
    setRefreshError(null);
    submittingRef.current = true;
    setSubmitting(true);

    if (sessionPhaseRef.current === 'idle') {
      if (!(await runSessionCheck())) {
        submittingRef.current = false;
        if (mountedRef.current) setSubmitting(false);
        return;
      }
      if (!doesRetryMatchConversation(submission, threadRef.current.conversation?.id ?? null)) {
        submittingRef.current = false;
        if (mountedRef.current) setSubmitting(false);
        return;
      }
    }

    sendAbortRef.current?.abort();
    const controller = new AbortController();
    sendAbortRef.current = controller;
    const attemptEpoch = epochRef.current;

    const handleFailure = (
      failure: Parameters<typeof resolveChatSendFailure>[0]['failure'],
      startedOfflineOnAttempt: boolean,
    ) => {
      const resolution = resolveChatSendFailure({
        failure,
        submission,
        hadPendingRetry: pendingRetry !== null,
        audience: 'visitor',
        startedOffline: startedOfflineOnAttempt,
      });
      if (resolution.kind === 'terminal') {
        handleTerminalStop(resolution.terminalReason);
        return;
      }
      if (resolution.kind === 'field_errors') {
        if (draftRef) draftRef.current = clearRetainedChatRetry(draftRef.current, getRetryConversationId(submission));
        setPendingRetry(null);
        setRetryNotice(null);
        setFieldErrors(resolution.fieldErrors);
        setSubmitError(null);
        if (resolution.fieldErrors.email) emailInputRef.current?.focus();
        else if (resolution.fieldErrors.bodyText) bodyInputRef.current?.focus();
        return;
      }
      if (resolution.pendingSubmission === null && draftRef) {
        draftRef.current = clearRetainedChatRetry(draftRef.current, getRetryConversationId(submission));
      }
      setPendingRetry(resolution.pendingSubmission);
      setRetryNotice(resolution.notice);
      setSubmitError(translateFailureNotice(resolution.notice));
    };

    const startedOffline = isNavigatorOffline();
    if (pendingRetry === null && startedOffline) {
      submittingRef.current = false;
      setSubmitting(false);
      handleFailure(
        {
          ok: false,
          text: '',
          action: 'retry',
          envelope: 'unavailable',
          retryable: true,
          attempts: 0,
          transient: true,
        },
        true,
      );
      return;
    }

    inFlightSubmissionRef.current = submission;
    if ('clientConversationId' in submission) {
      const attemptConversationId = submission.clientConversationId;
      const analyticsContext = chatStartTracker.bindAttemptContext(attemptConversationId);
      const res = await createChatConversation(submission, { signal: controller.signal });

      if (!mountedRef.current || controller.signal.aborted || attemptEpoch !== epochRef.current) {
        return;
      }
      inFlightSubmissionRef.current = null;
      submittingRef.current = false;
      setSubmitting(false);

      if (!res.ok) {
        handleFailure(res, startedOffline);
        return;
      }

      if (draftRef) {
        draftRef.current = clearRetainedChatRetry(draftRef.current, null);
        draftRef.current = clearRetainedChatDraft(draftRef.current, null);
      }
      draftConversationIdRef.current = res.data.conversationId;
      setPendingRetry(null);
      setRetryNotice(null);
      chatStartTracker.emitOnCreateSuccess({
        context: analyticsContext,
        clientConversationId: attemptConversationId,
        productSlug: submission.productSlug,
      });

      const nowIso = res.data.receivedAt;
      const createdConversation: ChatConversationDTO = {
        id: res.data.conversationId,
        locale: submission.locale,
        productSlug: submission.productSlug ?? null,
        sourcePath: submission.sourcePath ?? null,
        status: 'OPEN',
        version: 1,
        createdAt: res.data.message.createdAt,
        updatedAt: res.data.message.createdAt,
        lastActivityAt: res.data.message.createdAt,
        retainUntil: new Date(Date.parse(nowIso) + 90 * 24 * 60 * 60 * 1000).toISOString(),
        anonymizedAt: null,
      };
      const newReceipt: ChatReceiptBanner = {
        conversationId: res.data.conversationId,
        messageId: res.data.message.id,
        seq: res.data.message.seq,
        receivedAt: res.data.receivedAt,
      };

      confirmedReadSeqRef.current = 0;
      scrollToBottomPendingRef.current = true;
      commitThread((prev) => {
        const nextConversation = mergeConversationSnapshot(prev.conversation, createdConversation);
        const nextMessages = mergeChatMessages(prev.messages, [res.data.message]);
        const nextMap = new Map(prev.receivedAtByMessageId);
        nextMap.set(res.data.message.id, res.data.receivedAt);
        const nextTerminal = isConversationTerminalStatus(nextConversation)
          ? (nextConversation.anonymizedAt !== null ? 'anonymized' : 'closed')
          : prev.terminalReason;
        return {
          conversation: nextConversation,
          messages: nextMessages,
          authors: prev.authors,
          lastSeq: contiguousMessageSeq(nextMessages),
          lastReadSeq: prev.lastReadSeq,
          receipt: pickLatestReceipt(prev.receipt, newReceipt),
          receivedAtByMessageId: nextMap,
          terminalReason: nextTerminal,
        };
      });

      setBodyText('');
      setEmail('');
      setClientMessageId(randomChatUuid());
      return;
    }

    const targetConversationId = submission.conversationId;
    const res = await appendChatMessage(submission, { signal: controller.signal });

    if (!mountedRef.current || controller.signal.aborted || attemptEpoch !== epochRef.current) {
      return;
    }
    inFlightSubmissionRef.current = null;
    submittingRef.current = false;
    setSubmitting(false);

    if (!res.ok) {
      handleFailure(res, startedOffline);
      return;
    }

    if (draftRef) {
      draftRef.current = clearRetainedChatRetry(draftRef.current, targetConversationId);
      draftRef.current = clearRetainedChatDraft(draftRef.current, targetConversationId);
    }
    setPendingRetry(null);
    setRetryNotice(null);
    const newReceipt: ChatReceiptBanner = {
      conversationId: targetConversationId,
      messageId: res.data.message.id,
      seq: res.data.message.seq,
      receivedAt: res.data.receivedAt,
    };

    scrollToBottomPendingRef.current = true;
    commitThread((prev) => {
      if (!prev.conversation || prev.conversation.id !== targetConversationId) return prev;
      const nextMessages = mergeChatMessages(prev.messages, [res.data.message]);
      const nextMap = new Map(prev.receivedAtByMessageId);
      nextMap.set(res.data.message.id, res.data.receivedAt);
      return {
        ...prev,
        messages: nextMessages,
        lastSeq: contiguousMessageSeq(nextMessages),
        receipt: pickLatestReceipt(prev.receipt, newReceipt),
        receivedAtByMessageId: nextMap,
      };
    });

    setBodyText('');
    setClientMessageId(randomChatUuid());
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await executeSubmission();
  };

  const handleRefreshMessages = async () => {
    const activeThread = threadRef.current;
    if (!activeThread.conversation || activeThread.terminalReason !== null || refreshingRef.current) {
      return;
    }
    const poller = pollerRef.current;
    if (!poller) return;

    const attemptEpoch = epochRef.current;
    refreshingRef.current = true;
    setRefreshing(true);
    setRefreshError(null);

    await poller.refreshNow();

    if (!mountedRef.current || attemptEpoch !== epochRef.current) {
      return;
    }
    refreshingRef.current = false;
    setRefreshing(false);
    const snap = poller.getSnapshot();
    if (snap.lastError && threadRef.current.terminalReason === null) {
      setRefreshError(snap.lastError.text || t('refreshFailed'));
    }
  };

  const { conversation, messages, receipt, receivedAtByMessageId, terminalReason, lastSeq } = thread;

  const terminalMessage =
    terminalReason === 'closed' || terminalReason === 'anonymized'
      ? t('endedClosedNotice')
      : terminalReason === 'forbidden'
        ? t('endedForbiddenNotice')
        : terminalReason !== null
          ? t('endedExpiredNotice')
          : null;

  const composerDisabled = sessionPhase === 'checking' || sessionPhase === 'unavailable' || terminalReason !== null;
  const composerDisabledReason =
    terminalMessage ?? (sessionPhase === 'checking' ? t('checkingSession') : sessionError ?? t('sessionUnavailable'));

  const panelStyle: CSSProperties = {
    ...(vvVars.height ? { '--chat-vv-height': vvVars.height } : {}),
    ...(vvVars.offsetBottom ? { '--chat-vv-offset-bottom': vvVars.offsetBottom } : {}),
  } as CSSProperties;

  return (
    <section
      ref={panelRef}
      id={panelId}
      className="pj-chat-panel"
      hidden={!visible}
      style={panelStyle}
      tabIndex={-1}
      role="region"
      aria-labelledby={titleId}
      data-testid="chat-panel"
      data-live-chat
      data-conversation-id={conversation?.id ?? ''}
      data-last-seq={lastSeq}
      data-status={terminalReason ?? sessionPhase}
    >
      <header className="pj-chat-header">
        <div className="pj-chat-header-title-group">
          <h2 id={titleId} className="pj-chat-title">
            {t('liveTitle')}
            {productName && <> · {productName}</>}
          </h2>
          {sessionPhase === 'ready' && terminalReason === null && (
            <span
              className="pj-chat-badge"
              data-testid="chat-availability-status"
              data-offline={offlineHours ? '1' : '0'}
            >
              {offlineHours ? t('offlineMessage') : t('liveStatus')}
            </span>
          )}
        </div>
        <div className="pj-chat-header-actions">
          {conversation && terminalReason === null && (
            <Button
              type="button"
              variant="secondary"
              context="public"
              id="chat-refresh"
              data-testid="chat-refresh"
              aria-label={t('refreshMessages')}
              title={t('refreshMessages')}
              busy={refreshing}
              busyLabel={t('refreshing')}
              onClick={handleRefreshMessages}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M20 11a8 8 0 1 0-2.3 6.7M20 4v7h-7" />
              </svg>
            </Button>
          )}
          <Button
            type="button"
            variant="secondary"
            context="public"
            id="chat-close"
            data-testid="chat-close"
            aria-label={t('closeChatAria')}
            title={t('closeChat')}
            onClick={handleCloseClick}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              <path d="m6 6 12 12M6 18 18 6" />
            </svg>
          </Button>
        </div>
      </header>

      <div ref={bodyScrollRef} className="pj-chat-body" onScroll={handleBodyScroll}>
        {sessionPhase === 'checking' && (
          <Status tone="loading" prefix={t('statusPrefix')} data-testid="chat-session-loading">
            {t('checkingSession')}
          </Status>
        )}

        {messages.length === 0 && (sessionPhase === 'ready' || sessionPhase === 'idle') && terminalReason === null && (
          <div className="pj-chat-note-group">
            <p className="pj-chat-note" data-testid="chat-offline-note" data-offline={offlineHours ? '1' : '0'}>
              {offlineHours ? t('offlineNote') : t('liveNote')}
            </p>
            {offlineHours && directChannels.length > 0 && (
              <p className="pj-chat-note" style={{ marginTop: 6 }} data-testid="chat-offline-channels">
                {t('offlineChannelsLabel')}{' '}
                {directChannels.map((ch, index) => (
                  <span key={ch.kind}>
                    {index > 0 ? ' · ' : ''}
                    <a
                      href={ch.href}
                      target={ch.kind === 'email' ? undefined : '_blank'}
                      rel={ch.kind === 'email' ? undefined : 'noopener noreferrer'}
                      style={{ textDecoration: 'underline', fontWeight: 600 }}
                    >
                      {ch.display}
                    </a>
                  </span>
                ))}
              </p>
            )}
          </div>
        )}

        {sessionPhase === 'unavailable' && terminalReason === null && (
          <div className="pj-chat-recovery" data-testid="chat-session-unavailable">
            <Status tone="warning" urgent prefix={t('unavailablePrefix')}>
              {sessionError || t('sessionUnavailable')}
            </Status>
            <div className="pj-chat-recovery-actions">
              <Button
                type="button"
                variant="secondary"
                context="public"
                data-testid="chat-session-retry"
                onClick={() => void runSessionCheck()}
              >
                {t('retryAction')}
              </Button>
              <Button
                type="button"
                variant="secondary"
                context="public"
                data-testid="chat-fallback-email"
                onClick={handleFallbackEmail}
              >
                {t('useEmailEntry')}
              </Button>
            </div>
          </div>
        )}

        {terminalReason !== null && (
          <div className="pj-chat-recovery" data-testid="chat-terminal-banner">
            <Status tone="warning" urgent prefix={t('endedPrefix')}>
              {terminalMessage}
            </Status>
            <div className="pj-chat-recovery-actions">
              <Button
                type="button"
                variant="primary"
                context="public"
                id="chat-start-new"
                data-testid="chat-start-new"
                busy={startingNew}
                busyLabel={t('startingNew')}
                onClick={() => void handleStartNewConversation()}
              >
                {t('startNewConversation')}
              </Button>
            </div>
          </div>
        )}

        {syncNotice && terminalReason === null && (
          <Status
            tone="warning"
            prefix={t('statusPrefix')}
            data-testid="chat-sync-status"
            data-failures={syncFailures}
          >
            {syncNotice}
          </Status>
        )}

        {refreshError && terminalReason === null && (
          <Status tone="error" urgent prefix={t('errorPrefix')} data-testid="chat-refresh-error">
            {refreshError}
          </Status>
        )}

        {submitError && terminalReason === null && (
          <div className="pj-chat-recovery" data-testid="chat-send-error">
            <Status tone="error" urgent prefix={t('errorPrefix')}>
              {submitError}
            </Status>
            <div className="pj-chat-recovery-actions">
              {retryNotice !== 'idempotency_conflict' && (
                <Button
                  type="button"
                  variant="primary"
                  context="public"
                  id="chat-retry"
                  data-testid="chat-retry"
                  aria-label={t('retryActionAria')}
                  busy={submitting}
                  busyLabel={t('sending')}
                  disabled={composerDisabled || submitting}
                  disabledReason={composerDisabled ? composerDisabledReason : undefined}
                  onClick={() => void executeSubmission()}
                >
                  {t('retryAction')}
                </Button>
              )}
              <Button
                type="button"
                variant="secondary"
                context="public"
                data-testid="chat-fallback-email"
                onClick={handleFallbackEmail}
              >
                {t('useEmailEntry')}
              </Button>
            </div>
          </div>
        )}

        <MessageList
          conversation={conversation}
          messages={messages}
          receipt={receipt}
          receivedAtByMessageId={receivedAtByMessageId}
          loading={sessionPhase === 'checking'}
          locale={locale}
        />
      </div>

      {hasNewMessages && terminalReason === null && (
        <div
          className="pj-chat-recovery-actions"
          style={{
            padding: '6px 12px',
            borderTop: 'var(--pj-border-width, 2px) solid var(--pj-border, #000000)',
            background: 'var(--pj-bg, #ffffff)',
          }}
        >
          <Button
            type="button"
            variant="primary"
            context="public"
            id="chat-new-messages"
            data-testid="chat-new-messages"
            aria-label={t('newMessagesAria')}
            onClick={handleJumpToNewMessages}
          >
            {t('newMessagesAction')}
          </Button>
        </div>
      )}

      {quoteProducts && terminalReason === null && !bodyText.includes(quoteProducts) && (
        <button type="button" className="pj-chat-quote" disabled={composerDisabled || submitting || !!pendingRetry}
          onClick={() => {
            setBodyText((text) => text ? text + '\n' + quoteProducts : quoteProducts);
            bodyInputRef.current?.focus();
          }}>
          {t('addProducts', { products: quoteProducts })}
        </button>
      )}
      <Composer
        sendOnEnter
        showEmailField={conversation === null}
        email={email}
        bodyText={bodyText}
        emailError={fieldErrors.email}
        bodyError={fieldErrors.bodyText}
        submitting={submitting}
        awaitingReceipt={pendingRetry !== null}
        disabled={composerDisabled}
        disabledReason={composerDisabledReason}
        emailInputRef={emailInputRef}
        bodyInputRef={bodyInputRef}
        onEmailChange={(value) => {
          setEmail(value);
          if (fieldErrors.email) setFieldErrors((prev) => ({ ...prev, email: undefined }));
        }}
        onBodyChange={(value) => {
          setBodyText(value);
          if (fieldErrors.bodyText) setFieldErrors((prev) => ({ ...prev, bodyText: undefined }));
        }}
        onSubmit={handleSubmit}
      />
    </section>
  );
}
