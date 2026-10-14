import { canSee, terms } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { useEffect } from "react";
import { Link, useLocation } from "react-router";
import { useChannelUsage } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useAuthoring } from "../features/authoring/context";
import { useActiveStory } from "../features/themes/activeTheme";
import { APP_MODULES, STORY_MODULE_KEYS, STORY_MODULES, storyModule, storyModuleOf, storyPath, type StoryModuleKey } from "../shared/modules";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";
import { useShellSlots } from "../shared/view/shellSlots";
import { ViewIndicator } from "./ViewIndicator";

/** Rendered through the shell slot, retaining the story's viewer and client context. */
export function StorySidebar({ indexRef }: { indexRef: (node: HTMLDivElement | null) => void }) {
  const { channelId, viewMode } = useChannelScope();
  const location = useLocation();
  const active = useActiveStory();
  const openAssistant = useAuthoring();
  const { closeNavigation } = useShellSlots();
  const showUsage = canSee(viewMode, "usage");
  const usage = useChannelUsage(channelId, showUsage).data;
  const { usageCost } = useMoney();
  const current = storyModuleOf(location.pathname.slice(`/channels/${channelId}`.length).replace(/^\//, "").split("/")[0]);
  const visible = STORY_MODULE_KEYS.filter(key => { const { feature } = storyModule(key); return !feature || canSee(viewMode, feature); });
  const manage = visible.filter(key => STORY_MODULES[key].group === "管理");
  useEffect(() => {
    document.title = active?.identity ? `${active.identity.title} · ${STORY_MODULES[current ?? "stage"].label} · Fireside` : "Fireside";
    return () => { document.title = "Fireside"; };
  }, [active?.identity, current]);
  const link = (key: StoryModuleKey) => <Link key={key} onClick={closeNavigation} to={storyPath(channelId, key)} className={current === key ? "active" : undefined} aria-current={current === key ? "page" : undefined} title={STORY_MODULES[key].description}>{STORY_MODULES[key].label}</Link>;
  return <nav className="story-sidebar" aria-label="剧本导航">
    <div className="primary-nav" role="group" aria-label="创作">{visible.filter(key => STORY_MODULES[key].group === "创作").map(link)}</div>
    <div className="story-index-slot" ref={indexRef} />
    <div className="sidebar-bottom">
      {manage.length ? <div className="primary-nav story-management" role="group" aria-label="管理">{manage.map(link)}</div> : null}
      <div className="story-sidebar-info">{showUsage ? <span>{terms.usageTotal} {usageCost(usage)}</span> : null}
        {viewMode.kind === "author" ? <span>{terms.authorView}</span> : <ViewIndicator channelId={channelId} />}
      </div>
      {viewMode.kind === "author" ? <Button className="story-assistant" onClick={() => { closeNavigation(); openAssistant(); }}><Icon name="spark" size={16} />{APP_MODULES.assistant.label}</Button> : null}
    </div>
  </nav>;
}
