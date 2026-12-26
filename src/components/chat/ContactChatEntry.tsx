'use client';

import '@/app/[locale]/contact/contact-chat.css';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { useQuote } from '@/components/quote/QuoteProvider';
import { usePathname, useRouter } from '@/i18n/navigation';
import { CHAT_PANEL_OPENED_EVENT, isPublishedProductSlug, resolveChatProductSlug, sanitizeChatSourcePath } from '@/lib/client/chat';
import { IdSchema } from '@/lib/contracts/common';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import ChatContainer, { type PersistedChatThreadState } from './ChatContainer';

const THREAD_KEY = 'pj-chat-conversation';

export function FloatingChatEntry() {
  const pathname = usePathname();
  const [available, setAvailable] = useState(false);

  useEffect(() => {
    if (pathname === PUBLIC_ROUTES.contact.path) return;
    const controller = new AbortController();
    fetch('/site/chat-availability.txt', { signal: controller.signal, cache: 'no-store' })
      .then(async (response) => {
        const enabled = response.ok && (await response.text()).trim() === '1';
        if (!controller.signal.aborted) setAvailable(enabled);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [pathname]);

  return pathname !== PUBLIC_ROUTES.contact.path && available ? <ContactChatEntry available floating /> : null;
}

type ContactChatProps = {
  available: boolean;
  floating?: boolean;
  product?: string;
  fromQuote?: boolean;
};

export default function ContactChatEntry({ product, fromQuote, ...props }: ContactChatProps) {
  const { items, loaded } = useQuote();
  const names = useTranslations('Products.names');
  if (fromQuote && !loaded) return null;
  const slugs = items.map((item) => item.slug);
  const search = fromQuote ? '?from=quote' : product ? '?product=' + encodeURIComponent(product) : '';
  const productSlug = resolveChatProductSlug(search, slugs);
  const productName = productSlug && names.has(productSlug) ? names(productSlug) : undefined;
  const quoteProducts = fromQuote && slugs.length > 1
    ? slugs.filter(isPublishedProductSlug).map((slug) => names.has(slug) ? names(slug) : slug)
    : [];

  return <ContactChat key={search} {...props} productSlug={productSlug} productName={productName}
    quoteProducts={quoteProducts.join(', ')} />;
}

function ContactChat({ available, floating = false, productSlug, productName, quoteProducts }: {
  available: boolean;
  floating?: boolean;
  productSlug?: string;
  productName?: string;
  quoteProducts: string;
}) {
  const t = useTranslations('Chat');
  const locale = useLocale() === 'ru' ? 'ru' : 'en';
  const pathname = usePathname();
  const router = useRouter();
  const panelId = useId();
  const returnFocusRef = useRef<HTMLButtonElement | null>(null);
  const storedIdRef = useRef<string | null>(null);

  const [open, setOpen] = useState(!floating);
  const [focusRequest, setFocusRequest] = useState(0);
  const [resumeId, setResumeId] = useState<string | null>(null);
  const [unread, setUnread] = useState(false);

  useEffect(() => {
    if (!available) return;
    try {
      const id = IdSchema.safeParse(window.localStorage.getItem(THREAD_KEY));
      if (id.success) {
        storedIdRef.current = id.data;
        setResumeId(id.data);
      }
    } catch { /* The current page still works if browser storage is blocked. */ }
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

  const close = useCallback(() => setOpen(false), []);
  useEffect(() => {
    if (!floating) return;
    const onPanelOpened = (event: Event) => {
      if ((event as CustomEvent).detail === 'product') close();
    };
    window.addEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    return () => window.removeEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
  }, [close, floating]);

  function openChat(button: HTMLButtonElement) {
    if (floating) window.dispatchEvent(new CustomEvent(CHAT_PANEL_OPENED_EVENT, { detail: 'floating' }));
    returnFocusRef.current = button;
    setOpen(true);
    setFocusRequest((request) => request + 1);
  }

  if (!available) return <p role="status" data-testid="contact-chat-unavailable">{t('deploymentUnavailable')}</p>;

  return (
    <div className={floating ? undefined : 'pj-contact-chat'}>
      <button type="button" id="floating-human-contact" className="pj-chat-launcher"
        ref={returnFocusRef} data-testid={!floating ? 'contact-human-chat' : undefined}
        aria-label={t(!open && unread ? 'launcherUnread' : !floating && open ? 'entryButton' : 'launcherLabel')}
        aria-controls={open || focusRequest > 0 || resumeId ? panelId : undefined} aria-expanded={open}
        onClick={(event) => openChat(event.currentTarget)}>
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M20.5 11.5a7.5 7.5 0 0 1-7.5 7.5H5.5l1.4-3.4a7.5 7.5 0 1 1 13.6-4.1Z" />
          <path d="M9 11.5h8m-8 3h5" />
        </svg>
        {!open && unread && <span className="pj-chat-unread-dot" data-testid="chat-launcher-unread" />}
      </button>
      {(!floating || open || focusRequest > 0 || resumeId) && (
        <ChatContainer panelId={panelId} locale={locale} productSlug={productSlug} productName={productName} quoteProducts={quoteProducts}
          sourcePath={sanitizeChatSourcePath(locale, pathname)} persistedThread={null}
          onThreadChange={onThreadChange} onClose={close} entryButtonRef={returnFocusRef}
          inline={!floating} visible={open} deferSession focusRequest={focusRequest} resumeConversationId={resumeId}
          onInquiryFallback={floating ? () => router.push('/contact?email=1#contact-email') : undefined}
        />
      )}
    </div>
  );
}
