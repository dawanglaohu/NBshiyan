'use client';

import dynamic from 'next/dynamic';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocale, useTranslations } from 'next-intl';
import { Button } from '@/components/ui/Button';
import { usePathname, useRouter } from '@/i18n/navigation';
import { CHAT_PANEL_OPENED_EVENT, sanitizeChatSourcePath } from '@/lib/client/chat';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import type { ChatDraft, PersistedChatThreadState } from './ChatContainer';
import { useChatControls } from './chat-context';
import {
  dispatchChatThreadSync,
  readStoredConversationId,
  writeStoredConversationId,
} from './chat-storage';

const ChatContainer = dynamic(() => import('./ChatContainer'), { ssr: false });

type ProductChatEntryProps = {
  available: boolean;
  slug: string;
  name: string;
  open: boolean;
  onOpenChange: (slug: string | null) => void;
};

export default function ProductChatEntry({ available, slug, name, open, onOpenChange }: ProductChatEntryProps) {
  const t = useTranslations('Chat');
  const nav = useTranslations('Nav');
  const locale = useLocale() === 'ru' ? 'ru' : 'en';
  const pathname = usePathname();
  const router = useRouter();
  const chatControls = useChatControls();
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const draftRef = useRef<ChatDraft | null>(null);
  const storedIdRef = useRef<string | null>(null);
  const [thread, setThread] = useState<PersistedChatThreadState | null>(null);
  const [resumeId, setResumeId] = useState<string | null>(null);

  const setProductPanelOpen = chatControls?.setProductPanelOpen;
  useEffect(() => {
    if (!open) return;
    setProductPanelOpen?.(true);
    const onPanelOpened = (event: Event) => {
      if ((event as CustomEvent).detail === 'floating') onOpenChange(null);
    };
    window.addEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    return () => {
      setProductPanelOpen?.(false);
      window.removeEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    };
  }, [onOpenChange, open, setProductPanelOpen]);

  useEffect(() => {
    if (!open) return;
    const sharedId = chatControls?.storedConversationId ?? readStoredConversationId();
    if (sharedId !== storedIdRef.current) {
      storedIdRef.current = sharedId;
      setResumeId(sharedId);
    }
  }, [chatControls?.storedConversationId, open]);

  const handleThreadChange = useCallback((next: PersistedChatThreadState | null) => {
    setThread(next);
    const id = next?.conversation.id ?? null;
    const unread = next?.messages.some((message) => message.sender === 'OPERATOR' && message.seq > (next.lastReadSeq ?? 0)) ?? false;
    const previous = storedIdRef.current;
    if (id !== previous) {
      storedIdRef.current = id;
      setResumeId(id);
      writeStoredConversationId(id, previous);
    }
    dispatchChatThreadSync({ source: 'product', conversationId: id, unread });
  }, []);

  if (!available) {
    return <p role="status" data-testid="chat-product-unavailable" data-slug={slug}>{t('deploymentUnavailable')}</p>;
  }

  return (
    <>
      <Button
        ref={buttonRef}
        variant="secondary"
        context="public"
        className="pj-chat-entry-button"
        data-testid="chat-product"
        data-slug={slug}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => {
          if (!open) window.dispatchEvent(new CustomEvent(CHAT_PANEL_OPENED_EVENT, { detail: 'product' }));
          onOpenChange(open ? null : slug);
        }}
      >
        {nav('quote')}<span className="sr-only"> · {name}</span>
      </Button>
      {open && createPortal(
        <ChatContainer
          panelId={panelId}
          locale={locale}
          productSlug={slug}
          productName={name}
          sourcePath={sanitizeChatSourcePath(locale, pathname)}
          persistedThread={thread}
          resumeConversationId={resumeId}
          draftRef={draftRef}
          onThreadChange={handleThreadChange}
          onClose={() => onOpenChange(null)}
          onInquiryFallback={() => router.push(PUBLIC_ROUTES.contact.path + '?product=' + encodeURIComponent(slug) + '&email=1#contact-email')}
          entryButtonRef={buttonRef}
        />,
        document.body,
      )}
    </>
  );
}
