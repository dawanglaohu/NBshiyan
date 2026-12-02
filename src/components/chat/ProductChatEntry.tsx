'use client';

import dynamic from 'next/dynamic';
import { useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocale, useTranslations } from 'next-intl';
import { Button } from '@/components/ui/Button';
import { usePathname, useRouter } from '@/i18n/navigation';
import { sanitizeChatSourcePath } from '@/lib/client/chat';
import { PUBLIC_ROUTES } from '@/lib/navigation/routes';
import type { ChatDraft, PersistedChatThreadState } from './ChatContainer';

const ChatContainer = dynamic(() => import('./ChatContainer'), { ssr: false });

type ProductChatEntryProps = {
  slug: string;
  name: string;
  open: boolean;
  onOpenChange: (slug: string | null) => void;
};

export default function ProductChatEntry({ slug, name, open, onOpenChange }: ProductChatEntryProps) {
  const t = useTranslations('Chat');
  const locale = useLocale() === 'ru' ? 'ru' : 'en';
  const pathname = usePathname();
  const router = useRouter();
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const draftRef = useRef<ChatDraft | null>(null);
  const [thread, setThread] = useState<PersistedChatThreadState | null>(null);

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
        onClick={() => onOpenChange(open ? null : slug)}
      >
        {t('entryButton')}<span className="sr-only"> · {name}</span>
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
          onInquiryFallback={() => router.push({ pathname: PUBLIC_ROUTES.contact.path, query: { product: slug } })}
          entryButtonRef={buttonRef}
        />,
        document.body,
      )}
    </>
  );
}
