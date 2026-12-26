'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import type { AdminChatSyncDTO, ChatNotificationSummaryDTO, ChatStatusDTO } from '@/lib/contracts/chat';
import type { ClientApiFailure, ClientApiResult } from '@/lib/client/api';
import {
  classifyChatFailureTerminal,
  fetchAdminChatSyncPage,
  fetchAdminChatUpdates,
  markAdminChatRead,
  mergeChatAuthors,
  mergeChatMessages,
  selectMaxVisibleContiguousSeq,
  type ChatTerminalReason,
} from '@/lib/client/chat';
import { CHAT_POLL_INTERVAL_MS, createChatPoller } from '@/lib/client/chat-poller';
import { INQUIRY_INBOX } from '@/lib/navigation/routes';
import CloseConversation from './CloseConversation';
import { formatChatTime, useOperatorInbox } from './InboxContainer';
import OperatorReplyComposer from './OperatorReplyComposer';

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
        <Link className="operator-chat-button" href={INQUIRY_INBOX} prefetch={false}>Back to inbox</Link>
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
  const [rechecking, setRechecking] = useState(false);
  const listRef = useRef<HTMLOListElement>(null);
  const sampleRef = useRef<() => void>(null);
  const refreshRef = useRef<(fromWrite?: boolean) => void>(null);
  const stopRef = useRef<(reason: ChatTerminalReason) => void>(null);

  useEffect(() => {
    let afterSeq = 0;
    let confirmed = 0;
    let pending = 0;
    let readRequest: AbortController | null = null;
    let retryOnPoll = false;
    let stopped = false;
    let frame = 0;
    const seen = new Set<number>();
    const pendingNotifications = new Map<string, number>();
    let notificationCursor = 0;
    let nextNotificationCheck = 0;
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

    async function fetchUpdates(cursor: number, signal: AbortSignal): Promise<ClientApiResult<{
      update: AdminChatSyncDTO;
      notificationPage?: AdminChatSyncDTO;
    }>> {
      const result = await fetchAdminChatUpdates(id, cursor, signal);
      if (!result.ok) return result;
      const update = result.data;
      const now = performance.now();
      if (update.hasMore || pendingNotifications.size === 0 || now < nextNotificationCheck) {
        return { ...result, data: { update } };
      }

      // Leave room in the shared sync quota for inbox and message requests.
      nextNotificationCheck = now + 2 * CHAT_POLL_INTERVAL_MS;
      // Notification state can change while the message and version cursors stay put.
      const pendingSeqs = [...pendingNotifications.values()];
      const firstSeq = pendingSeqs.find((seq) => seq > notificationCursor) ?? pendingSeqs[0];
      const page = await fetchAdminChatSyncPage(id, {
        afterSeq: firstSeq - 1, limit: Math.min(50, cursor - firstSeq + 1),
      }, signal);
      if (!page.ok) {
        return classifyChatFailureTerminal(page, { audience: 'admin' }) ? page : { ...result, data: { update } };
      }
      return { ...result, data: { update, notificationPage: page.data } };
    }

    const poller = createChatPoller({
      audience: 'admin',
      getTarget: () => ({ conversationId: id, afterSeq }),
      fetchUpdates: (target, signal) => fetchUpdates(target.afterSeq, signal),
      onUpdates: ({ update, notificationPage }) => {
        afterSeq = update.nextAfterSeq;
        const latest = notificationPage ?? update;
        confirmRead(latest.read.lastReadSeq);
        retryOnPoll = false;
        setFailed(false);
        setRechecking(false);
        const notices = [...update.notifications, ...notificationPage?.notifications ?? []];
        const newMessageSeqs = new Map(update.messages.map(({ id: messageId, seq }) => [messageId, seq]));
        for (const { messageId, status } of notices) {
          const seq = newMessageSeqs.get(messageId);
          if (status === 'QUEUED' || status === 'SENDING' || status === 'UNKNOWN') {
            if (seq !== undefined) pendingNotifications.set(messageId, seq);
          } else {
            pendingNotifications.delete(messageId);
          }
        }
        if (notificationPage) notificationCursor = notificationPage.nextAfterSeq;
        setData((previous) => {
          const conversation = previous && previous.conversation.version > latest.conversation.version
            ? previous.conversation : latest.conversation;
          const notifications = new Map(previous?.notifications.map((notice) => [notice.messageId, notice]));
          let changed = false;
          for (const notice of notices) {
            if (notifications.get(notice.messageId)?.status === notice.status) continue;
            notifications.set(notice.messageId, notice);
            changed = true;
          }
          if (previous && !changed && update.messages.length === 0 &&
              previous.conversation.version === conversation.version) return previous;
          return {
            ...update,
            conversation,
            messages: mergeChatMessages(previous?.messages ?? [], update.messages),
            authors: mergeChatAuthors(previous?.authors ?? [], update.authors),
            notifications: [...notifications.values()],
          };
        });
        sample();
      },
      onError: () => setFailed(true),
      onTerminal: stop,
    });
    function refresh(fromWrite = false) {
      // Invalidate any GET issued before an ambiguous or conflicting write.
      if (fromWrite) poller.reset();
      if (document.visibilityState === 'visible') void poller.refreshNow();
    }

    sampleRef.current = sample;
    refreshRef.current = refresh;
    stopRef.current = stop;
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
      stopRef.current = null;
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

  function refreshAfterWrite() {
    refreshInbox();
    refreshRef.current?.();
  }

  function applyClosure(status: ChatStatusDTO) {
    setData((current) => current && current.conversation.version < status.version
      ? { ...current, conversation: { ...current.conversation, ...status } } : current);
    refreshAfterWrite();
  }

  function handleWriteFailure(failure: ClientApiFailure, closing: boolean) {
    const reason = classifyChatFailureTerminal(failure, { audience: 'admin' });
    if (reason && reason !== 'closed') {
      stopRef.current?.(reason);
      return;
    }
    if (reason === 'closed' || (closing && (failure.code === 'version_conflict' ||
        failure.action === 'unconfirmed' || (failure.status ?? 0) >= 500))) {
      setRechecking(true);
      refreshRef.current?.(true);
    }
  }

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
                  <li className="operator-chat-panel" key={message.id} data-chat-seq={message.seq} data-sender={message.sender}>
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
          {data.conversation.status === 'OPEN' && (
            <OperatorReplyComposer
              id={id}
              disabled={rechecking}
              onSaved={refreshAfterWrite}
              onFailure={(failure) => handleWriteFailure(failure, false)}
            />
          )}
          <CloseConversation
            id={id}
            version={data.conversation.version}
            open={data.conversation.status === 'OPEN'}
            rechecking={rechecking}
            onClosed={applyClosure}
            onFailure={(failure) => handleWriteFailure(failure, true)}
          />
        </>
      )}
    </>
  );
}
