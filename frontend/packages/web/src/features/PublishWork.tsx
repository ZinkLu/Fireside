import type { Act, Branch, WorkKind, WorkPublication, WorkSource, WorkVersion } from "@fireside/api-client";
import { Button, Collapsible, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useWorks } from "../entities/works";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { committedPublicationActs } from "./publicationSource";
import { APP_MODULES } from "../shared/modules";

export function PublishWork({ worldId, title, branches = [], acts = [], defaultBranch, allowScript = false }: {
  worldId: string; title: string; branches?: Branch[]; acts?: Act[]; defaultBranch?: string; allowScript?: boolean;
}) {
  const c = useClient();
  const navigate = useNavigate();
  const [kind, setKind] = useState<WorkKind>(allowScript ? "script" : "module");
  const [branch, setBranch] = useState(defaultBranch ?? branches.at(0)?.id ?? "");
  const [toAct, setToAct] = useState("");
  const [workId, setWorkId] = useState("");
  const [name, setName] = useState(title);
  const [description, setDescription] = useState("");
  const works = useWorks();
  const committed = committedPublicationActs(acts, branches.find((b) => b.id === branch));
  const endAct = committed.find((a) => a.id === toAct) ?? committed.at(-1);
  const existing = works.data?.find((w) => w.id === workId && w.kind === kind);
  const source: WorkSource = kind === "script" ? { branch_id: branch, to_act_id: endAct?.id } : { world_id: worldId };
  const publish = useAction(async () => {
    if (existing) return c.POST<WorkVersion>(`/works/${existing.id}/versions`, { body: source });
    const result = await c.POST<WorkPublication>("/works", { body: { kind, title: name.trim(), description: description.trim(), ...source } });
    return result.version;
  }, {
    invalidate: (version) => [qk.works(), qk.work(version.work_id)],
    onSuccess: (version) => { void navigate(`/work-versions/${version.id}`); },
    successText: "作品版本已发布",
  });
  const reason = kind === "script" && !endAct ? "请先定稿所选故事线的一幕" : !existing && !name.trim() ? "请输入作品名称" : undefined;
  return <section className="panel publication-panel">
    <div className="section-heading"><h2>发布到{APP_MODULES.works.label}</h2><Link to={APP_MODULES.works.to}>打开{APP_MODULES.works.label}</Link></div>
    <p className="muted">版本保存后内容固定，源资料和导出文件的后续变化不会改动它。发布、阅读和取用不产生花费。</p>
    <Collapsible summary="保存作品版本" unmountWhenClosed>
      <div className="stack">
        {allowScript ? <Field label="作品类型" hint={kind === "script" ? "保留截至所选定稿幕的历史；取用后继续下一幕。" : "保留世界初始设定；取用后从第一幕开局。"}><Select value={kind} disabled={publish.isPending} options={[{ value: "script", label: "剧本" }, { value: "module", label: "模组" }]} onChange={(value) => { setKind(value); setWorkId(""); }} /></Field> : <p className="muted">模组保留世界初始设定；取用后从第一幕开局。</p>}
        {kind === "script" ? <div className="form-grid">
          <Field label="故事线"><Select value={branch} options={branches.map((b) => ({ value: b.id, label: b.name }))} disabled={publish.isPending} onChange={(value) => { setBranch(value); setToAct(""); }} /></Field>
          <Field label="截至定稿幕"><Select value={endAct?.id ?? ""} placeholder={committed.length ? undefined : "暂无已定稿幕"} options={committed.map((a) => ({ value: a.id, label: `第 ${String(a.depth)} 幕 · ${a.title ?? "未命名幕"}` }))} disabled={publish.isPending || !committed.length} onChange={setToAct} /></Field>
        </div> : null}
        <QueryState q={works} loading="正在加载作品库…">{(items) => <Field label="保存到"><Select value={existing?.id ?? ""} placeholder="新作品 · 版本 1" options={items.filter((w) => w.kind === kind).map((w) => ({ value: w.id, label: `${w.title} · 新版本` }))} onChange={setWorkId} disabled={publish.isPending} /></Field>}</QueryState>
        {!existing ? <><Field label="作品名称"><TextInput value={name} onChange={setName} disabled={publish.isPending} maxLength={200} /></Field><Field label="作品说明（可选）"><TextArea value={description} onChange={setDescription} disabled={publish.isPending} /></Field></> : <p>将保存为《{existing.title}》的新版本，已有版本会保留。</p>}
        <p className="muted">阅读正文仅包含公开内容，不显示主持资料、秘密设定、私下交谈、作者批注或花费记录。取用后的完整资料仍受角色知晓范围约束。</p>
        <div className="toolbar"><Button className="button-primary" loading={publish.isPending} disabled={Boolean(reason) || works.isPending || works.isError} disabledReason={reason} onClick={() => { publish.mutate(); }}>发布固定版本</Button></div>
      </div>
    </Collapsible>
  </section>;
}
