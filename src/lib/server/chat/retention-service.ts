import type { Prisma, PrismaClient } from '@prisma/client';
import type { AppErrorCode } from '../../contracts/errors';
import type { JobCountsDTO, JobResultStatus } from '../../contracts/ops';
import { parseChatRetentionPolicy } from '../config';
import { AppError } from '../http/errors';
import { createJobLeaseRepo } from '../jobs/lease-repo';
import {
  budgetExhausted,
  CHAT_RETENTION_JOB_KEY,
  createJobBudget,
  JobDeadlineExceeded,
  runWithinBudget,
  type JobRunContext,
  type JobRunOutcome,
  type RegisteredJob,
} from '../jobs/registry';
import { isDatabaseUnavailable } from './repo';
import {
  CHAT_RETENTION_MAX_CANDIDATE_SCAN,
  CHAT_RETENTION_OWNER,
  createChatRetentionCandidateRepo,
  createChatRetentionJob as createChatRetentionCandidateJob,
} from './retention-candidates';
import {
  assertChatRetentionDeleteAuthorized,
  chatContentExpiryCutoff,
  evaluateChatRetentionGate,
  isChatConversationExpired,
  type ChatRetentionPolicy,
} from './retention-policy';
import { createChatRetentionRepo } from './retention-repo';

/** Server-only injection for an isolated database. Neither cron input nor an env flag can supply this grant. */
export type IsolatedChatRetentionAuthorization = Readonly<{
  policyVersion: number;
  readPolicy: () => ChatRetentionPolicy;
}>;

type RetentionDeps = {
  db: PrismaClient;
  clock?: () => Date;
  deleteAuthorized?: boolean;
  policy?: ChatRetentionPolicy;
  isolatedAuthorization?: IsolatedChatRetentionAuthorization;
};

async function applyRetention(
  deps: RetentionDeps,
  context: JobRunContext,
  policyVersion: number,
  recheckPolicy: () => ChatRetentionPolicy,
): Promise<JobRunOutcome> {
  const { db, clock } = deps;
  const { now } = context;
  const budget = createJobBudget(context);
  const lease = { key: CHAT_RETENTION_JOB_KEY, owner: CHAT_RETENTION_OWNER };
  const claimResult = await runWithinBudget(db, budget, (tx) => createJobLeaseRepo({ db: tx, clock }).claim(lease));
  if (claimResult.kind === 'budget') return { kind: 'timeout' };
  if (claimResult.kind === 'error') throw claimResult.error;
  const claim = claimResult.value;
  if (!claim.acquired) {
    if (claim.reason === 'busy') return { kind: 'busy' };
    throw new Error('chat_retention_claim_' + claim.reason);
  }

  const { generation, timezoneRevision } = claim;

  function complete(tx: Prisma.TransactionClient, counts: JobCountsDTO, status: JobResultStatus, errorCode: AppErrorCode | null) {
    return createJobLeaseRepo({ db: tx, clock }).complete({
      ...lease, generation, status, errorCode, timezoneRevision,
      summary: {
        counts,
        times: { measuredAt: now.toISOString() },
        versions: {
          timezoneRevision,
          policyVersion,
        },
      },
    }, tx);
  }

  let candidateCount = 0;
  const applied = await runWithinBudget(db, budget, async (tx) => {
    const candidates = createChatRetentionCandidateRepo({ db: tx, now });
    candidateCount = (await candidates.summary()).candidateCount;
    const refs = await candidates.expiredConversationRefs(CHAT_RETENTION_MAX_CANDIDATE_SCAN);
    const scanned = new Map(refs.map((ref) => [ref.id, ref]));
    const repo = createChatRetentionRepo(tx);
    // The send paths share these locks. Compare the committed activity after any lock wait.
    const locked = await repo.lockConversations([...scanned.keys()]);
    const cutoff = chatContentExpiryCutoff(now, recheckPolicy());
    const ids = locked.filter((row) => {
      const ref = scanned.get(row.id);
      return ref && row.version === ref.version
        && row.lastActivityAt.toISOString() === ref.lastActivityAt
        && row.retainUntil.toISOString() === ref.retainUntil
        && row.lastActivityAt <= cutoff
        && isChatConversationExpired(row, now);
    }).map(({ id }) => id);

    await repo.anonymize(ids, now);
    const deletedCount = await repo.reclaimEmptySessions(now, CHAT_RETENTION_MAX_CANDIDATE_SCAN - refs.length);
    const counts = { candidateCount, deletedCount, stale: refs.length - ids.length };
    await complete(tx, counts, 'SUCCEEDED', null);
    // A revoked policy or stale lease must roll back both chat writes and the job result.
    recheckPolicy();
    if (budgetExhausted(budget)) throw new JobDeadlineExceeded();
    return counts;
  });

  if (applied.kind === 'ok') return { kind: 'ran', status: 'SUCCEEDED', counts: applied.value };
  if (applied.kind === 'budget') return { kind: 'timeout' };
  const error = applied.error;
  if (error instanceof JobDeadlineExceeded) return { kind: 'timeout' };
  if (error instanceof Error && error.name === 'JobLeaseAbort') return { kind: 'finish_failed' };
  const code = error instanceof AppError ? error.code
    : isDatabaseUnavailable(error) ? 'service_unavailable' : 'internal_error';
  const counts = { candidateCount, deletedCount: 0 };
  const failed = await runWithinBudget(db, budget, (tx) => complete(tx, counts, 'FAILED', code));
  if (failed.kind === 'budget') return { kind: 'timeout' };
  if (failed.kind === 'error') return { kind: 'finish_failed' };
  return { kind: 'ran', status: 'FAILED', counts };
}

export function createChatRetentionJob(deps: RetentionDeps): RegisteredJob {
  const readOnly = createChatRetentionCandidateJob(deps);
  const grant = deps.isolatedAuthorization;
  if (!grant) return readOnly;
  const expectedPolicyVersion = grant.policyVersion;

  function decide(policy: ChatRetentionPolicy) {
    return evaluateChatRetentionGate({ dryRun: false, deleteAuthorized: true, policy, expectedPolicyVersion });
  }

  return {
    key: CHAT_RETENTION_JOB_KEY,
    run(context) {
      if (context.dryRun !== false) return readOnly.run(context);
      const policy = parseChatRetentionPolicy(grant.readPolicy());
      if (!decide(policy).authorized) {
        return createChatRetentionCandidateJob({ ...deps, deleteAuthorized: true, policy, expectedPolicyVersion }).run(context);
      }

      return applyRetention(deps, context, expectedPolicyVersion, () => {
        const current = parseChatRetentionPolicy(grant.readPolicy());
        assertChatRetentionDeleteAuthorized(decide(current));
        return current;
      });
    },
  };
}
