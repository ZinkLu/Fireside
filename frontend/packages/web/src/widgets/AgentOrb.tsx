// 全局 Agent 悬浮球（D-059）：右下角常驻入口，点击展开菜单。
// Agent 能力是全局的，不隶属某个页面：创作助手随处可开，剧本内的阵容（Agent 档案）与演出记录按当前剧本直达。
import { Button } from "@fireside/ui";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useMatch } from "react-router";
import { useAuthoring } from "../features/authoring/context";
import { Icon } from "../shared/ui/Icon";
import "./agentOrb.css";

export function AgentOrb() {
  const openAssistant = useAuthoring();
  const channelMatch = useMatch("/channels/:channelId/*");
  // The assistant page is the orb's own destination; there the orb would only cover the composer.
  const onAssistant = useMatch("/assistant") !== null;
  const menuId = useId();
  const channelId = channelMatch?.params.channelId;
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    const onPointerDown = (e: PointerEvent) => {
      if (root.current && e.target instanceof Node && !root.current.contains(e.target)) setOpen(false);
    };
    window.addEventListener("keydown", close);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", close);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);
  if (onAssistant) return null;
  return (
    <div className="agent-orb-root" ref={root}>
      <Button
        className="agent-orb"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={open ? "收起 Agent 菜单" : "打开 Agent 菜单"}
        onClick={() => { setOpen(!open); }}
      >
        <Icon name="spark" size={22} />
      </Button>
      {open ? (
        <nav id={menuId} className="agent-orb-menu" aria-label="Agent 菜单">
          <Button onClick={() => { setOpen(false); openAssistant(); }}>
            <Icon name="spark" size={16} />创作助手
          </Button>
          {channelId ? (
            <>
              <Link to={`/channels/${channelId}/settings?section=cast`} onClick={() => { setOpen(false); }}><Icon name="settings" size={16} />阵容与 Agent 档案</Link>
              <Link to={`/channels/${channelId}/traces`} onClick={() => { setOpen(false); }}><Icon name="clock" size={16} />演出记录</Link>
            </>
          ) : null}
        </nav>
      ) : null}
    </div>
  );
}
