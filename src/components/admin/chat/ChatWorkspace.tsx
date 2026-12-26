import InboxContainer from './InboxContainer';
import ThreadContainer from './ThreadContainer';

export function ChatWorkspace({ selectedId }: { selectedId?: string }) {
  return (
    <div className="operator-chat-workspace" data-thread-open={!!selectedId}>
      <InboxContainer selectedId={selectedId} />
      {selectedId ? (
        <ThreadContainer key={selectedId} id={selectedId} />
      ) : (
        <section className="operator-chat-welcome" aria-labelledby="chat-select-title">
          <h2 id="chat-select-title">选择会话</h2>
          <p>在左侧选择客户，查看消息并在线回复。</p>
        </section>
      )}
    </div>
  );
}
