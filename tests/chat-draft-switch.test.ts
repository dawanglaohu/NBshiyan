import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import {
  clearRetainedChatDraft,
  persistChatDraftForConversation,
  resolveComposerDraftOnConversationSwitch,
  restoreChatDraftForConversation,
  type ChatDraftSnapshot,
} from '../src/components/chat/chat-storage';

test('Codex P2 #5081173451: switching from conversation A to B resets unsent ordinary draft instead of leaking A text into B', () => {
  const convA = randomUUID();
  const convB = randomUUID();
  const clientConv = randomUUID();
  const clientMsgA = randomUUID();

  // 1) 访客在悬浮会话 A 中留下一段普通未发送草稿（无 pendingRetry），关闭面板（组件仍挂载）
  const draftInA = persistChatDraftForConversation(null, {
    conversationId: convA,
    email: '',
    bodyText: 'Unsent ordinary draft strictly for conversation A',
    clientConversationId: clientConv,
    clientMessageId: clientMsgA,
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    fallbackRetryError: 'Awaiting confirmation',
  });

  // 2) 另一标签页创建会话 B 写入 localStorage；本页重开悬浮面板，容器从 A 切到 B
  const switchToB = resolveComposerDraftOnConversationSwitch({
    draft: draftInA,
    current: {
      conversationId: convA,
      email: '',
      bodyText: 'Unsent ordinary draft strictly for conversation A',
      clientConversationId: clientConv,
      clientMessageId: clientMsgA,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convB,
    fallbackRetryError: 'Awaiting confirmation',
  });

  assert.equal(switchToB.abortInFlight, false);
  assert.equal(switchToB.updateComposer, true);
  assert.equal(switchToB.composer.bodyText, '');
  assert.equal(switchToB.composer.email, '');
  assert.equal(switchToB.composer.pendingRetry, null);
  assert.equal(switchToB.composer.submitError, null);
  assert.equal(switchToB.composer.resetFieldErrors, true);
  // A 的普通草稿被按原会话归档保留，不污染 B
  assert.equal(
    switchToB.nextDraft?.retainedDrafts?.[convA]?.bodyText,
    'Unsent ordinary draft strictly for conversation A',
  );

  // 3) 用户在 B 中输入 B 自己的普通草稿并持久化
  const clientMsgB = randomUUID();
  const draftInB = persistChatDraftForConversation(switchToB.nextDraft, {
    conversationId: convB,
    email: '',
    bodyText: 'Separate draft for conversation B',
    clientConversationId: clientConv,
    clientMessageId: clientMsgB,
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    fallbackRetryError: 'Awaiting confirmation',
  });

  // 4) 切回会话 A 时无损恢复 A 自己的草稿，且 B 的草稿仍隔离保留在 B 键下
  const switchBackToA = resolveComposerDraftOnConversationSwitch({
    draft: draftInB,
    current: {
      conversationId: convB,
      email: '',
      bodyText: 'Separate draft for conversation B',
      clientConversationId: clientConv,
      clientMessageId: clientMsgB,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convA,
    fallbackRetryError: 'Awaiting confirmation',
  });

  assert.equal(switchBackToA.updateComposer, true);
  assert.equal(switchBackToA.composer.bodyText, 'Unsent ordinary draft strictly for conversation A');
  assert.equal(switchBackToA.composer.clientMessageId, clientMsgA);
  assert.equal(switchBackToA.nextDraft?.retainedDrafts?.[convB]?.bodyText, 'Separate draft for conversation B');
});

test('ordinary draft stays intact within the same conversation and resets when draftRef is absent on switch', () => {
  const convA = randomUUID();
  const convB = randomUUID();
  const clientConv = randomUUID();
  const clientMsg = randomUUID();

  // 1) 同一会话（A -> A）：不打断用户正在输入的普通草稿
  const sameConv = resolveComposerDraftOnConversationSwitch({
    draft: null,
    current: {
      conversationId: convA,
      email: '',
      bodyText: 'Still typing in conversation A',
      clientConversationId: clientConv,
      clientMessageId: clientMsg,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convA,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(sameConv.updateComposer, false);
  assert.equal(sameConv.composer.bodyText, 'Still typing in conversation A');

  // 2) 未传入 draftRef（draft 为 null）但发生 A -> B 切换：仍强制重置输入框草稿
  const noRefSwitch = resolveComposerDraftOnConversationSwitch({
    draft: null,
    current: {
      conversationId: convA,
      email: 'visitor@example.com',
      bodyText: 'Draft in A without draftRef',
      clientConversationId: clientConv,
      clientMessageId: clientMsg,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convB,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(noRefSwitch.updateComposer, true);
  assert.equal(noRefSwitch.composer.bodyText, '');
  assert.equal(noRefSwitch.composer.email, '');
  assert.equal(noRefSwitch.composer.resetFieldErrors, true);
});

test('new-thread draft (null) and pendingRetry isolation coexist cleanly across conversation switches', () => {
  const convA = randomUUID();
  const convB = randomUUID();
  const clientConv = randomUUID();
  const clientMsgA = randomUUID();
  const clientMsgNew = randomUUID();

  // 1) 空线程（null）里未发的首消息草稿，在外部同步加载已有会话 B 时不串台到 B
  const switchNullToB = resolveComposerDraftOnConversationSwitch({
    draft: null,
    current: {
      conversationId: null,
      email: 'lead@brand.example',
      bodyText: 'New inquiry draft before any conversation existed',
      clientConversationId: clientConv,
      clientMessageId: clientMsgNew,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convB,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(switchNullToB.updateComposer, true);
  assert.equal(switchNullToB.composer.bodyText, '');
  assert.equal(switchNullToB.composer.email, '');

  // 2) 会话 A 有待确认 pendingRetry，同时会话 B 有自己的普通草稿：
  //    A 切到 B 时保留 A 的 pendingRetry、中止在途请求并恢复 B 自己的普通草稿；
  //    再切回 A 时优先无损恢复 A 的 pendingRetry（绝不丢失幂等键）。
  const retryPayloadA = {
    conversationId: convA,
    clientMessageId: clientMsgA,
    locale: 'en' as const,
    bodyText: 'Unconfirmed message for A',
  };
  let snapshot: ChatDraftSnapshot | null = persistChatDraftForConversation(null, {
    conversationId: convB,
    email: '',
    bodyText: 'Ordinary draft owned by B',
    clientConversationId: clientConv,
    clientMessageId: randomUUID(),
    pendingRetry: null,
    retryNotice: null,
    submitError: null,
    fallbackRetryError: 'Awaiting confirmation',
  });

  const switchAWithRetryToB = resolveComposerDraftOnConversationSwitch({
    draft: snapshot,
    current: {
      conversationId: convA,
      email: '',
      bodyText: retryPayloadA.bodyText,
      clientConversationId: clientConv,
      clientMessageId: clientMsgA,
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: retryPayloadA,
    targetConversationId: convB,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(switchAWithRetryToB.abortInFlight, true);
  assert.equal(switchAWithRetryToB.updateComposer, true);
  assert.equal(switchAWithRetryToB.composer.pendingRetry, null);
  assert.equal(switchAWithRetryToB.composer.bodyText, 'Ordinary draft owned by B');
  assert.deepEqual(switchAWithRetryToB.nextDraft?.retainedRetries?.[convA]?.pendingRetry, retryPayloadA);

  // B 发送成功后清理 B 的普通草稿，再切回 A 完整恢复 A 的 pendingRetry
  snapshot = clearRetainedChatDraft(switchAWithRetryToB.nextDraft, convB);
  assert.equal(restoreChatDraftForConversation(snapshot, convB).bodyText, '');
  const backToA = resolveComposerDraftOnConversationSwitch({
    draft: snapshot,
    current: {
      conversationId: convB,
      email: '',
      bodyText: '',
      clientConversationId: clientConv,
      clientMessageId: randomUUID(),
      pendingRetry: null,
      retryNotice: null,
      submitError: null,
    },
    inFlightSubmission: null,
    targetConversationId: convA,
    fallbackRetryError: 'Awaiting confirmation',
  });
  assert.equal(backToA.updateComposer, true);
  assert.deepEqual(backToA.composer.pendingRetry, retryPayloadA);
  assert.equal(backToA.composer.bodyText, retryPayloadA.bodyText);
  assert.equal(backToA.composer.clientMessageId, clientMsgA);
  assert.equal(backToA.composer.retryNotice, 'unconfirmed');
});

test('ChatContainer wires draftConversationIdRef and resolveComposerDraftOnConversationSwitch without premature resumeConversationId rebinding', () => {
  const src = readFileSync('src/components/chat/ChatContainer.tsx', 'utf8');
  assert.match(src, /const draftConversationIdRef = useRef<string \| null>\(initialDraftTargetId\)/);
  assert.match(src, /resolveComposerDraftOnConversationSwitch\(/);
  assert.match(src, /clearRetainedChatDraft\(/);
  assert.doesNotMatch(
    src,
    /thread\.conversation\?\.id \?\? \(resumeConversationId && resumeConversationId !== ignoredResumeId\.current/,
  );
});
