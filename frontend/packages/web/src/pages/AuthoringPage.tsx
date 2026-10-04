import { Button } from "@fireside/ui";
import { AuthoringConversation, AuthoringSessionList, AuthoringSessionSelect, AuthoringWorldSelect } from "../features/authoring/AuthoringConversation";
import { useAuthoringWorkspace } from "../features/authoring/context";

export function AuthoringPage() {
  const workspace = useAuthoringWorkspace();
  const world = workspace.worlds.data?.find((item) => item.id === workspace.target.worldId);
  const session = workspace.detail.data?.session.world_id === workspace.target.worldId ? workspace.detail.data.session : undefined;
  if (!workspace.enabled) return <p>创作助手仅供作者使用。</p>;
  return <main className="authoring-page" aria-label="创作助手对话页面">
    <aside className="authoring-page-sidebar" aria-label="世界与会话"><AuthoringWorldSelect /><div className="authoring-desktop-sessions"><AuthoringSessionList /></div><div className="authoring-mobile-sessions"><AuthoringSessionSelect /></div></aside>
    <section className="authoring-chat-main"><header className="authoring-chat-header"><div><h1>{session?.title ?? "创作助手"}</h1>{world ? <span>{world.name}{session ? " · 创作助手" : " · 新会话"}</span> : null}</div><Button onClick={workspace.showDrawer}>在侧栏打开</Button></header><AuthoringConversation /></section>
  </main>;
}
