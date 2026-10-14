import { Button } from "@fireside/ui";
import { AuthoringConversation, AuthoringEngine, AuthoringSessionList, AuthoringSessionSelect, AuthoringWorldSelect } from "../features/authoring/AuthoringConversation";
import { useAuthoringWorkspace } from "../features/authoring/context";

export function AuthoringPage() {
  const workspace = useAuthoringWorkspace();
  const session = workspace.detail.data?.session.world_id === workspace.target.worldId ? workspace.detail.data.session : undefined;
  if (!workspace.enabled) return <p>创作助手仅供作者使用。</p>;
  return <main className="authoring-page" aria-label="创作助手对话页面">
    <aside className="authoring-page-sidebar" aria-label="世界与会话"><AuthoringWorldSelect /><div className="authoring-desktop-sessions"><AuthoringSessionList /></div><div className="authoring-mobile-sessions"><AuthoringSessionSelect /></div></aside>
    <section className="authoring-chat-main"><header className="authoring-chat-header"><div className="authoring-chat-title"><h1>{session?.title ?? "新会话"}</h1></div><AuthoringEngine /><Button className="authoring-header-action button-ghost" onClick={workspace.showDrawer}>在侧栏打开</Button></header><AuthoringConversation withEngine={false} /></section>
  </main>;
}
