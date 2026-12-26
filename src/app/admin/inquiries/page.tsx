import { Suspense } from 'react';
import { notFound } from 'next/navigation';
import InquiryList from '@/components/admin/InquiryList';
import { ChatWorkspace } from '@/components/admin/chat/ChatWorkspace';
import { IdSchema } from '@/lib/contracts/common';
import { INQUIRY_INBOX, isInquiryHistory } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';
import { CHAT_OPERATOR_ROLES } from '@/lib/server/chat/operator-read';
import '../chat/chat.css';

export const dynamic = 'force-dynamic';

type Query = Record<string, string | string[] | undefined>;

export default async function Page({ searchParams }: { searchParams: Promise<Query> }) {
  const gate = await enforceAdminPage(CHAT_OPERATOR_ROLES, INQUIRY_INBOX);
  if (!gate.ok) return gate.notice;

  const params = await searchParams;
  const query = new URLSearchParams();
  for (const [field, value] of Object.entries(params)) {
    if (typeof value === 'string') query.set(field, value);
  }
  if (isInquiryHistory(query)) return <Suspense><InquiryList /></Suspense>;
  const id = IdSchema.optional().safeParse(params.conversation);
  if (!id.success) notFound();
  return <ChatWorkspace selectedId={id.data} />;
}
