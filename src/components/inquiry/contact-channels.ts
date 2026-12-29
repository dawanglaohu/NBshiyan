export type PublicContactChannel = {
  kind: 'email' | 'whatsapp' | 'telegram';
  href: string;
  display: string;
};

export type PublicContactEnv = {
  NEXT_PUBLIC_CONTACT_EMAIL?: string;
  NEXT_PUBLIC_CONTACT_WHATSAPP?: string;
  NEXT_PUBLIC_CONTACT_TELEGRAM?: string;
};

const EMAIL_RE = /^[^\s@<>"',;:\\]+@[^\s@<>"',;:\\]+\.[^\s@<>"',;:\\]+$/;
const CTRL_RE = /[\u0000-\u001f\u007f]/;
const TELEGRAM_HANDLE_RE = /^[A-Za-z0-9_]{5,32}$/;

function sanitizeEmail(raw: string | undefined): PublicContactChannel | null {
  const value = (raw ?? '').trim();
  if (!value || value.length > 254 || CTRL_RE.test(value) || !EMAIL_RE.test(value)) return null;
  return { kind: 'email', href: `mailto:${value}`, display: value };
}

function sanitizeWhatsapp(raw: string | undefined): PublicContactChannel | null {
  const value = (raw ?? '').trim();
  if (!value || value.length > 120 || CTRL_RE.test(value)) return null;
  let source = value;
  let display = value;
  if (/^https?:\/\//i.test(value)) {
    try {
      const url = new URL(value);
      if (url.protocol !== 'https:' || (url.hostname !== 'wa.me' && url.hostname !== 'api.whatsapp.com')) return null;
      source = url.hostname === 'api.whatsapp.com'
        ? (url.searchParams.get('phone') ?? '')
        : (url.pathname.replace(/^\/+/, '') || url.searchParams.get('phone') || '');
    } catch {
      return null;
    }
  }
  const digits = source.replace(/\D/g, '');
  if (digits.length < 7 || digits.length > 15) return null;
  if (/^https?:\/\//i.test(display)) display = `+${digits}`;
  return { kind: 'whatsapp', href: `https://wa.me/${digits}`, display };
}

function sanitizeTelegram(raw: string | undefined): PublicContactChannel | null {
  const value = (raw ?? '').trim();
  if (!value || value.length > 120 || CTRL_RE.test(value)) return null;
  let handle = value;
  if (/^https?:\/\//i.test(value)) {
    try {
      const url = new URL(value);
      if (url.protocol !== 'https:' || (url.hostname !== 't.me' && url.hostname !== 'telegram.me')) return null;
      handle = url.pathname.replace(/^\/+/, '').split('/')[0] ?? '';
    } catch {
      return null;
    }
  } else {
    handle = handle.replace(/^@+/, '');
  }
  if (!TELEGRAM_HANDLE_RE.test(handle)) return null;
  return { kind: 'telegram', href: `https://t.me/${handle}`, display: `@${handle}` };
}

/**
 * 读取公开 B2B 直连联系方式：只接受合法配置，未配置或格式非法时一律隐藏（绝不展示假号）。
 * 默认路径使用静态点号读取 NEXT_PUBLIC_*，确保 Next.js 客户端打包能正确内联公开变量。
 */
export function readPublicContactChannels(env?: PublicContactEnv): PublicContactChannel[] {
  const email = env ? env.NEXT_PUBLIC_CONTACT_EMAIL : process.env.NEXT_PUBLIC_CONTACT_EMAIL;
  const whatsapp = env ? env.NEXT_PUBLIC_CONTACT_WHATSAPP : process.env.NEXT_PUBLIC_CONTACT_WHATSAPP;
  const telegram = env ? env.NEXT_PUBLIC_CONTACT_TELEGRAM : process.env.NEXT_PUBLIC_CONTACT_TELEGRAM;
  const channels: PublicContactChannel[] = [];
  const parsedEmail = sanitizeEmail(email);
  if (parsedEmail) channels.push(parsedEmail);
  const parsedWhatsapp = sanitizeWhatsapp(whatsapp);
  if (parsedWhatsapp) channels.push(parsedWhatsapp);
  const parsedTelegram = sanitizeTelegram(telegram);
  if (parsedTelegram) channels.push(parsedTelegram);
  return channels;
}
