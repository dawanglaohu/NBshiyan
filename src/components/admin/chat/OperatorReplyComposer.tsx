'use client';

import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { ChatMessageRequest } from '@/lib/contracts/chat';
import type { ClientApiFailure } from '@/lib/client/api';
import { randomChatUuid, sendOperatorChatReply, validateVisitorComposer, type ChatFieldErrorCode } from '@/lib/client/chat';

const BODY_ERRORS: Partial<Record<ChatFieldErrorCode, string>> = {
  body_required: 'Enter a reply.',
  body_too_long: 'Use 4,000 characters or fewer.',
  body_html_disallowed: 'Enter a plain-text reply.',
  body_invalid: 'The reply contains unsupported characters.',
};

type Props = {
  id: string;
  disabled: boolean;
  onSaved: () => void;
  onFailure: (failure: ClientApiFailure) => void;
};

export default function OperatorReplyComposer({ id, disabled, onSaved, onFailure }: Props) {
  const inputId = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const request = useRef<AbortController | null>(null);
  const pending = useRef<ChatMessageRequest | null>(null);
  const retryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [bodyText, setBodyText] = useState('');
  const [sending, setSending] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [fieldError, setFieldError] = useState('');
  const [feedback, setFeedback] = useState('');

  useEffect(() => () => {
    request.current?.abort();
    clearTimeout(retryTimer.current);
  }, []);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled || waiting || request.current) return;
    const validated = validateVisitorComposer({ bodyText, includeEmail: false });
    if (!validated.valid) {
      setFeedback('');
      setFieldError(BODY_ERRORS[validated.errors.bodyText ?? 'body_invalid'] ?? 'Check the reply text.');
      input.current?.focus();
      return;
    }

    // A retry of the same draft must replay the identical request.
    const payload = pending.current?.bodyText === validated.bodyText ? pending.current : {
      clientMessageId: randomChatUuid(),
      bodyText: validated.bodyText,
    };
    pending.current = payload;
    const controller = new AbortController();
    request.current = controller;
    setSending(true);
    setFieldError('');
    setFeedback('');
    const result = await sendOperatorChatReply(id, payload, controller.signal);
    if (controller.signal.aborted) return;
    request.current = null;
    setSending(false);
    if (result.ok) {
      pending.current = null;
      setBodyText('');
      setFeedback('Reply saved.');
      onSaved();
      return;
    }
    if (result.status === 429 && result.retryAfterMs) {
      setWaiting(true);
      retryTimer.current = setTimeout(() => setWaiting(false), result.retryAfterMs);
    }
    if (result.fieldErrors?.bodyText) {
      setFieldError(result.fieldErrors.bodyText);
      input.current?.focus();
    }
    setFeedback(result.text);
    onFailure(result);
  }

  return (
    <form className="operator-chat-panel operator-chat-composer" onSubmit={send}>
      <label htmlFor={inputId}>Reply message</label>
      <textarea
        id={inputId}
        ref={input}
        value={bodyText}
        rows={3}
        readOnly={sending}
        aria-invalid={Boolean(fieldError)}
        aria-describedby={`${inputId}-field ${inputId}-feedback`}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          if (!event.repeat && !disabled && !sending && !waiting) event.currentTarget.form?.requestSubmit();
        }}
        onChange={(event) => {
          setBodyText(event.target.value);
          setFieldError('');
          setFeedback('');
        }}
      />
      <p id={`${inputId}-field`} className="operator-chat-error" role="status">{fieldError}</p>
      <button
        className="operator-chat-primary"
        type="submit"
        data-testid="operator-chat-send"
        disabled={disabled || sending || waiting}
        aria-busy={sending}
      >
        {sending ? 'Sending…' : 'Send reply'}
      </button>
      <p id={`${inputId}-feedback`} role="status">{feedback}</p>
    </form>
  );
}
