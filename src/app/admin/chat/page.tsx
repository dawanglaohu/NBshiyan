import InboxContainer from '@/components/admin/chat/InboxContainer';
import { ADMIN_ROUTES } from '@/lib/navigation/routes';
import { enforceAdminPage } from '@/lib/server/admin/page-access';
import { CHAT_OPERATOR_ROLES } from '@/lib/server/chat/operator-read';
import './chat.css';

export default async function AdminChatInboxPage() {
  const gate = await enforceAdminPage(CHAT_OPERATOR_ROLES, ADMIN_ROUTES.chat.path);
  if (!gate.ok) return gate.notice;
  return (
    <div className="operator-chat-workspace">
      <InboxContainer />
      <p className="operator-chat-placeholder">Select a conversation to read and reply.</p>
    </div>
  );
}
