const FREE_MAIL = ['gmail.com','yahoo.com','hotmail.com','outlook.com','mail.ru','yandex.ru','qq.com','163.com','icloud.com','aol.com'];
const SPAM_HINTS = [/seo service/i, /backlink/i, /crypto/i, /bitcoin/i, /loan/i, /casino/i];
// 任何链接：http(s)://、www.、或裸域名（example.com/x）
const LINK = /(https?:\/\/|\bwww\.|\b[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|net|org|info|biz|ru|cn|xyz|top|io|co|me|site|online|link|ly|de|uk|us|shop|app|cc|tk|ml|ga|gq|cf|pw|ws|tv|club|store|live|click|icu|vip|fun|space|website|tech|su|pro|biz|eu|in|to|gg|xxx|zip|mov)\b)/i;
// 带 userinfo(@) 的钓鱼/欺骗链接（如 https://packjoyu.com@evil.com/phish、http://user:pass@evil.com/x、//user@evil.com）
const URL_WITH_USERINFO_RE = /(?:https?:\/\/|\/\/)[^\s/?#"'<>()[\]]*@[^\s"'<>()[\]]*/i;
const URL_WITH_USERINFO_GLOBAL = /(?:https?:\/\/|\/\/)[^\s/?#"'<>()[\]]*@[^\s"'<>()[\]]*/gi;
// 正常单条 HTTPS 参考链接（如公司官网、Google Drive / Yandex Disk 图纸链接），不允许 userinfo(@) 或异常控制字符
const SAFE_HTTPS_URL = /\bhttps:\/\/[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+(?::\d{1,5})?(?:\/[^\s<>()[\]"']*)?/gi;
// 只匹配独立的纯邮箱 token，严禁吞并包含协议、冒号或路径斜杠的 URL（防止 userinfo 链接被当邮箱剥离绕过）
const EMAIL_IN_TEXT = /(?<![:/\\?\w.-])[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?![:/\\?\w-])/gi;
export const REVIEW_THRESHOLD = 40;

export type InquiryTrustInput = {
  email: string;
  company?: string;
  region: string;
  ipCountry?: string | null;
  message?: string;
  name?: string;
  phone?: string;
};

export type InquiryTrustResult = {
  score: number;
  reasons: string[];
  /** 是否允许发送不含用户正文的基础确认回执邮件（保留后台风险标记的同时避免误杀真实海外买家）。 */
  allowAutoReceipt: boolean;
};

function stripEmails(text: string): string {
  return text.replace(EMAIL_IN_TEXT, ' ');
}

function isSafeHttpsUrl(raw: string): boolean {
  if (raw.includes('@')) return false;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === 'https:' && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

function analyzeMessageLinks(message: string | undefined): {
  httpsCount: number;
  hasOtherLink: boolean;
} {
  if (!message) return { httpsCount: 0, hasOtherLink: false };
  let hasUnsafeUrl = false;
  const withoutUserinfoUrls = message.replace(URL_WITH_USERINFO_GLOBAL, () => {
    hasUnsafeUrl = true;
    return ' ';
  });
  const withoutEmails = stripEmails(withoutUserinfoUrls);
  let httpsCount = 0;
  const remaining = withoutEmails.replace(SAFE_HTTPS_URL, (match) => {
    if (!isSafeHttpsUrl(match)) {
      hasUnsafeUrl = true;
      return match;
    }
    httpsCount += 1;
    return ' ';
  });
  return {
    httpsCount,
    hasOtherLink: hasUnsafeUrl || LINK.test(remaining),
  };
}

/**
 * 基础确认回执发送判定：回执本身不含用户留言与公司名，且受 24h 单邮箱/IP 限流保护。
 * 仅对典型垃圾特征（垃圾关键词、联系字段注入链接、多链接或非 HTTPS 裸域/HTTP 链接）拦截，
 * 不再因「免费邮箱 + VPN 跨区 IP」或「正文含 1 个正常 HTTPS 链接」误杀真实买家回执。
 */
export function shouldSendAutoReceipt(reasons: readonly string[]): boolean {
  const blocked = new Set(['spam_hints', 'contact_link', 'multi_link', 'non_https_link']);
  return !reasons.some((reason) => blocked.has(reason));
}

/** 询盘可信度评分 0-100，低于 40 归入“待核实”；同时输出后台风险标记与确认回执放行判定。 */
export function scoreInquiry(i: InquiryTrustInput): InquiryTrustResult {
  let score = 50;
  const reasons: string[] = [];
  const domain = i.email.split('@')[1]?.toLowerCase() ?? '';
  if (FREE_MAIL.includes(domain)) { score -= 10; reasons.push('free_mail'); } else { score += 20; reasons.push('company_mail'); }
  if (i.company && i.company.length > 1) { score += 10; reasons.push('has_company'); }
  if (i.ipCountry && i.ipCountry !== i.region) { score -= 15; reasons.push('ip_region_mismatch'); }
  const hits = SPAM_HINTS.filter((r) => r.test(i.message ?? '')).length;
  if (hits) { score -= 20 * hits; reasons.push('spam_hints'); }
  if ((i.message ?? '').length > 40) { score += 5; reasons.push('detailed_message'); }
  score = Math.max(0, Math.min(100, score));

  const rawContactText = [i.name, i.company, i.phone].filter(Boolean).join(' ');
  const contactHasLink = URL_WITH_USERINFO_RE.test(rawContactText) || LINK.test(stripEmails(rawContactText));
  const { httpsCount, hasOtherLink } = analyzeMessageLinks(i.message);
  const hasAnyLink = contactHasLink || httpsCount > 0 || hasOtherLink;

  if (hasAnyLink) {
    reasons.push('has_link');
    if (contactHasLink) reasons.push('contact_link');
    if (httpsCount > 1 || (httpsCount >= 1 && hasOtherLink)) reasons.push('multi_link');
    if (hasOtherLink) reasons.push('non_https_link');
    score = Math.min(score, REVIEW_THRESHOLD - 1);
  }

  return { score, reasons, allowAutoReceipt: shouldSendAutoReceipt(reasons) };
}
