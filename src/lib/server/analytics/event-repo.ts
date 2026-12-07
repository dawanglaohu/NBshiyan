import { timingSafeEqual } from 'node:crypto';
import { Prisma, type PrismaClient } from '@prisma/client';
import { isListedCatalogKey } from '../../catalog/catalog';

export type NewAnalyticsEvent = {
  eventId: string;
  semanticKey: string;
  payloadHash: string;
  browserHash: string;
  kind: 'page_view' | 'product_view' | 'model_view_start' | 'model_load_success' | 'model_load_failure' | 'chat_start';
  occurredAt: Date;
  receivedAt: Date;
  locale: string;
  path: string | null;
  /** 产品内部 key（`products[].slug`），或已发布且 READY、并且 category 在目录白名单里的 Model3D.category。不是本地化 URL slug。 */
  productSlug: string | null;
  navigationId: string | null;
  viewId: string | null;
  durationMs: number | null;
  failureReason: string | null;
};

/** 同一 eventId 或 semanticKey 已经落了不同载荷。事务回滚，不保留本批新行。 */
export class AnalyticsPayloadConflict extends Error {
  constructor() {
    super('analytics_payload_conflict');
    this.name = 'AnalyticsPayloadConflict';
  }
}

export type AnalyticsEventSaveOutcome = 'created' | 'duplicate';

export type AnalyticsEventRepo = {
  publishedSlugs(slugs: readonly string[]): Promise<Set<string>>;
  saveAll(
    tx: Prisma.TransactionClient,
    rows: readonly NewAnalyticsEvent[],
  ): Promise<AnalyticsEventSaveOutcome[]>;
};

const identity = { eventId: true, semanticKey: true, payloadHash: true, browserHash: true } as const;
type Identity = { eventId: string; semanticKey: string; payloadHash: string; browserHash: string };

export function createAnalyticsEventRepo(db: Pick<PrismaClient, 'model3D'>): AnalyticsEventRepo {
  return {
    async publishedSlugs(slugs) {
      const wanted = [...new Set(slugs)].filter((slug) => isListedCatalogKey(slug));
      if (wanted.length === 0) return new Set();
      const rows = await db.model3D.findMany({
        where: { category: { in: wanted }, published: true, status: 'READY' },
        select: { category: true },
      });
      const allow = new Set(wanted);
      const found = new Set<string>();
      for (const row of rows) {
        if (allow.has(row.category)) found.add(row.category);
      }
      return found;
    },
    async saveAll(tx, rows) {
      const outcomes: AnalyticsEventSaveOutcome[] = [];
      for (const row of rows) {
        let existing = await findMatchingEvent(tx, row);
        if (!existing) {
          if (await insertEventAndReceipt(tx, row)) {
            outcomes.push('created');
            continue;
          }
          existing = await findMatchingEvent(tx, row);
          if (!existing) throw new AnalyticsPayloadConflict();
        }
        if (existing.eventId !== row.eventId) await claimDuplicateId(tx, row.eventId, existing.eventId);
        outcomes.push('duplicate');
      }
      return outcomes;
    },
  };
}

async function findMatchingEvent(tx: Prisma.TransactionClient, row: NewAnalyticsEvent): Promise<Identity | null> {
  // 升级前的主 ID 仍由 AnalyticsEvent 的主键保护。
  const byId = await tx.analyticsEvent.findUnique({ where: { eventId: row.eventId }, select: identity });
  const byKey = await tx.analyticsEvent.findUnique({ where: { semanticKey: row.semanticKey }, select: identity });
  if (byId && byKey && byId.eventId !== byKey.eventId) throw new AnalyticsPayloadConflict();
  const existing = byId ?? byKey;
  if (existing && (existing.semanticKey !== row.semanticKey
    || existing.browserHash !== row.browserHash
    || !hashEqual(existing.payloadHash, row.payloadHash))) throw new AnalyticsPayloadConflict();
  return existing;
}

async function claimDuplicateId(tx: Prisma.TransactionClient, eventId: string, canonicalEventId: string): Promise<void> {
  // 原生 Prisma 写入可能丢失死锁 SQLSTATE，raw 写入保留事务重试所需的错误码。
  const inserted = await tx.$executeRaw(Prisma.sql`
    INSERT INTO "AnalyticsEventReceipt" ("eventId", "canonicalEventId")
    VALUES (${eventId}, ${canonicalEventId})
    ON CONFLICT DO NOTHING
  `);
  if (inserted === 1) return;
  const claimed = await tx.analyticsEventReceipt.findUnique({ where: { eventId }, select: { canonicalEventId: true } });
  if (claimed?.canonicalEventId !== canonicalEventId) throw new AnalyticsPayloadConflict();
}

async function insertEventAndReceipt(tx: Prisma.TransactionClient, row: NewAnalyticsEvent): Promise<boolean> {
  try {
    return Number(await tx.$executeRaw(insertAnalyticsEvent(row))) === 1;
  } catch (error) {
    // 主事件的唯一冲突由 ON CONFLICT 吸收。回执主键冲突必须回滚整批。
    if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2010' && error.meta?.code === '23505') {
      throw new AnalyticsPayloadConflict();
    }
    throw error;
  }
}

/** timestamp(3) 用 UTC 墙钟写入，不把 JS Date 直接绑到该列。与 settings-repo 的 utc 相同。 */
function utc(date: Date): Prisma.Sql {
  return Prisma.sql`${date.toISOString()}::timestamptz AT TIME ZONE 'UTC'`;
}

function insertAnalyticsEvent(row: NewAnalyticsEvent): Prisma.Sql {
  return Prisma.sql`
    WITH inserted AS (
      INSERT INTO "AnalyticsEvent" (
        "eventId", "semanticKey", "payloadHash", "browserHash", "kind",
        "occurredAt", "receivedAt", "locale", "path", "productSlug",
        "navigationId", "viewId", "durationMs", "failureReason"
      ) VALUES (
        ${row.eventId},
        ${row.semanticKey},
        ${row.payloadHash},
        ${row.browserHash},
        ${row.kind}::"AnalyticsEventKind",
        ${utc(row.occurredAt)},
        ${utc(row.receivedAt)},
        ${row.locale},
        ${row.path},
        ${row.productSlug},
        ${row.navigationId},
        ${row.viewId},
        ${row.durationMs},
        ${row.failureReason}
      )
      ON CONFLICT DO NOTHING
      RETURNING "eventId"
    )
    INSERT INTO "AnalyticsEventReceipt" ("eventId", "canonicalEventId")
    SELECT "eventId", "eventId" FROM inserted
  `;
}

function hashEqual(left: string, right: string): boolean {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}
