import type { ChannelSummary, WorldSummary } from "@fireside/api-client";
import { Button, Collapsible } from "@fireside/ui";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { readStoryRoute } from "../shared/view/lastRoute";
import { viewStore } from "../shared/view/viewStore";
import { useChannels } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useSamples, useWorlds } from "../entities/world";
import { InstallSampleButton } from "../features/installSample";
import { NewStoryWizard } from "../features/NewStoryWizard";
import { NewWorldDialog } from "../features/authoring/NewWorldDialog";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import { APP_MODULES, WORLD_TABS } from "../shared/modules";
import { LibraryCover } from "./LibraryCover";
import "./library.css";

function StoryBook({ channel, worldName, featured = false }: { channel: ChannelSummary; worldName?: string; featured?: boolean }) {
  const { usageCost } = useMoney();
  const mode = viewStore.viewOf(channel.id);
  const route = readStoryRoute(sessionStorage, channel.id, mode.kind === "seat" ? mode.seatId : "author");
  const progress = channel.canon_depth > 0 ? `正传第 ${String(channel.canon_depth)} 幕` : "等待第一幕";
  return <article className={`library-book${featured ? " is-current" : ""}`}>
    <Link className="library-book-cover" to={route}>
      <LibraryCover worldId={channel.world_id} targetId={channel.id} kind="channel" />
      <div className="library-book-label"><span className="library-book-kind">剧本{channel.status === "completed" ? " / 已完结" : ""}</span><h3>{channel.title}</h3>{worldName ? <span className="library-book-world">{worldName}</span> : null}</div>
      <span className="library-book-spine" aria-hidden="true" />
    </Link>
    <div className="library-book-detail"><div><span>{progress}</span><small>{channel.branch_count} 条故事线<span>累计 {usageCost(channel.usage)}</span></small></div>{featured ? <Link className="button button-primary" to={route}>继续创作</Link> : null}</div>
  </article>;
}

function WorldDocument({ world, compact, onNewStory }: { world: WorldSummary; compact: boolean; onNewStory: () => void }) {
  return <article className={`library-document${compact ? " is-compact" : ""}`}>
    <Link to={`/worlds/${world.id}`} className="library-document-content">
      <LibraryCover worldId={world.id} targetId={world.id} kind="world" />
      <div className="library-document-copy"><span className="library-document-kind">世界设定</span><h3>{world.name}</h3>{world.description?.trim() ? <span className="library-document-description">{world.description}</span> : null}</div>
    </Link>
    <div className="library-document-footer"><span className="library-document-stats"><span>{world.stats?.characters ?? 0} 位角色</span><span>{world.stats?.facts ?? 0} 条设定</span><span>{world.stats?.channels ?? 0} 部剧本</span></span>{compact ? <Link className="text-link" to={`/worlds/${world.id}`} aria-label={`打开世界：${world.name}`}>打开世界<Icon name="chevron" size={13} /></Link> : <Button className="button-ghost" onClick={onNewStory} aria-label={`在${world.name}新建剧本`}><Icon name="plus" size={15} />新建剧本</Button>}</div>
  </article>;
}

export function StudyPage() {
  const [params, setParams] = useSearchParams();
  const worlds = useWorlds();
  const channels = useChannels();
  const samples = useSamples();
  const [search, setSearch] = useState("");
  const [creatingWorld, setCreatingWorld] = useState(false);
  const requestedView = params.get("view");
  const view = requestedView === "worlds" || requestedView === "stories" ? requestedView : "all";
  const samplesRef = useRef<HTMLDivElement>(null);
  const showSamples = view === "worlds" && params.get("samples") === "1";
  useEffect(() => {
    if (showSamples && worlds.isSuccess && samples.isSuccess) samplesRef.current?.scrollIntoView({ block: "start" });
  }, [showSamples, worlds.isSuccess, samples.isSuccess]);
  const wizardOpen = params.get("new") === "1";
  const presetWorld = params.get("world") ?? undefined;
  const openWizard = (worldId?: string) => {
    const next = new URLSearchParams(params); next.set("new", "1"); if (worldId) next.set("world", worldId); else next.delete("world"); setParams(next);
  };
  const closeWizard = () => { const next = new URLSearchParams(params); next.delete("new"); next.delete("world"); setParams(next); };
  const allWorlds = worlds.data ?? [];
  const stories = (channels.data ?? []).filter((c) => c.status !== "archived").sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const query = search.trim().toLocaleLowerCase();
  const filteredWorlds = allWorlds.filter((w) => `${w.name} ${w.description ?? ""}`.toLocaleLowerCase().includes(query));
  const filteredStories = stories.filter((s) => `${s.title} ${allWorlds.find((w) => w.id === s.world_id)?.name ?? ""}`.toLocaleLowerCase().includes(query));
  const resumeStory = view === "all" && !query ? stories.find((story) => story.status === "active") : undefined;
  const otherStories = filteredStories.filter((story) => story.id !== resumeStory?.id);
  const visibleStories = view === "all" && !query ? otherStories.slice(0, resumeStory ? 2 : 3) : otherStories;
  const searchLabel = view === "worlds" ? "搜索世界" : view === "stories" ? "搜索剧本" : "搜索世界与剧本";
  const module = APP_MODULES[view === "worlds" ? "worlds" : view === "stories" ? "stories" : "home"];
  const title = module.label;

  return <main className={`study-page study-view-${view}`}>
    <header className="page-header study-header"><div><h1>{title}</h1><p className="library-intro">{module.description}</p></div><div className="toolbar">{view === "worlds" ? <><Link className="button button-ghost" to={APP_MODULES.import.to}><Icon name="upload" size={16} />{APP_MODULES.import.label}</Link><Button className="button-primary" onClick={() => { setCreatingWorld(true); }}><Icon name="plus" size={17} />新建世界</Button></> : <Button className={resumeStory ? "" : "button-primary"} onClick={() => { openWizard(); }}><Icon name="plus" size={17} />新建剧本</Button>}</div></header>
    <div className="library-search-row"><SearchField value={search} onChange={setSearch} label={searchLabel} placeholder={`${searchLabel}…`} />{query ? <Button className="button-ghost" onClick={() => { setSearch(""); }}>清空</Button> : null}</div>
    {view !== "worlds" ? <section className="study-stories" aria-label={view === "stories" ? APP_MODULES.stories.label : "最近的剧本"}>
      {view === "all" ? <div className="section-heading"><h2>{query ? APP_MODULES.stories.label : "最近的剧本"}</h2><Link className="text-link" to={APP_MODULES.stories.to}>全部剧本<Icon name="chevron" size={13} /></Link></div> : null}
      <QueryState q={channels}>{() => filteredStories.length ? <>
        <div className="library-books">{resumeStory ? <StoryBook channel={resumeStory} worldName={allWorlds.find((w) => w.id === resumeStory.world_id)?.name} featured /> : null}{visibleStories.map((channel) => <StoryBook key={channel.id} channel={channel} worldName={allWorlds.find((w) => w.id === channel.world_id)?.name} />)}</div>
      </> : <div className="empty-state compact"><h2>{query ? "没有匹配的剧本" : "暂无剧本"}</h2>{query ? <Button onClick={() => { setSearch(""); }}>清空搜索</Button> : <p>新建剧本开始创作，或<Link to="/?view=worlds&samples=1">使用示例世界</Link>。</p>}</div>}</QueryState>
    </section> : null}
    {view !== "stories" ? <section className="study-worlds" aria-label={APP_MODULES.worlds.label}>
      {view === "all" ? <div className="section-heading"><h2>{APP_MODULES.worlds.label}</h2><Link className="text-link" to={APP_MODULES.worlds.to}>全部世界<Icon name="chevron" size={13} /></Link></div> : null}
      <QueryState q={worlds}>{() => filteredWorlds.length ? <div className="library-documents">{(view === "all" && !query ? filteredWorlds.slice(0, 3) : filteredWorlds).map((world) => <WorldDocument key={world.id} world={world} compact={view === "all"} onNewStory={() => { openWizard(world.id); }} />)}</div> : <div className="empty-state compact"><h2>{query ? "没有匹配的世界" : "暂无世界"}</h2>{query ? <Button onClick={() => { setSearch(""); }}>清空搜索</Button> : <Button onClick={() => { setCreatingWorld(true); }}>新建世界<Icon name="plus" size={15} /></Button>}</div>}</QueryState>
    </section> : null}
    {view !== "all" && !query ? <p className="library-cover-help">设置封面：在所属世界的「{WORLD_TABS.media.label}」中打开图片，通过「使用素材」选择世界或剧本与「封面」，再应用素材。</p> : null}
    {view === "all" && !query ? <div className="study-library-footer"><Link className="text-link" to="/?view=worlds&samples=1">浏览示例世界<Icon name="chevron" size={13} /></Link></div> : null}
    {view === "worlds" && !query ? <div ref={samplesRef}><Collapsible key={params.get("samples") ?? "default"} className="samples-section" summary="示例世界" defaultOpen={showSamples}>
      <QueryState q={samples}>{(ss) => ss.length ? <div className="sample-grid">{ss.map((sample) => <article className="sample-card" key={sample.name}><h3>{sample.title}</h3><p>{sample.description}</p>{sample.detail ? <small>{sample.detail}</small> : null}<InstallSampleButton sample={sample} /></article>)}</div> : <p className="muted">暂无示例世界。</p>}</QueryState>
    </Collapsible></div> : null}
    {creatingWorld ? <NewWorldDialog onClose={() => { setCreatingWorld(false); }} /> : null}
    {wizardOpen ? <NewStoryWizard open onClose={closeWizard} presetWorldId={presetWorld} /> : null}
  </main>;
}
