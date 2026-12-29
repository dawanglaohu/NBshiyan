'use client';

import '@/app/[locale]/contact/contact-chat.css';
import { useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Link, usePathname, useRouter } from '@/i18n/navigation';
import { useQuote } from '@/components/quote/QuoteProvider';
import { CHAT_PANEL_OPENED_EVENT, isPublishedProductSlug, resolveChatProductSlug, sanitizeChatSourcePath } from '@/lib/client/chat';
import { IdSchema } from '@/lib/contracts/common';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import ChatContainer, { type ChatDraft, type PersistedChatThreadState } from './ChatContainer';
import { ChatControlsContext, useChatControls } from './chat-context';
import {
  CHAT_THREAD_SYNC_EVENT,
  IDLE_EXTERNAL_THREAD_SYNC,
  dispatchChatThreadSync,
  readStoredConversationId,
  resolveFloatingThreadChange,
  writeStoredConversationId,
  type ChatThreadSyncDetail,
  type PendingExternalThreadSync,
} from './chat-storage';

export { useChatControls };

type Topic = { productSlug?: string; quoteProducts?: string; fromQuote?: boolean };

export function ChatButton({ children, className, fromQuote = false, onOpen, returnFocus, testId, fallback = '/contact' }: {
  children: ReactNode;
  className: string;
  fromQuote?: boolean;
  onOpen?: () => void;
  returnFocus?: RefObject<HTMLButtonElement | null>;
  testId?: string;
  fallback?: string;
}) {
  const chat = useContext(ChatControlsContext);
  const t = useTranslations('Nav');
  if (!chat || chat.available === false) {
    return <Link className={className} href={fallback} onClick={onOpen}>{t('emailQuote')}</Link>;
  }
  return (
    <button type="button" className={className} data-testid={testId} aria-expanded={chat.expanded}
      aria-controls={chat.expanded ? chat.panelId : undefined}
      onClick={(event) => {
        chat.show(returnFocus?.current ?? event.currentTarget, fromQuote);
        onOpen?.();
      }}>
      {children}
    </button>
  );
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const t = useTranslations('Chat');
  const names = useTranslations('Products.names');
  const locale = useLocale() === 'ru' ? 'ru' : 'en';
  const pathname = usePathname();
  const router = useRouter();
  const { items, open: drawerOpen } = useQuote();
  const panelId = useId();
  const launcher = useRef<HTMLButtonElement | null>(null);
  const returnFocusRef = useRef<HTMLButtonElement | null>(null);
  const storedIdRef = useRef<string | null>(null);
  const floatingThreadIdRef = useRef<string | null>(null);
  const externalSyncRef = useRef<PendingExternalThreadSync>(IDLE_EXTERNAL_THREAD_SYNC);
  const draftRef = useRef<ChatDraft | null>(null);
  const resumeHandledRef = useRef(false);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [open, setOpen] = useState(false);
  const [floatingActive, setFloatingActive] = useState(false);
  const [productOpen, setProductOpen] = useState(false);
  const [focusRequest, setFocusRequest] = useState(0);
  const [resumeId, setResumeId] = useState<string | null>(null);
  const [unread, setUnread] = useState(false);
  const [topic, setTopic] = useState<Topic>({});
  const expanded = open && !drawerOpen && !productOpen && available === true;

  useEffect(() => {
    const controller = new AbortController();
    fetch('/site/chat-availability.txt', { signal: controller.signal, cache: 'no-store' })
      .then(async (response) => {
        const enabled = response.ok && (await response.text()).trim() === '1';
        if (!controller.signal.aborted) setAvailable(enabled);
      })
      .catch(() => { if (!controller.signal.aborted) setAvailable(false); });
    return () => controller.abort();
  }, [pathname]);

  useEffect(() => {
    if (!available) return;
    const stored = readStoredConversationId();
    if (stored) {
      storedIdRef.current = stored;
      setResumeId(stored);
    }
    if (resumeHandledRef.current || typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    if (params.get('chat') !== 'resume') return;
    resumeHandledRef.current = true;
    const parsedFromUrl = IdSchema.safeParse(params.get('conversation'));
    const targetId = parsedFromUrl.success ? parsedFromUrl.data : stored;
    if (targetId) {
      storedIdRef.current = targetId;
      setResumeId(targetId);
      writeStoredConversationId(targetId);
    }
    params.delete('chat');
    params.delete('conversation');
    const cleanQuery = params.toString();
    const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${window.location.hash}`;
    try { window.history.replaceState(null, '', cleanUrl); } catch { /* ignore history restrictions */ }
    window.dispatchEvent(new CustomEvent(CHAT_PANEL_OPENED_EVENT, { detail: 'floating' }));
    setProductOpen(false);
    setFloatingActive(true);
    setOpen(true);
    setFocusRequest((request) => request + 1);
  }, [available]);

  // 监听来自 3D 产品卡片聊天（ProductChatEntry）的会话同步事件，切页或切回悬浮球时无缝续接同一对话。
  useEffect(() => {
    const onThreadSync = (event: Event) => {
      const detail = (event as CustomEvent<ChatThreadSyncDetail>).detail;
      if (!detail || detail.source === 'floating') return;
      setUnread(detail.unread);
      if (detail.conversationId !== storedIdRef.current) {
        externalSyncRef.current = {
          active: true,
          expectedId: detail.conversationId,
          staleId: floatingThreadIdRef.current,
        };
        storedIdRef.current = detail.conversationId;
        setResumeId(detail.conversationId);
        // 外部产品卡开启新会话时清除悬浮球上陈旧的 productSlug 绑定，避免被产品不匹配守卫拦截。
        if (detail.conversationId) setTopic((prev) => (prev.productSlug ? {} : prev));
      }
    };
    window.addEventListener(CHAT_THREAD_SYNC_EVENT, onThreadSync);
    return () => window.removeEventListener(CHAT_THREAD_SYNC_EVENT, onThreadSync);
  }, []);

  const onThreadChange = useCallback((thread: PersistedChatThreadState | null) => {
    const id = thread?.conversation.id ?? null;
    const syncDecision = resolveFloatingThreadChange({
      incomingId: id,
      pendingSync: externalSyncRef.current,
    });
    if (syncDecision.ignore) return;
    externalSyncRef.current = syncDecision.nextPendingSync;
    floatingThreadIdRef.current = id;

    const hasUnread = thread?.messages.some((message) => message.sender === 'OPERATOR' && message.seq > (thread.lastReadSeq ?? 0)) ?? false;
    setUnread(hasUnread);
    const previous = storedIdRef.current;
    if (id === previous) return;
    storedIdRef.current = id;
    if (!id) setResumeId(null);
    writeStoredConversationId(id, previous);
    dispatchChatThreadSync({ source: 'floating', conversationId: id, unread: hasUnread });
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    const button = returnFocusRef.current;
    if (button === launcher.current || !button?.isConnected) {
      requestAnimationFrame(() => launcher.current?.focus({ preventScroll: true }));
    }
  }, []);
  const setProductPanelOpen = useCallback((isOpen: boolean) => {
    setProductOpen(isOpen);
    if (isOpen) {
      setOpen(false);
      // 产品卡聊天打开时卸载后台悬浮容器，避免 DOM 中同时存在双份消息日志与双路轮询；未发草稿留在内存 draftRef。
      setFloatingActive(false);
    }
  }, []);

  useEffect(() => {
    const onPanelOpened = (event: Event) => {
      if ((event as CustomEvent).detail === 'product') {
        setProductOpen(true);
        setOpen(false);
        setFloatingActive(false);
      }
    };
    window.addEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    return () => window.removeEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
  }, []);

  function openPanel(button: HTMLButtonElement) {
    window.dispatchEvent(new CustomEvent(CHAT_PANEL_OPENED_EVENT, { detail: 'floating' }));
    const latestStored = readStoredConversationId();
    if (latestStored !== storedIdRef.current) {
      externalSyncRef.current = {
        active: true,
        expectedId: latestStored,
        staleId: floatingThreadIdRef.current,
      };
      storedIdRef.current = latestStored;
      setResumeId(latestStored);
    } else if (latestStored !== resumeId) {
      setResumeId(latestStored);
    }
    returnFocusRef.current = button;
    setProductOpen(false);
    setFloatingActive(true);
    setOpen(true);
    setFocusRequest((request) => request + 1);
  }

  function show(button: HTMLButtonElement, fromQuote: boolean) {
    const contact = pathname === PUBLIC_ROUTES.contact.path;
    const query = fromQuote ? '?from=quote' : contact ? window.location.search : '';
    const slugs = items.map((item) => item.slug);
    const productSlug = resolveChatProductSlug(query, slugs);
    const useList = new URLSearchParams(query).get('from') === 'quote';
    const publishedSlugs = slugs.filter(isPublishedProductSlug);
    const quoteProducts = useList && publishedSlugs.length > 0
      ? publishedSlugs.map((itemSlug) => names.has(itemSlug) ? names(itemSlug) : itemSlug).join(', ')
      : undefined;
    if (productSlug !== topic.productSlug) setResumeId(storedIdRef.current);
    setTopic({ productSlug, quoteProducts, fromQuote: useList });
    openPanel(button);
  }

  const slug = topic.productSlug;
  return (
    <ChatControlsContext.Provider value={{ available, expanded, panelId, storedConversationId: resumeId, show, setProductPanelOpen }}>
      {children}
      {available && (
        <button type="button" id="floating-human-contact" className="pj-chat-launcher" ref={launcher}
          aria-label={t(!open && unread ? 'launcherUnread' : 'launcherLabel')}
          aria-controls={expanded ? panelId : undefined} aria-expanded={expanded}
          hidden={drawerOpen || expanded} onClick={(event) => {
            if (focusRequest) openPanel(event.currentTarget);
            else show(event.currentTarget, false);
          }}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M20.5 11.5a7.5 7.5 0 0 1-7.5 7.5H5.5l1.4-3.4a7.5 7.5 0 1 1 13.6-4.1Z" />
            <path d="M9 11.5h8m-8 3h5" />
          </svg>
          {unread && <span className="pj-chat-unread-dot" data-testid="chat-launcher-unread" />}
        </button>
      )}
      {available && !productOpen && (open || floatingActive) && (
        <ChatContainer key={slug ?? ''} panelId={panelId} locale={locale}
          productSlug={slug} productName={slug && names.has(slug) ? names(slug) : undefined}
          quoteProducts={topic.quoteProducts}
          sourcePath={sanitizeChatSourcePath(locale, pathname)}
          persistedThread={null} draftRef={draftRef} onThreadChange={onThreadChange} entryButtonRef={returnFocusRef}
          onClose={close} visible={expanded} deferSession focusRequest={focusRequest} resumeConversationId={resumeId}
          onInquiryFallback={pathname === PUBLIC_ROUTES.contact.path ? undefined : () =>
            router.push(topic.fromQuote ? '/contact?from=quote#contact-email' : '/contact#contact-email')}
        />
      )}
    </ChatControlsContext.Provider>
  );
}

export default function ContactChatEntry({ available }: { available: boolean }) {
  const t = useTranslations('Chat');
  if (!available) return <p role="status" data-testid="contact-chat-unavailable">{t('deploymentUnavailable')}</p>;
  return <ChatButton className="btn sm" testId="contact-human-chat">{t('entryButton')}</ChatButton>;
}
