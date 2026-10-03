import type { ChannelSummary, WorldSummary } from "@fireside/api-client";
import { Button, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useChannels } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useSamples, useWorlds } from "../entities/world";
import { InstallSampleButton } from "../features/installSample";
import { NewStoryWizard } from "../features/NewStoryWizard";
import { NewWorldDialog } from "../features/authoring/NewWorldDialog";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";

function WorldCover({ world, index }: { world: WorldSummary; index: number }) {
  return <Link to={`/worlds/${world.id}`} className={`world-cover cover-${String(index % 4)}`} aria-label={`翻看世界：${world.name}`}>
    <div className="cover-corner">F / {String(index + 1).padStart(2, "0")}</div>
    <div className="cover-orbit" aria-hidden="true"><i /><i /><i /><span /></div>
    <div className="cover-title"><strong>{world.name}</strong><span>世界</span></div>
    <div className="cover-bottom"><span>{world.origin.kind === "sample" ? "示例世界" : world.origin.kind === "imported" ? "导入世界" : "原创世界"}</span><Icon name="arrow" size={16} /></div>
  </Link>;
}

function StoryRow({ channel, worldName }: { channel: ChannelSummary; worldName?: string }) {
  const { usageCost } = useMoney();
  return <Link className="story-row" to={`/channels/${channel.id}`}>
    <span className="story-icon"><Icon name="book" size={20} /></span>
    <span className="story-row-title"><strong>{channel.title}</strong><small>{worldName ?? "我的世界"} · {channel.permissions.preset === "trpg" ? "跑团" : "编剧"}写法</small></span>
    <span className="story-row-progress">{channel.canon_depth > 0 ? `正传 · 第 ${String(channel.canon_depth)} 幕` : "等待第一幕"}<small>{channel.branch_count} 条故事线</small></span>
    <span className="story-row-cost">{usageCost(channel.usage)}<small>累计花费</small></span>
    <span className="badge">{channel.status === "completed" ? "已完结" : "创作中"}</span><Icon name="arrow" size={17} />
  </Link>;
}

export function StudyPage() {
  const [params, setParams] = useSearchParams();
  const worlds = useWorlds();
  const channels = useChannels();
  const samples = useSamples();
  const [search, setSearch] = useState("");
  const [creatingWorld, setCreatingWorld] = useState(false);
  const view = params.get("view") ?? "all";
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
  const latest = stories.at(0);
  const latestWorld = allWorlds.find((w) => w.id === latest?.world_id);

  return <main className="study-page">
    <header className="page-header study-header"><div><h1>{view === "worlds" ? "我的世界" : view === "stories" ? "全部剧本" : "书房"}</h1></div><div className="toolbar"><Button onClick={() => { setCreatingWorld(true); }}><Icon name="world" size={17} />新建世界</Button><Button className="button-primary" onClick={() => { openWizard(); }}><Icon name="plus" size={17} />新建剧本</Button></div></header>
    {view === "all" && !query ? <section className="study-feature">
      <div className="feature-copy"><span className="feature-kicker"><span className="live-dot" />{latest ? "最近剧本" : "新建剧本"}</span><h2>{latest?.title ?? "暂无剧本"}</h2><p>{latest ? latestWorld?.name ?? "" : "选择世界和角色，创建剧本。"}</p><div className="feature-actions">{latest ? <Link className="button button-primary" to={`/channels/${latest.id}`}>继续创作<Icon name="arrow" size={16} /></Link> : <Button className="button-primary" onClick={() => { openWizard(); }}>新建剧本<Icon name="arrow" size={16} /></Button>}{latest ? <span>{`正传 ${String(latest.canon_depth)} 幕 · ${String(latest.branch_count)} 条故事线`}</span> : null}</div></div>
      <div className="feature-art" aria-hidden="true"><div className="art-window"><div className="art-sun" /><div className="art-hill hill-back" /><div className="art-hill hill-front" /><div className="art-water" /></div><span className="art-star">✧</span></div>
    </section> : null}
    <div className="library-toolbar"><div className="library-tabs" aria-label="书房分类">{[{ key: "all", label: "全部创作" }, { key: "worlds", label: "世界" }, { key: "stories", label: "剧本" }].map((item) => <Link key={item.key} className={view === item.key ? "active" : ""} to={item.key === "all" ? "/" : `/?view=${item.key}`} aria-current={view === item.key ? "page" : undefined}>{item.label}{item.key === "worlds" ? <small>{allWorlds.length}</small> : item.key === "stories" ? <small>{stories.length}</small> : null}</Link>)}</div><label className="library-search"><Icon name="search" size={16} /><TextInput type="search" value={search} onChange={(value) => { setSearch(value); }} placeholder="搜索世界与剧本…" aria-label="搜索世界与剧本" /></label></div>
    {view !== "stories" ? <section><div className="section-heading"><h2>我的世界 <small>{allWorlds.length} 个世界</small></h2><Link to="/import" className="text-link"><Icon name="upload" size={14} />导入世界</Link></div><QueryState q={worlds}>{() => filteredWorlds.length ? <div className="world-grid">{filteredWorlds.map((w, index) => <article className="world-card" key={w.id}><WorldCover world={w} index={index} /><div className="world-card-content"><div className="world-card-title"><Link to={`/worlds/${w.id}`}>{w.name}</Link><span>{w.stats?.channels ?? 0} 部剧本</span></div><p>{w.description?.trim() ? w.description : "暂无描述"}</p><div className="world-card-footer"><span>{w.stats?.characters ?? 0} 位角色<i />{w.stats?.facts ?? 0} 条设定</span><Button className="icon-button" onClick={() => { openWizard(w.id); }} aria-label={`在${w.name}新建剧本`} title="在此世界新建剧本"><Icon name="plus" size={16} /></Button></div></div></article>)}</div> : <div className="empty-state"><Icon name="world" size={30} /><h3>{query ? "没有找到这个世界" : "暂无世界"}</h3><p>{query ? "试试另一个名字，或者清空搜索。" : "可以新建世界，或安装下方的示例世界。"}</p>{!query ? <Button onClick={() => { setCreatingWorld(true); }}>新建世界<Icon name="plus" size={15} /></Button> : null}</div>}</QueryState></section> : null}
    {view !== "worlds" ? <section><div className="section-heading"><h2>{view === "stories" ? "全部剧本" : "最近剧本"}</h2>{view === "all" && stories.length > 3 ? <Link to="/?view=stories">查看全部 →</Link> : null}</div><QueryState q={channels}>{() => filteredStories.length ? <div className="story-list">{(view === "all" ? filteredStories.slice(0, 3) : filteredStories).map((channel) => <StoryRow key={channel.id} channel={channel} worldName={allWorlds.find((w) => w.id === channel.world_id)?.name} />)}</div> : <div className="empty-state compact"><Icon name="book" size={25} /><p>{query ? "没有匹配的剧本，试试另一个关键词。" : "暂无剧本。"}</p></div>}</QueryState></section> : null}
    {view !== "stories" && !query ? <section className="samples-section"><div className="section-heading"><h2>示例世界</h2></div><QueryState q={samples}>{(ss) => <div className="sample-grid">{ss.map((sample) => <article className="sample-card" key={sample.name}><div className="sample-icon"><Icon name="spark" size={23} /></div><div><h3>{sample.title}</h3><p>{sample.description}</p>{sample.detail ? <small>{sample.detail}</small> : null}<InstallSampleButton sample={sample} /></div></article>)}</div>}</QueryState></section> : null}
    {creatingWorld ? <NewWorldDialog onClose={() => { setCreatingWorld(false); }} /> : null}
    {wizardOpen ? <NewStoryWizard open onClose={closeWizard} presetWorldId={presetWorld} /> : null}
  </main>;
}
