'use client';

import Link from 'next/link';
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import type { ChatSummaryPageDTO, ChatSummaryQuery } from '@/lib/contracts/chat';
import { createChatPoller, type ChatPoller } from '@/lib/client/chat-poller';
import { fetchAdminChatInbox } from '@/lib/client/chat';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';

type InboxFilters = Pick<ChatSummaryQuery, 'status' | 'unreadOnly'>;
type InboxSelection = { filters: InboxFilters; cursors: string[] };
type InboxView = { query: string; data: ChatSummaryPageDTO | null; failed: boolean };

const FIRST_PAGE: InboxSelection = { filters: { unreadOnly: false }, cursors: [] };

const OperatorInboxContext = createContext<{
  allowed: boolean;
  unread: number | null;
  selection: InboxSelection;
  setSelection: (selection: InboxSelection) => void;
  page: ChatSummaryPageDTO | null;
  failed: boolean;
  refresh: () => void;
  deny: () => void;
} | null>(null);

export function OperatorInboxProvider({ enabled, showPage, children }: {
  enabled: boolean;
  showPage: boolean;
  children: ReactNode;
}) {
  const [denied, setDenied] = useState(false);
  const [unread, setUnread] = useState<number | null>(null);
  const [selection, setSelection] = useState(FIRST_PAGE);
  const [view, setView] = useState<InboxView | null>(null);
  const pollerRef = useRef<ChatPoller | null>(null);
  const allowed = enabled && !denied;
  const { status, unreadOnly } = showPage ? selection.filters : FIRST_PAGE.filters;
  const cursor = showPage ? selection.cursors.at(-1) : undefined;
  const limit = showPage ? 25 : 1;
  const query = JSON.stringify([limit, status, unreadOnly, cursor]);

  const deny = useCallback(() => {
    pollerRef.current?.stop();
    setDenied(true);
    setUnread(null);
    setView(null);
  }, []);

  const refresh = useCallback(() => {
    if (document.visibilityState === 'visible') void pollerRef.current?.refreshNow();
  }, []);

  useEffect(() => {
    if (!allowed) return;
    const poller = createChatPoller({
      audience: 'admin',
      getTarget: () => ({ conversationId: query, afterSeq: 0 }),
      fetchUpdates: (_, signal) => fetchAdminChatInbox({ status, unreadOnly, cursor, limit }, signal),
      onUpdates: (data) => {
        setUnread(data.unreadTotal);
        setView({ query, data, failed: false });
      },
      onError: () => setView((previous) => ({ query, data: previous?.query === query ? previous.data : null, failed: true })),
      onTerminal: (reason) => {
        if (reason === 'expired' || reason === 'forbidden') deny();
        else setView({ query, data: null, failed: true });
      },
    });
    pollerRef.current = poller;
    poller.start();
    refresh();
    return () => {
      pollerRef.current = null;
      poller.dispose();
    };
  }, [allowed, cursor, deny, limit, query, refresh, status, unreadOnly]);

  const current = allowed && view?.query === query ? view : null;
  return (
    <OperatorInboxContext.Provider value={{
      allowed, unread: allowed ? unread : null, selection, setSelection,
      page: current?.data ?? null, failed: current?.failed ?? false, refresh, deny,
    }}>
      {children}
    </OperatorInboxContext.Provider>
  );
}

export function useOperatorInbox() {
  const inbox = useContext(OperatorInboxContext);
  if (!inbox) throw new Error('OperatorInboxProvider is missing');
  return inbox;
}

function unreadMessageLabel(count: number) {
  return `${count} unread ${count === 1 ? 'message' : 'messages'}`;
}

export function OperatorInboxLink({ active }: { active: boolean }) {
  const { allowed, unread } = useOperatorInbox();
  if (!allowed) return null;
  return (
    <Link href={ADMIN_ROUTES.chat.path} prefetch={false} data-testid={ADMIN_ROUTES.chat.entryId}
      aria-current={active ? 'page' : undefined} lang="en">
      Human conversations
      {unread !== null && unread > 0 && <span className="count operator-chat-nav-count" data-testid="admin-chat-unread"
        aria-label={unreadMessageLabel(unread)}>{unread}</span>}
    </Link>
  );
}

export default function InboxContainer({ selectedId }: { selectedId?: string }) {
  const { allowed, unread, selection, setSelection, page, failed, refresh } = useOperatorInbox();
  const { filters, cursors } = selection;

  function changeFilters(next: InboxFilters) {
    setSelection({ filters: next, cursors: [] });
  }

  return (
    <section className="operator-chat" aria-labelledby="chat-inbox-title" lang="en">
      <header className="operator-chat-heading">
        <h1 id="chat-inbox-title">Human conversations</h1>
        {unread !== null && <p>{unreadMessageLabel(unread)}</p>}
      </header>
      {!allowed ? <p className="operator-chat-panel" role="status">Conversation access is unavailable.</p> : (
        <>
          <div className="operator-chat-filters" role="group" aria-label="Conversation filters">
            <div className="operator-chat-filter">
              <label htmlFor="chat-filter-status">Status</label>
              <select id="chat-filter-status" value={filters.status ?? ''} onChange={(event) => {
                const status = event.target.value;
                changeFilters({ ...filters, status: status === 'OPEN' || status === 'CLOSED' ? status : undefined });
              }}>
                <option value="">All statuses</option>
                <option value="OPEN">Open</option>
                <option value="CLOSED">Closed</option>
              </select>
            </div>
            <div className="operator-chat-filter">
              <label htmlFor="chat-filter-read">Read state</label>
              <select id="chat-filter-read" value={String(filters.unreadOnly)}
                onChange={(event) => changeFilters({ ...filters, unreadOnly: event.target.value === 'true' })}>
                <option value="false">All conversations</option>
                <option value="true">Unread only</option>
              </select>
            </div>
          </div>
          {failed && <div className="operator-chat-panel operator-chat-feedback">
            <p role="status">Could not load conversations. {page && 'Showing the last loaded page.'}</p>
            <button type="button" onClick={refresh}>Retry</button>
          </div>}
          {!page && !failed && <p className="operator-chat-panel" role="status">Loading conversations…</p>}
          {page && (page.items.length === 0 ? (
            <p className="operator-chat-panel" role="status">No conversations match these filters.</p>
          ) : (
            <ul className="operator-chat-list">
              {page.items.map((item) => (
                <li key={item.id}>
                  <Link href={ADMIN_ROUTES.chat.path + '/' + encodeURIComponent(item.id)} prefetch={false}
                    data-testid={'chat-thread-link-' + item.id} aria-current={item.id === selectedId ? 'page' : undefined}>
                    <span className="operator-chat-identity">
                      <strong>{item.email ?? item.productSlug ?? item.sourcePath ?? 'Visitor'}</strong>
                      <span>{item.id}</span>
                    </span>
                    <span>{item.status === 'OPEN' ? 'Open' : 'Closed'}</span>
                    <span className={item.lastSeq > item.lastReadSeq ? 'operator-chat-unread' : undefined}>
                      {unreadMessageLabel(item.lastSeq - item.lastReadSeq)}
                    </span>
                    <time dateTime={item.lastActivityAt}>{formatChatTime(item.lastActivityAt)}</time>
                  </Link>
                </li>
              ))}
            </ul>
          ))}
          {(cursors.length > 0 || page?.hasMore) && (
            <nav className="operator-chat-pagination" aria-label="Conversation pages">
              <button type="button" disabled={cursors.length === 0}
                onClick={() => setSelection({ filters, cursors: cursors.slice(0, -1) })}>Previous</button>
              <span>Page {cursors.length + 1}</span>
              <button type="button" disabled={!page?.nextCursor} onClick={() => {
                if (page?.nextCursor) setSelection({ filters, cursors: [...cursors, page.nextCursor] });
              }}>Next</button>
            </nav>
          )}
        </>
      )}
    </section>
  );
}

const chatDateTime = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' });

export function formatChatTime(iso: string) {
  return chatDateTime.format(new Date(iso)) + ' UTC';
}
