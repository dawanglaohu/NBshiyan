'use client';

import dynamic from 'next/dynamic';
import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocale, useTranslations } from 'next-intl';
import { Button } from '@/components/ui/Button';
import { usePathname, useRouter } from '@/i18n/navigation';
import { CHAT_PANEL_OPENED_EVENT, sanitizeChatSourcePath } from '@/lib/client/chat';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import type { ChatDraft, PersistedChatThreadState } from './ChatContainer';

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
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const draftRef = useRef<ChatDraft | null>(null);
  const [thread, setThread] = useState<PersistedChatThreadState | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPanelOpened = (event: Event) => {
      if ((event as CustomEvent).detail === 'floating') onOpenChange(null);
    };
    window.addEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
    return () => window.removeEventListener(CHAT_PANEL_OPENED_EVENT, onPanelOpened);
  }, [onOpenChange, open]);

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
          draftRef={draftRef}
          onThreadChange={setThread}
          onClose={() => onOpenChange(null)}
          onInquiryFallback={() => router.push(PUBLIC_ROUTES.contact.path + '?product=' + encodeURIComponent(slug) + '&email=1#contact-email')}
          entryButtonRef={buttonRef}
        />,
        document.body,
      )}
    </>
  );
}
