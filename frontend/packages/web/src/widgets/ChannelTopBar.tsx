import { canSee, terms } from "@fireside/domain";
import { Link, useLocation } from "react-router";
import { APP_MODULES, STORY_MODULE_KEYS, STORY_MODULES, storyModule, storyModuleOf, storyPath, type StoryModuleKey } from "../shared/modules";
import { useChannel, useChannelUsage } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useWorld } from "../entities/world";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";

/** 剧本顶栏：剧本内的全部模块都在这里，左边是创作流程，右边是管理；没有收进下拉的入口。 */
export function ChannelTopBar() {
  const { channelId, viewMode } = useChannelScope();
  const location = useLocation();
  const channel = useChannel(channelId).data;
  const world = useWorld(channel?.world_id).data;
  const showUsage = canSee(viewMode, "usage");
  const usage = useChannelUsage(channelId, showUsage).data;
  const { usageCost } = useMoney();
  const visible = STORY_MODULE_KEYS.filter((key) => {
    const { feature } = storyModule(key);
    return !feature || canSee(viewMode, feature);
  });
  const current = storyModuleOf(location.pathname.slice(`/channels/${channelId}`.length).replace(/^\//, "").split("/")[0] ?? "");
  const link = (key: StoryModuleKey) => {
    const active = current === key;
    return <Link key={key} className={active ? "active" : undefined} aria-current={active ? "page" : undefined} title={STORY_MODULES[key].description} to={storyPath(channelId, key)}>{STORY_MODULES[key].label}</Link>;
  };
  const manage = visible.filter((key) => STORY_MODULES[key].group === "管理");
  return <header className="channel-topbar">
    <div className="channel-heading"><nav aria-label="面包屑">{canSee(viewMode, "study") ? <><Link to={APP_MODULES.home.to}>{APP_MODULES.home.label}</Link><Icon name="chevron" size={11} /></> : null}{world && world.name !== channel?.title ? <>{viewMode.kind === "author" ? <Link to={`/worlds/${world.id}`}>{world.name}</Link> : <span>{world.name}</span>}<Icon name="chevron" size={11} /></> : null}<strong>{channel?.title ?? "正在打开剧本…"}</strong></nav><div className="channel-meta">{showUsage ? <span>{terms.usageTotal} {usageCost(usage)}</span> : null}<span className="badge">{viewMode.kind === "author" ? terms.authorView : `${viewMode.displayName} · 角色视图`}</span></div></div>
    <nav className="channel-nav" aria-label="剧本内导航">
      <div className="channel-nav-group" role="group" aria-label="创作">{visible.filter((key) => STORY_MODULES[key].group === "创作").map(link)}</div>
      {manage.length ? <div className="channel-nav-group is-manage" role="group" aria-label="管理">{manage.map(link)}</div> : null}
    </nav>
  </header>;
}
