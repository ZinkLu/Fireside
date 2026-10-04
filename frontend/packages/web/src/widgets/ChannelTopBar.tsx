import { canSee, terms, type Feature } from "@fireside/domain";
import { NavLink, Link } from "react-router";
import { useChannel, useChannelUsage } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useWorld } from "../entities/world";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";

const NAV: { to: string; label: string; feature?: Feature }[] = [
  { to: "", label: "创作舞台" },
  { to: "lines", label: terms.branch, feature: "lines" },
  { to: "compare", label: terms.compare, feature: "compare" },
  { to: "world", label: "世界与设定" },
  { to: "insights", label: "故事诊断", feature: "insights" },
  { to: "assistant", label: "创作助手", feature: "agents" },
  { to: "agents", label: "角色配置", feature: "agents" },
  { to: "export", label: "导出", feature: "export" },
  { to: "settings", label: "剧本设置", feature: "channelSettings" },
];
export function ChannelTopBar() {
  const { channelId, viewMode } = useChannelScope();
  const channel = useChannel(channelId).data;
  const world = useWorld(channel?.world_id).data;
  const showUsage = canSee(viewMode, "usage");
  const usage = useChannelUsage(channelId, showUsage).data;
  const { usageCost } = useMoney();
  return <header className="channel-topbar"><div className="channel-heading"><nav aria-label="面包屑">{canSee(viewMode, "study") ? <><Link to="/">书房</Link><Icon name="chevron" size={11} /></> : null}{world ? <><span>{world.name}</span><Icon name="chevron" size={11} /></> : null}<strong>{channel?.title ?? "正在打开剧本…"}</strong></nav><div className="channel-meta">{showUsage ? <span>{terms.usageTotal} {usageCost(usage)}</span> : null}<span className="badge">{viewMode.kind === "author" ? terms.authorView : `${viewMode.displayName} · 你在演`}</span></div></div><nav className="channel-nav" aria-label="剧本内导航">{NAV.filter((n) => (!n.feature || canSee(viewMode, n.feature)) && (n.to !== "assistant" || Boolean(channel?.world_id))).map((n) => <NavLink key={n.to} end to={n.to === "assistant" ? `/assistant?world=${encodeURIComponent(channel?.world_id ?? "")}` : `/channels/${channelId}${n.to ? `/${n.to}` : ""}`}>{n.label}</NavLink>)}</nav></header>;
}
