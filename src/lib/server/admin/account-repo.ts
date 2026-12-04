import type { AdminDeviceSession, Prisma, PrismaClient, User } from '@prisma/client';
import { ADMIN_SESSION_POLICY } from '../config';
import { decideAdminAccess } from './device-session';

/** 敏感变更接显式 tx，不读全局 prisma，也不反调 service。 */
export type AccountDb = PrismaClient | Prisma.TransactionClient;

export type SensitiveUser = {
  id: string;
  sessionVersion: number;
  disabled: boolean;
  totpEnabled: boolean;
  totpSecret: string | null;
  passwordHash: string;
  passwordlessEnabled: boolean;
};

export type SensitiveAudit = {
  actorId: string | null;
  action: string;
  target: string | null;
  meta?: Prisma.InputJsonValue;
  ip: string;
};

/** 兼容改密在验证因子后才进入写事务，按授权核销相同的顺序锁账号和设备。 */
export async function readVerifiedPasswordActor(
  tx: Prisma.TransactionClient, userId: string, sid: string, verifiedVersion: number, clock: () => Date,
): Promise<SensitiveUser | undefined> {
  const [user] = await tx.$queryRaw<User[]>`SELECT * FROM "User" WHERE id = ${userId} FOR UPDATE`;
  const [device] = await tx.$queryRaw<AdminDeviceSession[]>`
    SELECT * FROM "AdminDeviceSession" WHERE id = ${sid} AND "userId" = ${userId} FOR UPDATE
  `;
  const access = decideAdminAccess({
    userId, sid, sessionVersion: verifiedVersion, user: user ?? null, device: device ?? null,
    roles: ['ADMIN', 'SALES', 'EDITOR'], now: clock(), policy: ADMIN_SESSION_POLICY,
  });
  return access.ok ? access.user : undefined;
}

export type AccountRepo = {
  readCurrentUser(tx: Prisma.TransactionClient, userId: string): Promise<SensitiveUser | undefined>;
  /** 条件 UPDATE：sessionVersion 必须等于 grant 绑定时的值，否则旧授权/旧 sv 不提交。 */
  applySensitiveChange(
    tx: Prisma.TransactionClient,
    userId: string,
    sessionVersion: number,
    data: Prisma.UserUpdateManyMutationInput,
  ): Promise<number>;
  revokeDevices(tx: Prisma.TransactionClient, userId: string, sessionVersion: number, reason: string, now: Date): Promise<void>;
  createAudit(tx: Prisma.TransactionClient, entry: SensitiveAudit): Promise<void>;
};

export function createAccountRepo(): AccountRepo {
  return {
    async readCurrentUser(tx, userId) {
      const rows = await tx.$queryRaw<SensitiveUser[]>`
        SELECT id, "sessionVersion", disabled, "totpEnabled", "totpSecret", "passwordHash", "passwordlessEnabled"
        FROM "User"
        WHERE id = ${userId}
      `;
      return rows[0];
    },
    async applySensitiveChange(tx, userId, sessionVersion, data) {
      const r = await tx.user.updateMany({
        where: { id: userId, sessionVersion },
        data: { ...data, sessionVersion: { increment: 1 } },
      });
      return r.count;
    },
    async revokeDevices(tx, userId, sessionVersion, reason, now) {
      await tx.adminDeviceSession.updateMany({
        where: { userId, revokedAt: null, sessionVersion: { lt: sessionVersion } },
        data: { revokedAt: now, revokedReason: reason },
      });
    },
    async createAudit(tx, entry) {
      await tx.auditLog.create({
        data: {
          actorId: entry.actorId ?? null,
          action: entry.action,
          target: entry.target ?? null,
          meta: entry.meta,
          ip: entry.ip || 'unknown',
        },
      });
    },
  };
}
