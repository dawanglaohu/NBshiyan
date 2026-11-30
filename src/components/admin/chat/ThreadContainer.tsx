'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import type { AdminChatSyncDTO, ChatNotificationSummaryDTO } from '@/lib/contracts/chat';
import {
  classifyChatFailureTerminal,
  fetchAdminChatUpdates,
  markAdminChatRead,
  mergeChatAuthors,
  mergeChatMessages,
  selectMaxVisibleContiguousSeq,
  type ChatTerminalReason,
} from '@/lib/client/chat';
import { createChatPoller } from '@/lib/client/chat-poller';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { formatChatTime, useOperatorInbox } from './InboxContainer';

const NOTIFICATION_STATUS: Record<ChatNotificationSummaryDTO['status'], string> = {
  QUEUED: 'Queued',
  SENDING: 'Sending',
  SENT: 'Sent',
  FAILED: 'Failed',
  UNKNOWN: 'Unknown',
  DISABLED: 'Disabled',
};

export default function ThreadContainer({ id }: { id: string }) {
  const { allowed, deny, refresh } = useOperatorInbox();
  return (
    <section className="operator-chat" aria-labelledby="chat-thread-title" lang="en">
      <header className="operator-chat-heading">
        <h1 id="chat-thread-title">Conversation</h1>
        <Link className="operator-chat-button" href={ADMIN_ROUTES.chat.path} prefetch={false}>Back to inbox</Link>
      </header>
      {allowed ? <ThreadMessages key={id} id={id} deny={deny} refreshInbox={refresh} />
        : <p className="operator-chat-panel" role="status">Conversation access is unavailable.</p>}
    </section>
  );
}

function ThreadMessages({ id, deny, refreshInbox }: { id: string; deny: () => void; refreshInbox: () => void }) {
  const [data, setData] = useState<AdminChatSyncDTO | null>(null);
  const [failed, setFailed] = useState(false);
  const [readFailed, setReadFailed] = useState(false);
  const [terminal, setTerminal] = useState(false);
  const listRef = useRef<HTMLOListElement>(null);
  const sampleRef = useRef<() => void>(null);
  const refreshRef = useRef<() => void>(null);

  useEffect(() => {
    let afterSeq = 0;
    let confirmed = 0;
    let pending = 0;
    let readRequest: AbortController | null = null;
    let retryOnPoll = false;
    let stopped = false;
    let frame = 0;
    const seen = new Set<number>();
    const shell = document.querySelector<HTMLElement>('.adm');
    const topBar = shell?.querySelector<HTMLElement>('.adm-top');
    const drawer = shell?.querySelector<HTMLElement>('.adm-side');

    function stop(reason: ChatTerminalReason) {
      stopped = true;
      readRequest?.abort();
      poller.markTerminal(reason);
      setData(null);
      setTerminal(true);
      if (reason === 'expired' || reason === 'forbidden') deny();
    }

    function collectVisible() {
      frame = 0;
      if (stopped || document.visibilityState !== 'visible' || !listRef.current || shell?.dataset.nav === 'open') return;
      const toolbar = topBar?.getBoundingClientRect();
      // The drawer can still overlap the thread during its closing transition.
      if (toolbar?.height && drawer && getComputedStyle(drawer).visibility === 'visible' &&
          drawer.getBoundingClientRect().right > 0) return;

      const root = document.documentElement;
      const viewportTop = window.visualViewport?.offsetTop ?? 0;
      const top = Math.max(viewportTop, toolbar?.bottom ?? 0);
      const bottom = Math.min(root.clientHeight, viewportTop + (window.visualViewport?.height ?? root.clientHeight));
      for (const node of listRef.current.querySelectorAll<HTMLElement>('[data-chat-seq]')) {
        const seq = Number(node.dataset.chatSeq);
        if (seq <= confirmed || seen.has(seq)) continue;
        const body = node.querySelector('.operator-chat-body');
        if (!body) continue;
        const { top: bodyTop, bottom: bodyBottom } = body.getBoundingClientRect();
        if (selectMaxVisibleContiguousSeq({
          contiguousSeq: afterSeq,
          visibilityState: 'visible',
          containerTop: top,
          containerBottom: bottom,
          items: [{ seq, top: bodyTop, bottom: bodyBottom }],
        })) seen.add(seq);
      }

      pending = Math.max(pending, confirmed);
      while (seen.has(pending + 1)) pending++;
      if (pending <= confirmed || readRequest || retryOnPoll) return;

      const target = pending;
      const controller = new AbortController();
      readRequest = controller;
      void markAdminChatRead(id, target, controller.signal).then((result) => {
        if (readRequest !== controller || controller.signal.aborted || stopped) return;
        readRequest = null;
        if (!result.ok) {
          const reason = classifyChatFailureTerminal(result, { audience: 'admin' });
          if (reason) stop(reason);
          else {
            retryOnPoll = true;
            setReadFailed(true);
          }
          return;
        }
        confirmRead(result.data.lastReadSeq);
        setReadFailed(false);
        refreshInbox();
        sample();
      });
    }

    function confirmRead(seq: number) {
      confirmed = Math.max(confirmed, seq);
      for (const visible of seen) {
        if (visible <= confirmed) seen.delete(visible);
      }
    }

    function sample() {
      if (!stopped && !frame) frame = window.requestAnimationFrame(collectVisible);
    }

    function pauseRead() {
      readRequest?.abort();
      readRequest = null;
      window.cancelAnimationFrame(frame);
      frame = 0;
    }

    function visibilityChanged() {
      if (document.visibilityState === 'hidden') pauseRead();
      else sample();
    }

    const drawerObserver = new MutationObserver(() => {
      if (shell?.dataset.nav === 'open') pauseRead();
      else sample();
    });

    const poller = createChatPoller({
      audience: 'admin',
      getTarget: () => ({ conversationId: id, afterSeq }),
      fetchUpdates: (target, signal) => fetchAdminChatUpdates(id, target.afterSeq, signal),
      onUpdates: (update) => {
        afterSeq = update.nextAfterSeq;
        confirmRead(update.read.lastReadSeq);
        retryOnPoll = false;
        setFailed(false);
        setData((previous) => previous && update.messages.length === 0 &&
          previous.conversation.version === update.conversation.version ? previous : {
          ...update,
          messages: mergeChatMessages(previous?.messages ?? [], update.messages),
          authors: mergeChatAuthors(previous?.authors ?? [], update.authors),
          notifications: [...(previous?.notifications ?? []), ...update.notifications],
        });
        sample();
      },
      onError: () => setFailed(true),
      onTerminal: stop,
    });
    function refresh() {
      if (document.visibilityState === 'visible') void poller.refreshNow();
    }

    sampleRef.current = sample;
    refreshRef.current = refresh;
    if (shell) drawerObserver.observe(shell, { attributes: true, attributeFilter: ['data-nav'] });
    drawer?.addEventListener('transitionend', sample);
    drawer?.addEventListener('transitioncancel', sample);
    document.addEventListener('visibilitychange', visibilityChanged);
    window.addEventListener('scroll', sample, { capture: true, passive: true });
    window.addEventListener('resize', sample);
    window.visualViewport?.addEventListener('resize', sample);
    window.visualViewport?.addEventListener('scroll', sample);
    poller.start();
    refresh();
    return () => {
      stopped = true;
      sampleRef.current = null;
      refreshRef.current = null;
      pauseRead();
      drawerObserver.disconnect();
      drawer?.removeEventListener('transitionend', sample);
      drawer?.removeEventListener('transitioncancel', sample);
      document.removeEventListener('visibilitychange', visibilityChanged);
      window.removeEventListener('scroll', sample, true);
      window.removeEventListener('resize', sample);
      window.visualViewport?.removeEventListener('resize', sample);
      window.visualViewport?.removeEventListener('scroll', sample);
      poller.dispose();
    };
  }, [deny, id, refreshInbox]);

  useEffect(() => { sampleRef.current?.(); }, [data]);

  if (terminal) return <p className="operator-chat-panel" role="status">This conversation is unavailable.</p>;

  const authors = new Map(data?.authors.map(({ messageId, authorRef }) => [messageId, authorRef]));
  const notifications = new Map(data?.notifications.map(({ messageId, status }) => [messageId, status]));
  return (
    <>
      {failed && <div className="operator-chat-panel operator-chat-feedback">
        <p role="status">Could not load messages. {data && 'Showing the last loaded messages.'}</p>
        <button type="button" onClick={() => refreshRef.current?.()}>Retry</button>
      </div>}
      {readFailed && <p className="operator-chat-panel" role="status">Could not update your read position. Retrying on the next sync.</p>}
      {!data && !failed && <p className="operator-chat-panel" role="status">Loading conversation…</p>}
      {data && (
        <>
          <dl className="operator-chat-panel operator-chat-summary">
            <div><dt>Conversation ID</dt><dd>{data.conversation.id}</dd></div>
            <div><dt>Status</dt><dd>{data.conversation.status === 'OPEN' ? 'Open' : 'Closed'}</dd></div>
            {data.conversation.email && <div><dt>Visitor email</dt><dd>{data.conversation.email}</dd></div>}
            {data.conversation.productSlug && <div><dt>Product</dt><dd>{data.conversation.productSlug}</dd></div>}
          </dl>
          {data.messages.length > 0 ? (
            <ol ref={listRef} className="operator-chat-messages" aria-label="Messages">
              {data.messages.map((message) => {
                const author = authors.get(message.id);
                const notice = notifications.get(message.id);
                return (
                  <li className="operator-chat-panel" key={message.id} data-chat-seq={message.seq}>
                    <header>
                      <strong>{message.sender === 'VISITOR' ? 'Visitor' : author ? 'Operator · ' + author : 'Operator'}</strong>
                      <time dateTime={message.createdAt}>{formatChatTime(message.createdAt)}</time>
                    </header>
                    <p className="operator-chat-body">{message.bodyText}</p>
                    {message.sender === 'VISITOR' && (
                      <footer>
                        <span>Message received</span>
                        {notice && <span data-notification={notice}>Email notification: {NOTIFICATION_STATUS[notice]}</span>}
                      </footer>
                    )}
                  </li>
                );
              })}
            </ol>
          ) : <p className="operator-chat-panel" role="status">No messages in this conversation.</p>}
        </>
      )}
    </>
  );
}
