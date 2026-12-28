import { createHmac, randomUUID } from 'node:crypto';
import type { ChatMessageRequest, ChatStatusDTO, ChatStatusRequest, MessageReceivedDTO } from '../../contracts/chat';
import { stableNotificationMessageId } from '../../chat/rules';
import { decideAdminAccess, type BoundAccess } from '../admin/device-session';
import { ADMIN_SESSION_POLICY } from '../config';
import { AppError } from '../http/errors';
import { parseMailbox } from '../mail/config';
import { createInboxRepo } from './inbox-repo';
import { assertConversationOpen, createChatWriteTransaction, createMessageAppender } from './message-service';
import { CHAT_NOTIFICATION_COOLDOWN_MS } from './notification-policy';
import { CHAT_OPERATOR_ROLES } from './operator-read';
import { createChatRepo, type ChatTx, type ChatWriteDb, type OperatorConversationForWrite } from './repo';

type OperatorAccess = Pick<Extract<BoundAccess, { ok: true }>, 'user' | 'device'>;

const DELETED_EMAIL = /@invalid\.invalid$/i;
const VISITOR_NOTIFY_ENQUEUE_TIMEOUT_MS = 1_500;

export function validVisitorNotificationEmail(email: string | null | undefined): string | null {
  const trimmed = email?.trim();
  if (!trimmed || trimmed === '[deleted]' || DELETED_EMAIL.test(trimmed)) return null;
  const box = parseMailbox(trimmed);
  if (!box || box.name || DELETED_EMAIL.test(box.address)) return null;
  return box.address;
}

export type VisitorReplyNotifyInput = {
  conversationId: string;
  messageId: string;
  now: Date;
};

export function createOperatorWriteService({ db, clock, replyHashSecret, enqueueVisitorNotification }: {
  db: ChatWriteDb;
  clock: () => Date;
  replyHashSecret: Buffer | null;
  enqueueVisitorNotification?: (input: VisitorReplyNotifyInput) => Promise<void>;
}) {
  const repo = createChatRepo(db);
  const write = createChatWriteTransaction(db);
  const append = createMessageAppender(db, clock);
  const hashKey = replyHashSecret && createHmac('sha256', replyHashSecret).update('chat:operator-reply:v1').digest();

  async function enqueueVisitorReply(input: VisitorReplyNotifyInput): Promise<void> {
    if (enqueueVisitorNotification) {
      await enqueueVisitorNotification(input);
      return;
    }
    await db.$transaction(async (tx) => {
      await repo.setWriteTimeouts(tx, VISITOR_NOTIFY_ENQUEUE_TIMEOUT_MS);
      // 同一会话的并发客服回复串行进入频控检查，避免 5 分钟冷却窗内重复向访客入队两封提醒邮件。
      await tx.$executeRaw`SELECT pg_advisory_xact_lock(hashtext(${'chat-op-notify:' + input.conversationId}))`;
      await repo.insertNotification(tx, {
        id: randomUUID(),
        conversationId: input.conversationId,
        messageId: input.messageId,
        stableMessageId: stableNotificationMessageId(input.messageId),
        availableAt: input.now,
        now: input.now,
        suppressAfter: new Date(input.now.getTime() - CHAT_NOTIFICATION_COOLDOWN_MS),
        suppressSender: 'OPERATOR',
      });
    }, { isolationLevel: 'ReadCommitted', timeout: VISITOR_NOTIFY_ENQUEUE_TIMEOUT_MS, maxWait: 500 });
  }

  function writeConversation<T>(
    operator: OperatorAccess,
    id: string,
    run: (input: {
      tx: ChatTx;
      arm: () => Promise<void>;
      conversation: OperatorConversationForWrite;
      authorId: string;
      now: Date;
    }) => Promise<T>,
  ) {
    return write(async (tx, arm) => {
      // Keep User → Device → Conversation order with the operator read-cursor transaction.
      await arm();
      const { user, device } = await createInboxRepo(tx).lockOperator(operator.user.id, operator.device.id);
      await arm();
      const conversation = await repo.lockOperatorConversation(tx, id);

      const now = clock();
      const access = decideAdminAccess({
        userId: operator.user.id,
        sid: operator.device.id,
        sessionVersion: operator.user.sessionVersion,
        user,
        device,
        roles: CHAT_OPERATOR_ROLES,
        now,
        policy: ADMIN_SESSION_POLICY,
      });
      if (!access.ok) {
        if (access.reason === 'disabled') throw new AppError('account_disabled');
        throw new AppError(access.reason === 'forbidden' ? 'forbidden' : 'unauthorized');
      }
      if (!conversation) throw new AppError('not_found');
      if (conversation.anonymizedAt) throw new AppError('conversation_anonymized');
      if (conversation.retainUntil <= now) throw new AppError('not_found');

      const result = await run({ tx, arm, conversation, authorId: access.user.id, now });
      if (clock() >= access.bounds.effectiveExpiresAt) throw new AppError('unauthorized');
      return result;
    });
  }

  return {
    async reply(operator: OperatorAccess, conversationId: string, payload: ChatMessageRequest): Promise<MessageReceivedDTO> {
      const outcome = await writeConversation(operator, conversationId, async ({ tx, arm, conversation, authorId, now }) => {
        assertConversationOpen(conversation);
        if (!hashKey) throw new AppError('service_unavailable');
        const payloadHash = createHmac('sha256', hashKey)
          .update(JSON.stringify([conversationId, authorId, payload.clientMessageId, payload.bodyText]))
          .digest('hex');
        const received = await append(tx, arm, { conversationId, payload, payloadHash, authorId });
        const notifyVisitor = !received.duplicate && validVisitorNotificationEmail(conversation.email) !== null;
        return { received, notifyVisitor, now };
      });

      // 消息已原子提交：向访客出箱入队提醒邮件为尽力而为，任何异常绝不影响落库与接口返回，且日志不泄露邮箱或正文。
      if (outcome.notifyVisitor) {
        try {
          await enqueueVisitorReply({
            conversationId,
            messageId: outcome.received.message.id,
            now: outcome.now,
          });
        } catch {
          console.error('[chat] visitor_reply_notification_enqueue_failed');
        }
      }
      return outcome.received;
    },

    close(operator: OperatorAccess, id: string, { status, expectedVersion }: ChatStatusRequest): Promise<ChatStatusDTO> {
      return writeConversation(operator, id, async ({ tx, arm, conversation, now }) => {
        if (conversation.version !== expectedVersion) throw new AppError('version_conflict');
        assertConversationOpen(conversation);
        await arm();
        const { count } = await repo.closeConversation(tx, id, expectedVersion, now);
        if (count !== 1) throw new AppError('version_conflict');
        return { status, version: expectedVersion + 1, updatedAt: now.toISOString() };
      });
    },
  };
}

export type OperatorWriteService = ReturnType<typeof createOperatorWriteService>;
