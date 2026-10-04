import { canSee, terms, type Feature } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { useId, useState } from "react";
import { NavLink, Link, useLocation } from "react-router";
import { useChannel, useChannelUsage } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useWorld } from "../entities/world";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";

const PRIMARY_NAV: { to: string; label: string; feature?: Feature }[] = [
  { to: "", label: "创作舞台" },
  { to: "world", label: "世界与设定" },
  { to: "lines", label: terms.branch, feature: "lines" },
];
const TOOLS: { to: string; label: string; feature?: Feature }[] = [
  { to: "compare", label: terms.compare, feature: "compare" },
  { to: "insights", label: "故事诊断", feature: "insights" },
  { to: "assistant", label: "创作助手", feature: "agents" },
  { to: "agents", label: "角色配置", feature: "agents" },
  { to: "export", label: "导出", feature: "export" },
  { to: "settings", label: "剧本设置", feature: "channelSettings" },
];
export function ChannelTopBar() {
  const { channelId, viewMode } = useChannelScope();
  const location = useLocation();
  const [expandedPath, setExpandedPath] = useState<string | null>(null);
  const toolsId = useId();
  const toolsOpen = expandedPath === location.pathname;
  const channel = useChannel(channelId).data;
  const world = useWorld(channel?.world_id).data;
  const showUsage = canSee(viewMode, "usage");
  const usage = useChannelUsage(channelId, showUsage).data;
  const { usageCost } = useMoney();
  const visible = (item: { feature?: Feature }) => !item.feature || canSee(viewMode, item.feature);
  const destination = (to: string) => to === "assistant" ? `/assistant?world=${encodeURIComponent(channel?.world_id ?? "")}` : `/channels/${channelId}${to ? `/${to}` : ""}`;
  const availableTools = TOOLS.filter((item) => visible(item) && (item.to !== "assistant" || Boolean(channel?.world_id)));
  const activeTool = availableTools.find((item) => location.pathname === destination(item.to));
  return <header className="channel-topbar">
    <div className="channel-heading"><nav aria-label="面包屑">{canSee(viewMode, "study") ? <><Link to="/">书房</Link><Icon name="chevron" size={11} /></> : null}{world && world.name !== channel?.title ? <><span>{world.name}</span><Icon name="chevron" size={11} /></> : null}<strong>{channel?.title ?? "正在打开剧本…"}</strong></nav><div className="channel-meta">{showUsage ? <span>{terms.usageTotal} {usageCost(usage)}</span> : null}<span className="badge">{viewMode.kind === "author" ? terms.authorView : `${viewMode.displayName} · 角色视图`}</span></div></div>
    <nav className="channel-nav" aria-label="剧本内导航">
      {PRIMARY_NAV.filter(visible).map((item) => <NavLink key={item.to} end to={destination(item.to)}>{item.label}</NavLink>)}
      {availableTools.length ? <Button className={`channel-tools-toggle${activeTool ? " active" : ""}`} aria-expanded={toolsOpen} aria-controls={toolsId} onClick={() => { setExpandedPath(toolsOpen ? null : location.pathname); }}>{activeTool?.label ?? "更多工具"}<Icon name="chevron" size={13} /></Button> : null}
    </nav>
    <nav id={toolsId} className="channel-tools" aria-label="剧本辅助工具" hidden={!toolsOpen}>{availableTools.map((item) => <NavLink key={item.to} end to={destination(item.to)} onClick={() => { setExpandedPath(null); }}>{item.label}</NavLink>)}</nav>
  </header>;
}
