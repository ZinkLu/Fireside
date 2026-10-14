import { Badge } from "@fireside/ui";
import { Link, useParams } from "react-router";
import { useWork } from "../entities/works";
import { QueryState } from "../shared/ui/QueryState";

export function WorkPage() {
  const { workId = "" } = useParams();
  const work = useWork(workId);
  return <main className="page works-page"><QueryState q={work}>{({ work: item, versions }) => <>
    <header className="page-header"><h1 title={item.title}>{item.title}</h1><Link to="/works">返回作品库</Link></header><p className="page-description">{item.kind === "script" ? "剧本" : "模组"} · {versions.length} 个固定版本</p>
    {item.description ? <p className="work-description">{item.description}</p> : null}
    <section aria-label="作品版本"><div className="section-heading"><h2>版本</h2></div><div className="work-versions">{versions.map((version) => <article className="work-version-row" key={version.id}><div><h3><Link to={`/work-versions/${version.id}`}>版本 {version.number}</Link></h3><p className="muted">{new Date(version.created_at).toLocaleString("zh-CN")}{item.kind === "script" ? ` · ${String(version.acts_count)} 幕定稿记录` : " · 初始世界设定"}</p></div><Badge>{version.status === "withdrawn" ? "已撤回" : "已发布"}</Badge><Link className="button" to={`/work-versions/${version.id}`}>阅读 / 取用</Link></article>)}</div></section>
    <p className="muted">在世界或剧本的导出页选择此作品，发布新版本。已有版本的内容会保留。</p>
  </>}</QueryState></main>;
}
