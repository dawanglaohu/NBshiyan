import { NextResponse } from 'next/server';
import { z } from 'zod';
import { BoundedPasswordSchema } from '@/lib/contracts/common';
import { clientIp, readBody } from '@/lib/server/security';
import { LOGIN_WINDOW_MS, checkPassword, checkSecondFactor, hashCodes, newRecoveryCodes, refundLoginRate } from '@/lib/server/admin/login';
import { audit } from '@/lib/server/admin/audit';
import { jsonErr, noStore, rateLimited } from '@/lib/server/admin/guard';
import { assertSameOrigin } from '@/lib/server/admin-guard';
import { commitEnrollConfirmation, enrollConfirmRateOk, enrollIpRateOk, enrollWindowOpen, pendingSecretUsable, recordBadEnrollTotp } from '@/lib/server/admin/enroll-guard';
import { checkEnrollToken, rejectEnrollToken } from '@/lib/server/admin/enroll-token';

export const runtime = 'nodejs';
const Body = z.object({ email: z.string().trim().toLowerCase().email().max(200), password: BoundedPasswordSchema.min(1), totp: z.string().regex(/^\d{6}$/), token: z.string().max(200).optional() });

/**
 * 第二步：提交验证器上的 6 位码确认绑定，开启 2FA，返回 10 个恢复码（只显示这一次）。
 * #348：密码正确但码错，按账号计数；同一个待确认密钥错满 5 次就作废，返回 401 enroll_reset（之后再 confirm 也是 enroll_reset），
 * 冷却 10 分钟后可重新 enroll（冷却期内 enroll 返回 429 rate_limited）。密码错不计入这个计数。
 * 新错误码 enroll_reset 只有密码正确才会出现，不泄露账号是否存在；#353 页面暂时显示通用兜底文案。
 * 限流（P2）：同源 → 按 IP 总上限（不退）→ 解析 → checkPassword（原子计入登录桶）→ 密码正确就退回 IP+账号、单账号两个登录桶
 * → 验码前原子计入 enroll-confirm（IP+账号 10 次/10 分钟，超了 429）。详见 enroll-guard.ts。
 * #347 方案 A：密码正确后、退桶之前校验一次性绑定令牌；缺失 / 错误 / 过期 / 已用过一律 401 bad_credentials，不退桶，
 * 所以没有令牌的人（只知道初始密码）既不能确认，也不能用错码把别人的待确认密钥作废。
 * 确认成功时同一条条件 UPDATE 里开启 2FA 并清掉令牌哈希和截止时间。where 同时要求当前令牌哈希、未过期、当前会话版本、当前待确认密钥及其截止时间，并发确认只有一个成功。不改 passwordlessEnabled。
 */
export async function POST(req: Request) {
  const bad = assertSameOrigin(req);
  if (bad) return bad;
  const ip = clientIp(req);
  if (!(await enrollIpRateOk('confirm', ip))) return jsonErr('rate_limited', 429);
  const raw = await readBody(req, 4_000);
  let json: unknown = null; try { json = JSON.parse(raw ?? ''); } catch {}
  const p = Body.safeParse(json);
  if (!p.success) return jsonErr('invalid', 400);
  const user = await checkPassword(p.data.email, p.data.password, ip);
  if (user === 'rate_limited') return rateLimited(LOGIN_WINDOW_MS / 1000);
  if (typeof user === 'string') return jsonErr('bad_credentials', 401);
  const tk = checkEnrollToken(user, p.data.token);
  if (tk !== 'ok') { await rejectEnrollToken(user, p.data.email, 'confirm', tk, ip); return jsonErr('bad_credentials', 401); } // 不退登录桶
  await refundLoginRate(ip, p.data.email); // 密码和令牌都正确：退回登录桶（单 IP 桶不退）
  if (user.totpEnabled) return jsonErr('bad_credentials', 401);
  // 以下分支都已通过密码校验
  if (!enrollWindowOpen(user)) {
    await audit({ actorId: user.id, action: 'auth.totp_enroll_blocked', target: user.id, meta: { reason: 'window_expired' }, ip });
    return jsonErr('bad_credentials', 401);
  }
  if (!user.totpSecret) {
    // 待确认密钥因错码过多已被作废（totpPendingUntil 留着作标记，直到下次 enroll）→ enroll_reset：请从第一步重新 enroll
    if (user.totpPendingUntil) return jsonErr('enroll_reset', 401);
    return jsonErr('bad_credentials', 401); // 从没调过 enroll（与原来一致）
  }
  if (!pendingSecretUsable(user)) return jsonErr('bad_totp', 401); // 待确认密钥已过期（或是加固前留下的），需重新 enroll
  if (!(await enrollConfirmRateOk(ip, p.data.email))) return jsonErr('rate_limited', 429);
  if (!(await checkSecondFactor(user, p.data.totp, undefined))) {
    return (await recordBadEnrollTotp(user, ip)) ? jsonErr('enroll_reset', 401) : jsonErr('bad_totp', 401);
  }
  const codes = newRecoveryCodes();
  // 确认写入的令牌条件：当前哈希、未过期、尚未启用、当前待确认密钥。助手再要求当前 sessionVersion 与 totpPendingUntil。
  const matched = { where: { id: user.id, totpEnabled: false, totpSecret: user.totpSecret, enrollTokenHash: user.enrollTokenHash, enrollTokenExpiresAt: { gt: new Date() } } };
  const r = await commitEnrollConfirmation(user, {
    // 不写 passwordlessEnabled：确认绑定只打开验证器，不批量打开无密码登录
    totpEnabled: true, recoveryCodes: await hashCodes(codes), sessionVersion: { increment: 1 }, failedLogins: 0, totpEnrollFails: 0, totpPendingUntil: null,
    enrollTokenHash: null, enrollTokenExpiresAt: null,
  }, matched.where);
  if (r.count !== 1) return jsonErr('bad_credentials', 401);
  await audit({ actorId: user.id, action: 'auth.totp_enabled', ip });
  return NextResponse.json({ recoveryCodes: codes }, { headers: noStore });
}
