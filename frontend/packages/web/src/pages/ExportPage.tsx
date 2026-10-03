import type { Branch, ExportFormat, ExportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Field, Select, Toggle } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useChannel, useTimeline } from "../entities/channel";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";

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
  const working = start.isPending || job.data?.status === "queued" || job.data?.status === "rendering";
  return (
    <div className="stack">
      <section className="panel">
        <div className="section-heading"><div><h2>导出内容</h2></div></div>
        <div className="card-grid">
          {allowScript ? <button type="button" className="choice-card" aria-pressed={kind === "script"} onClick={() => { setKind("script"); }}><strong>{terms.exportScript}</strong><p>包含世界设定和所选故事线的演出记录。</p></button> : null}
          <button type="button" className="choice-card" aria-pressed={kind === "module"} onClick={() => { setKind("module"); }}><strong>{terms.exportModule}</strong><p>包含人物、地点与世界设定，不包含演出记录。</p></button>
        </div>
        {kind === "script" ? <Field label="故事线" hint="默认选中正传；也可以留存任意一条平行线。"><Select value={branch} placeholder="选择故事线" options={branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === defaultBranch ? " · 正传" : ""}` }))} onChange={setBranch} /></Field> : null}
      </section>
      <section className="panel">
        <div className="section-heading"><div><h2>文件格式</h2></div></div>
        <div className="card-grid">{FORMATS.map((f) => <button key={f.value} type="button" className="choice-card" aria-pressed={format === f.value} onClick={() => { setFormat(f.value); }}><strong>{f.label}</strong><p>{f.description}</p></button>)}</div>
        <details>
          <summary>内容与素材选项</summary>
          <div className="stack">
            <Toggle checked={notes} onChange={setNotes} label="包含作者批注" />
            <Toggle checked={gmNotes} onChange={setGmNotes} label="包含只有主持人知道的设定" />
            <Toggle checked={privateScenes} onChange={setPrivateScenes} label="包含私下交谈内容" />
            <Toggle checked={ooc} onChange={setOoc} label="包含桌外讨论" />
            <Toggle checked={usage} onChange={setUsage} label="附上花费记录" />
            <Field label="随稿素材"><Select value={media} placeholder="按格式自动选择" options={[{ value: "all", label: "所有素材" }, { value: "uploaded_only", label: "只包含上传的素材" }, { value: "none", label: "不包含素材" }]} onChange={setMedia} /></Field>
          </div>
        </details>
        <Toggle checked={polish} onChange={setPolish} label="润色成连贯的散文" description="会调用文字服务并产生花费；故事内容仍来自你的设定与演出。" />
        <div className="toolbar"><Button className="button-primary" disabled={kind === "script" && !branch} loading={working} onClick={() => { start.mutate(); }}>生成{FORMATS.find((f) => f.value === format)?.label}</Button><span className="muted">{polish ? "已启用文字润色" : "按原始内容整理，不进行文字润色"}</span></div>
      </section>
      {jobId ? <QueryState q={job}>{(j) => <section className="panel" aria-live="polite">
        <div className="section-heading"><div><h2>{j.status === "ready" ? "导出完成" : j.status === "failed" ? "导出失败" : "正在生成文件"}</h2></div></div>
        {j.status === "failed" ? <Banner tone="danger" action={!failedPreview ? <Button onClick={() => { setFailedPreview(true); }}>打开可打印预览</Button> : undefined}>{j.error?.message ?? "生成文件时出现问题。仍可尝试打开预览，或调整选项后重新生成。"}</Banner> : null}
        {j.status === "ready" || j.status === "failed" && failedPreview ? <>
          {j.status === "ready" && j.options?.prose_polish ? <Banner tone="muted">已对导出内容进行文字润色。</Banner> : null}
          <div className="toolbar">{j.status === "ready" ? <a className="button-primary" href={c.url(`/exports/${j.id}/download`)} download>下载文件</a> : null}<Button disabled={!previewReady} onClick={() => frame.current?.contentWindow?.print()}>打印 / 存为 PDF</Button><a href={c.url(`/exports/${j.id}/preview`)} target="_blank" rel="noreferrer">在新窗口阅读</a><small className="muted">打印时可在浏览器中选择“存储为 PDF”。</small></div>
          <iframe key={j.id} ref={frame} title="导出内容预览" src={c.url(`/exports/${j.id}/preview`)} width="100%" height="600" onLoad={() => { setPreviewReady(true); }} style={{ border: "1px solid var(--border, #dedfd7)", borderRadius: 12, background: "white" }} />
        </> : j.status === "failed" ? null : <div className="empty-state"><p>正在生成文件，完成后会自动显示预览。</p><small>可以保留此页面地址，稍后回来查看。</small></div>}
      </section>}</QueryState> : null}
    </div>
  );
}

export function ChannelExportPage() {
  const { channelId } = useChannelScope();
  const channel = useChannel(channelId);
  const timeline = useTimeline();
  return <main className="page export-page"><header className="page-header"><div><h1>导出</h1></div><Link to={`/channels/${channelId}`}>返回舞台</Link></header><QueryState q={channel}>{(ch) => <QueryState q={timeline}>{(tl) => <ExportForm worldId={ch.world_id} branches={tl.branches} defaultBranch={tl.canon_branch_id} allowScript />}</QueryState>}</QueryState></main>;
}

export function WorldExportPage() {
  const { worldId = "" } = useParams();
  return <main className="page export-page"><header className="page-header"><div><h1>导出模组</h1></div><Link to={`/worlds/${worldId}`}>返回世界</Link></header><ExportForm worldId={worldId} branches={[]} allowScript={false} /></main>;
}
