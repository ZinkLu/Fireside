import type { Branch, ExportFormat, ExportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Field, Select, Toggle, Collapsible } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { useChannel, useTimeline } from "../entities/channel";
import { useWorld } from "../entities/world";
import { PublishWork } from "../features/PublishWork";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { STORY_MODULES, WORLD_EXPORT_PAGE, storyPath } from "../shared/modules";

const FORMATS: { value: ExportFormat; label: string; description: string }[] = [
  { value: "json", label: "JSON", description: "结构化数据" },
  { value: "markdown", label: "Markdown", description: "可编辑文本" },
  { value: "html", label: "HTML", description: "网页文件" },
  { value: "pdf", label: "PDF", description: "打印文件" },
  { value: "bundle", label: "ZIP 打包", description: "数据和素材" },
  { value: "foundry", label: "Foundry VTT", description: "虚拟桌面模组" },
];

function ExportForm({ worldId, branches, defaultBranch, allowScript }: { worldId: string; branches: Branch[]; defaultBranch?: string; allowScript: boolean }) {
  const c = useClient();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [kind, setKind] = useState<"script" | "module">(allowScript ? "script" : "module");
  const [branch, setBranch] = useState(defaultBranch ?? branches.at(0)?.id ?? "");
  const [format, setFormat] = useState<ExportFormat>("markdown");
  const [polish, setPolish] = useState(false);
  const [notes, setNotes] = useState(true);
  const [ooc, setOoc] = useState(false);
  const [privateScenes, setPrivateScenes] = useState(true);
  const [gmNotes, setGmNotes] = useState(true);
  const [usage, setUsage] = useState(true);
  const [media, setMedia] = useState<"" | "none" | "uploaded_only" | "all">("");
  const [previewReady, setPreviewReady] = useState(false);
  const [failedPreview, setFailedPreview] = useState(false);
  const jobId = params.get("job");
  const frame = useRef<HTMLIFrameElement>(null);
  const job = useQuery({
    queryKey: qk.exportJob(jobId ?? ""),
    queryFn: () => c.GET<ExportJob>(`/exports/${String(jobId)}`),
    enabled: Boolean(jobId),
    refetchInterval: (query) => ["queued", "rendering"].includes(query.state.data?.status ?? "") ? 1500 : false,
  });
  const start = useAction(() => c.POST<ExportJob>("/exports", {
    body: {
      kind, ...(kind === "script" ? { branch_id: branch } : { world_id: worldId }), format,
      options: { prose_polish: polish, include_author_notes: notes, include_ooc: ooc, reveal_private_scenes: privateScenes, gm_notes: gmNotes, include_usage: usage, include_media: media || null },
    },
  }), {
    onSuccess: (j) => {
      qc.setQueryData(qk.exportJob(j.id), j);
      setPreviewReady(false);
      setFailedPreview(false);
      setParams({ job: j.id }, { replace: true });
    },
  });
  const remove = useAction((id: string) => c.DELETE(`/exports/${id}`), { onSuccess: (_value, id) => {
    qc.removeQueries({ queryKey: qk.exportJob(id) }); setParams({}, { replace: true }); setPreviewReady(false); setFailedPreview(false);
  }, successText: "导出文件已删除" });
  const working = start.isPending || job.data?.status === "queued" || job.data?.status === "rendering";
  return (
    <div className="stack">
      <section className="panel">
        {allowScript ? <>
        <div className="section-heading"><div><h2>导出文件</h2></div></div>
        <Field label="内容类型" hint={kind === "script" ? "包含世界设定和所选故事线的演出内容。" : "包含人物、地点与世界设定，不包含演出内容。"}><Select value={kind} disabled={working} options={[{ value: "script", label: terms.exportScript }, { value: "module", label: terms.exportModule }]} onChange={setKind} /></Field>
        {kind === "script" ? <Field label="故事线" hint="默认选中正传；也可以导出其他任意一条故事线。"><Select value={branch} disabled={working} placeholder="选择故事线" options={branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === defaultBranch && b.name !== "正传" ? " · 正传" : ""}` }))} onChange={setBranch} /></Field> : null}
        </> : <p className="muted">包含人物、地点与世界设定，不包含演出内容。</p>}
        <div className={allowScript ? "settings-section" : undefined}>
        <Field label="导出格式"><Select value={format} disabled={working} options={FORMATS.map((f) => ({ value: f.value, label: `${f.label} · ${f.description}` }))} onChange={setFormat} /></Field>
        <Collapsible summary="内容与素材选项">
          <div className="stack">
            <Toggle checked={notes} onChange={setNotes} label="包含作者批注" />
            <Toggle checked={gmNotes} onChange={setGmNotes} label="包含只有主持人知道的设定" />
            <Toggle checked={privateScenes} onChange={setPrivateScenes} label="包含私下交谈内容" />
            <Toggle checked={ooc} onChange={setOoc} label="包含桌外讨论" />
            <Toggle checked={usage} onChange={setUsage} label="附上花费记录" />
            <Field label="随稿素材"><Select value={media} placeholder="按格式自动选择" options={[{ value: "all", label: "所有素材" }, { value: "uploaded_only", label: "只包含上传的素材" }, { value: "none", label: "不包含素材" }]} onChange={setMedia} /></Field>
          </div>
        </Collapsible>
        <Toggle checked={polish} onChange={setPolish} label="润色成连贯的散文" description="会调用文本服务并产生花费；故事内容仍来自你的设定与演出。" />
        <div className="toolbar export-actions"><Button className="button-primary" disabled={kind === "script" && !branch} loading={working} onClick={() => { start.mutate(); }}>生成 {FORMATS.find((f) => f.value === format)?.label}</Button></div>
        </div>
      </section>
      {jobId ? <QueryState q={job}>{(j) => <section className="panel" aria-live="polite">
        <div className="section-heading"><div><h2>{j.status === "ready" ? "导出完成" : j.status === "failed" ? "导出失败" : "正在生成文件"}</h2></div>{j.status === "ready" || j.status === "failed" ? <ConfirmButton danger loading={remove.isPending} confirmation="删除这次导出的文件和任务记录？原故事与世界设定会保留。" onConfirm={() => { remove.mutate(j.id); }}>删除导出</ConfirmButton> : null}</div>
        {j.status === "failed" ? <Banner tone="danger" action={!failedPreview ? <Button onClick={() => { setFailedPreview(true); }}>打开可打印预览</Button> : undefined}>{j.error?.message ?? "生成文件时出现问题。仍可尝试打开预览，或调整选项后重新生成。"}</Banner> : null}
        {j.status === "ready" || j.status === "failed" && failedPreview ? <>
          {j.status === "ready" && j.options?.prose_polish ? <p className="muted">此文件已进行文字润色。</p> : null}
          <div className="toolbar">{j.status === "ready" ? <a className="button-primary" href={c.url(`/exports/${j.id}/download`)} download>下载文件</a> : null}<Button disabled={!previewReady} onClick={() => frame.current?.contentWindow?.print()}>打印 / 存为 PDF</Button><a href={c.url(`/exports/${j.id}/preview`)} target="_blank" rel="noreferrer">在新窗口阅读</a><small className="muted">打印时可在浏览器中选择“存储为 PDF”。</small></div>
          <iframe key={j.id} ref={frame} className="export-preview" title="导出内容预览" src={c.url(`/exports/${j.id}/preview`)} width="100%" height="600" onLoad={() => { setPreviewReady(true); }} />
        </> : j.status === "failed" ? null : <p className="muted">完成后会自动显示预览；保留此页面地址可稍后查看。</p>}
      </section>}</QueryState> : null}
    </div>
  );
}

export function ChannelExportPage() {
  const { channelId } = useChannelScope();
  const channel = useChannel(channelId);
  const timeline = useTimeline();
  return <main className="page export-page"><header className="page-header"><div><h1>{STORY_MODULES.export.label}</h1><p className="page-description">{STORY_MODULES.export.description}</p></div><Link to={storyPath(channelId, "stage")}>返回{STORY_MODULES.stage.label}</Link></header><QueryState q={channel}>{(ch) => <QueryState q={timeline}>{(tl) => <div className="stack"><ExportForm worldId={ch.world_id} branches={tl.branches} defaultBranch={tl.canon_branch_id} allowScript /><PublishWork worldId={ch.world_id} title={ch.title} branches={tl.branches} acts={tl.acts} defaultBranch={tl.canon_branch_id} allowScript /></div>}</QueryState>}</QueryState></main>;
}

export function WorldExportPage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  return <main className="page export-page"><header className="page-header"><div><h1>{WORLD_EXPORT_PAGE.label}</h1><p className="page-description">{WORLD_EXPORT_PAGE.description}</p></div><Link to={`/worlds/${worldId}`}>返回世界</Link></header><QueryState q={world}>{(w) => <div className="stack"><ExportForm worldId={worldId} branches={[]} allowScript={false} /><PublishWork worldId={worldId} title={w.name} /></div>}</QueryState></main>;
}
