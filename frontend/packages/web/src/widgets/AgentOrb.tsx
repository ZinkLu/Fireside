// 全局 Agent 快捷入口：书房桌面悬浮，剧本桌面由侧栏承接，手机放在应用顶栏，避免遮挡正文。
// 它只是捷径：创作助手在侧栏，席位与 Agent 在剧本设置，调用记录在剧本侧栏；这里的名称都取自模块登记表。
import { Button } from "@fireside/ui";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useMatch } from "react-router";
import { APP_MODULES, STORY_MODULES, STORY_SETTINGS_SECTIONS, storyPath, storySettingsPath } from "../shared/modules";
import { useAuthoring } from "../features/authoring/context";
import { Icon } from "../shared/ui/Icon";
import "./agentOrb.css";

export function AgentOrb({ placement = "floating" }: { placement?: "floating" | "header" }) {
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
    <div className={`agent-orb-root is-${placement}`} ref={root}>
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
            <Icon name="spark" size={16} />{APP_MODULES.assistant.label}
          </Button>
          {channelId ? (
            <>
              <Link to={storySettingsPath(channelId, "cast")} onClick={() => { setOpen(false); }}><Icon name="settings" size={16} />{STORY_SETTINGS_SECTIONS.cast.label}</Link>
              <Link to={storyPath(channelId, "traces")} onClick={() => { setOpen(false); }}><Icon name="clock" size={16} />{STORY_MODULES.traces.label}</Link>
            </>
          ) : null}
        </nav>
      ) : null}
    </div>
  );
}
