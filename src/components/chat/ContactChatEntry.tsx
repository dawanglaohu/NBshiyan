'use client';

import '@/app/[locale]/contact/contact-chat.css';
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Link, usePathname, useRouter } from '@/i18n/navigation';
import { useQuote } from '@/components/quote/QuoteProvider';
import { CHAT_PANEL_OPENED_EVENT, isPublishedProductSlug, resolveChatProductSlug, sanitizeChatSourcePath } from '@/lib/client/chat';
import { IdSchema } from '@/lib/contracts/common';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import ChatContainer, { type PersistedChatThreadState } from './ChatContainer';

const THREAD_KEY = 'pj-chat-conversation';

type Topic = { productSlug?: string; quoteProducts?: string; fromQuote?: boolean };
type ChatControls = {
  available: boolean | null;
  expanded: boolean;
  panelId: string;
  show: (button: HTMLButtonElement, fromQuote: boolean) => void;
};
const Controls = createContext<ChatControls | null>(null);

export function ChatButton({ children, className, fromQuote = false, onOpen, returnFocus, testId, fallback = '/contact' }: {
  children: ReactNode;
  className: string;
  fromQuote?: boolean;
  onOpen?: () => void;
  returnFocus?: RefObject<HTMLButtonElement | null>;
  testId?: string;
  fallback?: string;
}) {
  const chat = useContext(Controls);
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
  const [available, setAvailable] = useState<boolean | null>(null);
  const [open, setOpen] = useState(false);
  const [focusRequest, setFocusRequest] = useState(0);
  const [resumeId, setResumeId] = useState<string | null>(null);
  const [unread, setUnread] = useState(false);
  const [topic, setTopic] = useState<Topic>({});
  const expanded = open && !drawerOpen && available === true;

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
    try {
      const id = IdSchema.safeParse(window.localStorage.getItem(THREAD_KEY));
      if (id.success) {
        storedIdRef.current = id.data;
        setResumeId(id.data);
      }
    } catch { /* History is optional when browser storage is unavailable. */ }
  }, [available]);

  const onThreadChange = useCallback((thread: PersistedChatThreadState | null) => {
    const id = thread?.conversation.id ?? null;
    setUnread(thread?.messages.some((message) => message.sender === 'OPERATOR' && message.seq > (thread.lastReadSeq ?? 0)) ?? false);
    const previous = storedIdRef.current;
    if (id === previous) return;
    storedIdRef.current = id;
    if (!id) setResumeId(null);
    try {
      if (id) window.localStorage.setItem(THREAD_KEY, id);
      else if (window.localStorage.getItem(THREAD_KEY) === previous) window.localStorage.removeItem(THREAD_KEY);
    } catch { /* Reading history still requires the server-issued cookie. */ }
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    const button = returnFocusRef.current;
    if (button === launcher.current || !button?.isConnected) {
      requestAnimationFrame(() => launcher.current?.focus({ preventScroll: true }));
    }
  }, []);
  useEffect(() => {
    const onPanelOpened = (event: Event) => {
      if ((event as CustomEvent).detail === 'product') setOpen(false);
    };
    window.addEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    return () => window.removeEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
  }, []);

  function openPanel(button: HTMLButtonElement) {
    window.dispatchEvent(new CustomEvent(CHAT_PANEL_OPENED_EVENT, { detail: 'floating' }));
    returnFocusRef.current = button;
    setOpen(true);
    setFocusRequest((request) => request + 1);
  }

  function show(button: HTMLButtonElement, fromQuote: boolean) {
    const contact = pathname === PUBLIC_ROUTES.contact.path;
    const query = fromQuote ? '?from=quote' : contact ? window.location.search : '';
    const slugs = items.map((item) => item.slug);
    const productSlug = resolveChatProductSlug(query, slugs);
    const useList = new URLSearchParams(query).get('from') === 'quote';
    const quoteProducts = useList && slugs.length > 1
      ? slugs.filter(isPublishedProductSlug).map((slug) => names.has(slug) ? names(slug) : slug).join(', ')
      : undefined;
    if (productSlug !== topic.productSlug) setResumeId(storedIdRef.current);
    setTopic({ productSlug, quoteProducts, fromQuote: useList });
    openPanel(button);
  }

  const slug = topic.productSlug;
  return (
    <Controls.Provider value={{ available, expanded, panelId, show }}>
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
      {available && (open || focusRequest > 0 || resumeId) && (
        <ChatContainer key={slug ?? ''} panelId={panelId} locale={locale}
          productSlug={slug} productName={slug && names.has(slug) ? names(slug) : undefined}
          quoteProducts={topic.quoteProducts} sourcePath={sanitizeChatSourcePath(locale, pathname)}
          persistedThread={null} onThreadChange={onThreadChange} entryButtonRef={returnFocusRef}
          onClose={close} visible={expanded} deferSession focusRequest={focusRequest} resumeConversationId={resumeId}
          onInquiryFallback={pathname === PUBLIC_ROUTES.contact.path ? undefined : () =>
            router.push(topic.fromQuote ? '/contact?from=quote#contact-email' : '/contact#contact-email')}
        />
      )}
    </Controls.Provider>
  );
}

export default function ContactChatEntry({ available }: { available: boolean }) {
  const t = useTranslations('Chat');
  if (!available) return <p role="status" data-testid="contact-chat-unavailable">{t('deploymentUnavailable')}</p>;
  return <ChatButton className="btn sm" testId="contact-human-chat">{t('entryButton')}</ChatButton>;
}
