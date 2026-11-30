import { Prisma } from '@prisma/client';
import { visitorIdleExpiryCutoff } from './retention-policy';

export function createChatRetentionRepo(tx: Prisma.TransactionClient) {
  return {
    async lockConversations(ids: string[]) {
      if (ids.length === 0) return [];
      return tx.$queryRaw<{
        id: string;
        version: number;
        lastActivityAt: Date;
        retainUntil: Date;
        anonymizedAt: Date | null;
      }[]>`
        SELECT "id", "version", "lastActivityAt", "retainUntil", "anonymizedAt"
        FROM "ChatConversation"
        WHERE "id" IN (${Prisma.join(ids)})
        ORDER BY "id"
        FOR UPDATE
      `;
    },

    async anonymize(ids: string[], at: Date) {
      if (ids.length === 0) return;
      await tx.chatMessage.updateMany({
        where: { conversationId: { in: ids } },
        data: { bodyText: '[redacted]', payloadHash: '', redactedAt: at },
      });
      await tx.chatConversation.updateMany({
        where: { id: { in: ids } },
        data: {
          email: null, productSlug: null, sourcePath: null, createPayloadHash: '',
          status: 'CLOSED', version: { increment: 1 }, anonymizedAt: at, updatedAt: at,
        },
      });
    },

    async reclaimEmptySessions(at: Date, limit: number) {
      if (limit === 0) return 0;
      const idleCutoff = visitorIdleExpiryCutoff(at);
      const rows = await tx.$queryRaw<{ id: string }[]>`
        SELECT s."id"
        FROM "ChatVisitorSession" AS s
        WHERE (s."revokedAt" IS NOT NULL
          OR s."absoluteExpiresAt" <= ${at.toISOString()}::timestamptz AT TIME ZONE 'UTC'
          OR s."lastActivityAt" <= ${idleCutoff.toISOString()}::timestamptz AT TIME ZONE 'UTC')
          AND NOT EXISTS (SELECT 1 FROM "ChatConversation" c WHERE c."visitorSessionId" = s."id")
        ORDER BY s."id"
        LIMIT ${limit}
        FOR UPDATE OF s SKIP LOCKED
      `;
      if (rows.length === 0) return 0;
      // Recheck references in a fresh statement after taking the FK-conflicting session locks.
      const result = await tx.chatVisitorSession.deleteMany({
        where: { id: { in: rows.map(({ id }) => id) }, conversations: { none: {} } },
      });
      return result.count;
    },
  };
}
