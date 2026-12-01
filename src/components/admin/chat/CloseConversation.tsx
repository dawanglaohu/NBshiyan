'use client';

import { useEffect, useId, useRef, useState } from 'react';
import type { ChatStatusDTO } from '@/lib/contracts/chat';
import type { ClientApiFailure } from '@/lib/client/api';
import { closeOperatorChatConversation } from '@/lib/client/chat';

type Props = {
  id: string;
  version: number;
  open: boolean;
  rechecking: boolean;
  onClosed: (status: ChatStatusDTO) => void;
  onFailure: (failure: ClientApiFailure) => void;
};

export default function CloseConversation({ id, version, open, rechecking, onClosed, onFailure }: Props) {
  const feedbackId = useId();
  const request = useRef<AbortController | null>(null);
  const [closing, setClosing] = useState(false);
  const [failure, setFailure] = useState<ClientApiFailure | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function close() {
    if (!open || rechecking || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setClosing(true);
    setFailure(null);
    const result = await closeOperatorChatConversation(id, version, controller.signal);
    if (controller.signal.aborted) return;
    request.current = null;
    setClosing(false);
    if (result.ok) onClosed(result.data);
    else {
      setFailure(result);
      onFailure(result);
    }
  }

  if (!open && !failure) return null;
  const feedback = failure?.code === 'version_conflict'
    ? rechecking ? 'Conversation changed. Checking the latest status…'
      : open ? 'Conversation changed. Review it before closing again.' : 'The conversation has already been closed.'
    : failure?.text;
  return (
    <div className="operator-chat-panel operator-chat-close">
      {open && <button
        type="button"
        data-testid="operator-chat-close"
        aria-describedby={feedbackId}
        aria-busy={closing}
        disabled={closing || rechecking}
        onClick={() => void close()}
      >
        {closing ? 'Closing…' : 'Close conversation'}
      </button>}
      <p role="status" id={feedbackId}>{feedback}</p>
    </div>
  );
}
