import type { WorkKind } from "@fireside/api-client";
import { Button, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useWorks } from "../entities/works";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";

export function WorksPage() {
  const works = useWorks();
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<WorkKind | "all">("all");
  const query = search.trim().toLocaleLowerCase();
  return <main className="page works-page">
    <header className="page-header"><h1>作品库</h1><Link to="/">返回书房</Link></header>
    <p className="page-description">保存的作品版本位于当前工作空间，可阅读公开正文，或取用为独立世界与剧本。</p>
    <div className="library-search-row"><label className="fs-search-row"><Icon name="search" size={16} /><TextInput value={search} onChange={setSearch} type="search" placeholder="搜索作品…" aria-label="搜索作品" /></label><Select value={kind} options={[{ value: "all", label: "全部类型" }, { value: "script", label: "剧本" }, { value: "module", label: "模组" }]} onChange={setKind} aria-label="作品类型" /></div>
    <QueryState q={works}>{(items) => {
      const visible = items.filter((work) => (kind === "all" || work.kind === kind) && `${work.title} ${work.description}`.toLocaleLowerCase().includes(query));
      return visible.length ? <div className="story-list">{visible.map((work) => <Link className="story-row" key={work.id} to={`/works/${work.id}`}><span className="story-row-title"><strong>{work.title}</strong><small>{work.kind === "script" ? "剧本" : "模组"} · {work.versions_count} 个固定版本{work.description ? ` · ${work.description}` : ""}</small></span><Icon name="arrow" size={17} /></Link>)}</div> : <section className="empty-state compact"><h2>{items.length ? "没有匹配的作品" : "暂无作品"}</h2>{items.length ? <Button onClick={() => { setSearch(""); setKind("all"); }}>清空筛选</Button> : <><p>在剧本或世界的导出页保存作品版本，就会出现在这里。</p><div className="toolbar"><Link className="button" to="/?view=stories">打开全部剧本</Link><Link className="button button-ghost" to="/?view=worlds">打开我的世界</Link></div></>}</section>;
    }}</QueryState>
  </main>;
}
