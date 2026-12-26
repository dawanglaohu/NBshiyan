'use client';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { addQuoteItem, parseQuoteItems, QUOTE_MAX_ITEMS, type QuoteItem } from '@/lib/quote/list';

export type { QuoteItem };
type Ctx = {
  items: QuoteItem[];
  /** 返回 false 表示清单已满（20 项），没有添加；同时显示提示 */
  add: (slug: string) => boolean;
  full: boolean;
  remove: (slug: string) => void;
  clear: () => void;
  open: boolean;
  setOpen: (v: boolean) => void;
};
const KEY = 'pj-quote-v1';
const QuoteCtx = createContext<Ctx | null>(null);

export function QuoteProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<QuoteItem[]>([]);
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState('');
  const t = useTranslations('Quote');
  const itemsRef = useRef(items);
  const noticeTimer = useRef<number | undefined>(undefined);
  // 页面初始化只读取，避免把旧快照写回并覆盖另一个页面刚保存的产品。
  useEffect(() => {
    try {
      const saved = parseQuoteItems(localStorage.getItem(KEY));
      itemsRef.current = saved;
      setItems(saved);
    } catch {}
  }, []);
  const save = useCallback((next: QuoteItem[]) => {
    itemsRef.current = next;
    setItems(next);
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch {}
  }, []);
  const add = useCallback((slug: string) => {
    const r = addQuoteItem(itemsRef.current, slug);
    if (r.status === 'full') {
      // 满 20 项：不添加、不丢弃已有项，显示提示（aria-live）
      setNotice(''); window.setTimeout(() => setNotice(t('full', { max: QUOTE_MAX_ITEMS })), 0);
      window.clearTimeout(noticeTimer.current); noticeTimer.current = window.setTimeout(() => setNotice(''), 6000);
      return false;
    }
    if (r.status === 'added') save(r.items);
    return true;
  }, [save, t]);
  const remove = useCallback((slug: string) => save(itemsRef.current.filter((i) => i.slug !== slug)), [save]);
  const clear = useCallback(() => save([]), [save]);
  const full = items.length >= QUOTE_MAX_ITEMS;
  const value = useMemo(() => ({ items, add, full, remove, clear, open, setOpen }), [items, add, full, remove, clear, open]);
  return (
    <QuoteCtx.Provider value={value}>
      {children}
      <div className={`quote-notice${notice ? ' on' : ''}`} role="status" aria-live="polite">{notice}</div>
    </QuoteCtx.Provider>
  );
}

export function useQuote() {
  const c = useContext(QuoteCtx);
  if (!c) throw new Error('useQuote outside QuoteProvider');
  return c;
}
