import { canSee, terms, type Feature } from "@fireside/domain";
import { NavLink, Link } from "react-router";
import { useChannel, useChannelUsage } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useWorld } from "../entities/world";
import { useChannelScope } from "../shared/view/channelScope";

const NAV: { to: string; label: string; feature?: Feature }[] = [
  { to: "", label: "舞台" },
  { to: "lines", label: terms.branch, feature: "lines" },
  { to: "compare", label: terms.compare, feature: "compare" },
  { to: "insights", label: "诊断", feature: "insights" },
  { to: "agents", label: terms.agents, feature: "agents" },
  { to: "world", label: terms.world },
  { to: "export", label: "导出", feature: "export" },
  { to: "settings", label: "设置", feature: "channelSettings" },
];

export function ChannelTopBar() {
  const { channelId, viewMode } = useChannelScope();
  const channel = useChannel(channelId).data;
  const world = useWorld(channel?.world_id).data;
  const showUsage = canSee(viewMode, "usage");
  const usage = useChannelUsage(channelId, showUsage).data;
  const { money } = useMoney();
  return (
    <header>
      <nav aria-label="面包屑">
        {canSee(viewMode, "study") ? <Link to="/">书房</Link> : null}
        {world ? <> › <Link to={`/worlds/${world.id}`}>{world.name}</Link></> : null}
        {channel ? <> › {channel.title}</> : null}
      </nav>
      <nav aria-label="剧本内导航">
        {NAV.filter((n) => !n.feature || canSee(viewMode, n.feature)).map((n) => (
          <span key={n.to}>
            <NavLink end to={`/channels/${channelId}${n.to ? `/${n.to}` : ""}`}>
              {n.label}
            </NavLink>{" "}
          </span>
        ))}
      </nav>
      <div>
        {showUsage ? <span>{terms.usageTotal} {money(usage?.cost_usd_micros)}{"\u3000"}</span> : null}
        <span>{viewMode.kind === "author" ? terms.authorView : `${viewMode.displayName} · 你在演`}</span>
      </div>
    </header>
  );
}
