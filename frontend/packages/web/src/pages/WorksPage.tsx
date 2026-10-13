import type { WorkKind } from "@fireside/api-client";
import { Button, Select } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useWorks } from "../entities/works";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import { APP_MODULES, STORY_MODULES, WORLD_EXPORT_PAGE } from "../shared/modules";

export function WorksPage() {
  const works = useWorks();
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<WorkKind | "all">("all");
  const query = search.trim().toLocaleLowerCase();
  return <main className="page works-page">
    <header className="page-header"><div><h1>{APP_MODULES.works.label}</h1><p className="page-description">{APP_MODULES.works.description}。剧本在剧本的「{STORY_MODULES.export.label}」里发布，模组在世界页的「{WORLD_EXPORT_PAGE.label}」里发布。</p></div><Link to="/">返回{APP_MODULES.home.label}</Link></header>
    <p className="page-description">保存的作品版本位于当前工作空间，可阅读公开正文，或取用为独立世界与剧本。</p>
    <div className="library-search-row"><SearchField value={search} onChange={setSearch} label="搜索作品" placeholder="搜索作品…" /><Select value={kind} options={[{ value: "all", label: "全部类型" }, { value: "script", label: "剧本" }, { value: "module", label: "模组" }]} onChange={setKind} aria-label="作品类型" /></div>
    <QueryState q={works}>{(items) => {
      const visible = items.filter((work) => (kind === "all" || work.kind === kind) && `${work.title} ${work.description}`.toLocaleLowerCase().includes(query));
      return visible.length ? <div className="story-list">{visible.map((work) => <Link className="story-row" key={work.id} to={`/works/${work.id}`}><span className="story-row-title"><strong>{work.title}</strong><small>{work.kind === "script" ? "剧本" : "模组"} · {work.versions_count} 个固定版本{work.description ? ` · ${work.description}` : ""}</small></span><Icon name="arrow" size={17} /></Link>)}</div> : <section className="empty-state compact"><h2>{items.length ? "没有匹配的作品" : "暂无作品"}</h2>{items.length ? <Button onClick={() => { setSearch(""); setKind("all"); }}>清空筛选</Button> : <><p>在剧本或世界的导出页保存作品版本，就会出现在这里。</p><div className="toolbar"><Link className="button" to="/?view=stories">打开全部剧本</Link><Link className="button button-ghost" to="/?view=worlds">打开我的世界</Link></div></>}</section>;
    }}</QueryState>
  </main>;
}
