import { notFound } from 'next/navigation';
import ThreadContainer from '@/components/admin/chat/ThreadContainer';
import InboxContainer from '@/components/admin/chat/InboxContainer';
import { IdSchema } from '@/lib/contracts/common';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';
import { CHAT_OPERATOR_ROLES } from '@/lib/server/chat/operator-read';
import '../chat.css';

export default async function AdminChatThreadPage({ params }: { params: Promise<{ id: string }> }) {
  const id = IdSchema.safeParse((await params).id);
  if (!id.success) notFound();
  const gate = await enforceAdminPage(CHAT_OPERATOR_ROLES, ADMIN_ROUTES.chat.path + '/' + id.data);
  if (!gate.ok) return gate.notice;
  return (
    <div className="operator-chat-workspace">
      <InboxContainer selectedId={id.data} />
      <ThreadContainer key={id.data} id={id.data} />
    </div>
  );
}
