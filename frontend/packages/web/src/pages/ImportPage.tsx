import { subscribeWorld, type Fact, type ImportItem, type ImportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Badge, Banner, Button, Checkbox, Field, FilePicker, Select, TextInput, Collapsible } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { usePolicy } from "../entities/settings";
import { useWorlds } from "../entities/world";
import { useClient } from "../shared/api/client";
import { useRealtime } from "../shared/api/connection";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { useAuthoring } from "../features/authoring/context";
import { QueryState } from "../shared/ui/QueryState";
import { APP_MODULES } from "../shared/modules";

const RUNNING = ["uploaded", "parsing", "accepting"];
const ENTITY_KIND_LABELS: Partial<Record<string, string>> = terms.entityKind;
const STATUS_LABELS = { uploaded: "等待解析", parsing: "正在解析", proposed: "等待审阅", accepting: "正在收录", done: "导入完成", failed: "解析失败" };
type ReviewItem = Omit<ImportItem, "payload"> & { payload?: ImportItem["payload"]; entity?: ImportItem["payload"] | null; fact?: ImportItem["payload"] | null };
type ReviewJob = ImportJob & { channel_id?: string | null; self_check?: { unexplained?: string[] } | null };
const payloadOf = (item: ReviewItem) => item.payload ?? item.entity ?? item.fact ?? {};

function ExistingFact({ id }: { id: string }) {
  const c = useClient();
  const q = useQuery({ queryKey: ["import-existing-fact", id], queryFn: () => c.GET<Fact>(`/facts/${id}`) });
  return <QueryState q={q}>{(fact) => <blockquote>{fact.statement}</blockquote>}</QueryState>;
}

function ImportReview({ jobId }: { jobId: string }) {
  const c = useClient();
  const rt = useRealtime();
  const openAssistant = useAuthoring();
  const qc = useQueryClient();
  const [cursor, setCursor] = useState<string | undefined>();
  const [pages, setPages] = useState<(string | undefined)[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const q = useQuery({
    queryKey: [...qk.importJob(jobId), cursor ?? "first"],
    queryFn: () => c.GET<ReviewJob>(`/imports/${jobId}`, { query: { limit: 50, cursor } }),
    refetchInterval: (query) => RUNNING.includes(query.state.data?.status ?? "uploaded") ? 2000 : false,
  });
  const worldId = q.data?.world_id;
  useEffect(() => {
    if (!worldId) return;
    const sub = subscribeWorld(rt, worldId, {}, (e) => {
      if (e.type === "import.progress" && e.data.payload.job_id === jobId) void qc.invalidateQueries({ queryKey: qk.importJob(jobId) });
    });
    return () => { sub.close(); };
  }, [rt, qc, worldId, jobId]);
  const keys = [qk.importJob(jobId), qk.worlds(), ["facts"], ["entities"], ["channels"], ["timeline"]];
  const accept = useAction((ids: string[] | null) => c.POST(`/imports/${jobId}/accept`, { body: ids ? { item_ids: ids } : { all: true } }), { invalidate: keys, successText: "已收录", onSuccess: () => { setPicked([]); } });
  const reject = useAction((ids: string[] | null) => c.POST(`/imports/${jobId}/reject`, { body: ids ? { item_ids: ids } : { all: true } }), { invalidate: keys, successText: "已保留现有设定", onSuccess: () => { setPicked([]); } });
  const resume = useAction(() => c.POST(`/imports/${jobId}/resume`), { invalidate: keys });
  const busy = accept.isPending || reject.isPending;
  return <QueryState q={q}>{(job) => {
    const items = (job.items ?? []) as ReviewItem[];
    const pending = items.filter((i) => i.status === "proposed" || i.status === "conflicted");
    const selected = pending.filter((i) => picked.includes(i.id)).map((i) => i.id);
    const totalPending = (job.counts?.proposed ?? 0) + (job.counts?.conflicted ?? 0);
    const failedChunks = job.stats?.chunks_failed ?? 0;
    return <section className="panel" aria-live="polite">
      <div className="section-heading"><div><h2>审阅导入内容</h2></div><Badge>{STATUS_LABELS[job.status]}</Badge></div>
      <dl className="summary-list"><div><dt>解析进度</dt><dd>{job.stats?.chunks_done ?? 0} / {job.stats?.chunks_total ?? 0} 段</dd></div><div><dt>已收录</dt><dd>{job.counts?.accepted ?? job.stats?.items_accepted ?? 0} 条</dd></div><div><dt>待审阅</dt><dd>{totalPending} 条</dd></div></dl>
      {RUNNING.includes(job.status) ? <Banner tone="info">正在提取人物与设定。进度会自动更新，刷新页面后也可以继续查看。</Banner> : null}
      {job.status === "failed" || failedChunks > 0 ? <Banner tone="danger" action={<Button loading={resume.isPending} disabled={RUNNING.includes(job.status)} onClick={() => { resume.mutate(); }}>{failedChunks > 0 ? "重试失败段落" : "继续读取"}</Button>}>{failedChunks > 0 ? `有 ${String(failedChunks)} 段未完成提取，当前结果不包含这些内容。` : null}{job.error?.message ?? (failedChunks > 0 ? "" : "读取暂时中断，已完成的进度会保留。")}</Banner> : null}
      {job.status === "done" && job.hint ? <Banner tone="info">{job.hint}</Banner> : null}
      {job.world_id && (job.status === "done" || job.status === "proposed") ? <div className="toolbar"><Link to={`/worlds/${job.world_id}?tab=build`}>打开世界</Link><Button onClick={() => { openAssistant({ worldId: job.world_id ?? undefined, mode: "edit", prompt: "请检查已经导入世界的内容，并补充缺失的人物、背景或规则。我会在联网补充中填写要搜索的关键词。" }); }}>补充世界资料</Button></div> : null}
      {job.status === "done" && job.channel_id ? <p><Link className="button-primary" to={`/channels/${job.channel_id}`}>打开导入的剧本</Link></p> : null}
      {job.self_check?.unexplained?.length ? <Collapsible summary={<>有 {job.self_check.unexplained.length} 处信息流向需要你确认</>}><ul>{job.self_check.unexplained.map((note, index) => <li key={index}>{note}</li>)}</ul></Collapsible> : null}
      {job.status === "done" && job.world_id && !job.channel_id ? <p><Link className="button-primary" to={`/?new=1&world=${job.world_id}`}>新建剧本</Link></p> : null}
      {items.length ? <div className="stack">
        {pending.length ? <div className="toolbar"><Checkbox checked={selected.length === pending.length} indeterminate={selected.length > 0 && selected.length < pending.length} disabled={busy} label="选择本页待审阅内容" onChange={(checked) => { setPicked(checked ? pending.map((i) => i.id) : []); }} /><span className="muted">已选 {selected.length} 条</span></div> : null}
        {items.map((item) => {
          const payload = payloadOf(item);
          const canReview = item.status === "proposed" || item.status === "conflicted";
          return <article key={item.id} className="review-item" data-conflict={item.status === "conflicted" || undefined}>
            <div className="toolbar">{canReview ? <Checkbox aria-label={`选择${payload.name ?? payload.statement ?? "条目"}`} disabled={busy} checked={selected.includes(item.id)} onChange={(checked) => { setPicked(checked ? [...picked, item.id] : picked.filter((x) => x !== item.id)); }} /> : null}<Badge>{item.kind === "fact" ? "世界设定" : ENTITY_KIND_LABELS[payload.kind ?? "character"] ?? "人物"}</Badge><small className="muted">{{ proposed: "待收录", accepted: "已收录", rejected: "已略过", conflicted: "与现有设定冲突" }[item.status]}</small></div>
            <p><strong>{payload.statement ?? payload.name ?? "未命名内容"}</strong></p>
            {payload.summary ? <p className="muted">{payload.summary}</p> : null}
            {item.source_excerpt ? <Collapsible summary="查看原文出处"><blockquote>{item.source_excerpt}</blockquote></Collapsible> : null}
            {item.conflict ? <Collapsible summary="与现有设定比较"><ExistingFact id={item.conflict.existing_fact_id} /><p className="muted">使用导入内容会替换这条既有设定。</p></Collapsible> : null}
            {canReview ? <div className="toolbar"><Button disabled={busy} onClick={() => { accept.mutate([item.id]); }}>{item.status === "conflicted" ? "使用导入内容" : "收录这条"}</Button><Button disabled={busy} onClick={() => { reject.mutate([item.id]); }}>{item.status === "conflicted" ? "保留既有设定" : "略过这条"}</Button></div> : null}
          </article>;
        })}
        {pages.length > 0 || job.next_cursor ? <div className="toolbar"><Button disabled={!pages.length} onClick={() => { setCursor(pages.at(-1)); setPages(pages.slice(0, -1)); setPicked([]); }}>上一页</Button><span className="muted">第 {pages.length + 1} 页</span><Button disabled={!job.next_cursor} onClick={() => { setPages([...pages, cursor]); setCursor(job.next_cursor ?? undefined); setPicked([]); }}>下一页</Button></div> : null}
      </div> : job.status === "proposed" ? <div className="empty-state">暂时没有待审阅内容。</div> : null}
      {job.status === "proposed" && totalPending > 0 ? <div className="toolbar"><Button className="button-primary" disabled={!selected.length || busy} loading={accept.isPending} onClick={() => { accept.mutate(selected); }}>收录所选{selected.length ? ` ${String(selected.length)} 条` : ""}</Button>{job.counts?.conflicted ? <ConfirmButton disabled={busy} confirmation={`全部收录将使用导入内容替换 ${String(job.counts.conflicted)} 条有冲突的现有设定，继续吗？`} onConfirm={() => { accept.mutate(null); }}>全部收录</ConfirmButton> : <Button disabled={busy} onClick={() => { accept.mutate(null); }}>全部收录</Button>}<ConfirmButton danger disabled={busy} loading={reject.isPending} confirmation="略过本次所有尚未收录的内容？已收录的内容会保留。" onConfirm={() => { reject.mutate(null); }}>略过剩余内容</ConfirmButton></div> : null}
    </section>;
  }}</QueryState>;
}

export function ImportPage() {
  const c = useClient();
  const [params, setParams] = useSearchParams();
  const worlds = useWorlds();
  const policy = usePolicy();
  const allowPdf = Boolean((policy.data?.import as { allow_pdf?: boolean } | undefined)?.allow_pdf);
  const [into, setInto] = useState(params.get("into") ?? "");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"module" | "rulebook" | "script" | "novel">(params.get("kind") === "novel" ? "novel" : "module");
  const [file, setFile] = useState<File | null>(null);
  const jobId = params.get("job");
  const upload = useAction((selected: File) => {
    const fields = kind === "script" ? { ...(into ? { world_id: into } : {}), ...(name.trim() ? { title: name.trim() } : {}) } : { ...(into ? { into_world_id: into } : {}), ...(name.trim() ? { name: name.trim() } : {}) };
    return c.upload<ImportJob>(`/imports/${kind}`, selected, fields);
  }, { invalidate: [qk.worlds(), ["entities"], ["facts"], ["channels"], ["timeline"]], onSuccess: (job) => { setParams({ ...(into ? { into } : {}), job: job.id }, { replace: true }); } });
  const accept = kind === "module" ? ".json,.zip" : kind === "script" ? ".md,.txt,.json" : allowPdf ? ".md,.txt,.json,.pdf" : ".md,.txt,.json";
  const validFile = !file || accept.split(",").some((ext) => file.name.toLowerCase().endsWith(ext));
  return <main className="page import-page">
    <header className="page-header"><div><h1>{APP_MODULES.import.label}</h1><p className="page-description">{APP_MODULES.import.description}</p></div><div className="toolbar">{jobId ? <Link to={into ? `/import?${new URLSearchParams({ into }).toString()}` : "/import"} onClick={() => { setFile(null); setName(""); }}>导入其他文件</Link> : null}<Link to="/">返回首页</Link></div></header>
    {jobId ? <ImportReview key={jobId} jobId={jobId} /> : <section className="panel">
      <Field label="文件内容" hint={{ novel: "分段提取人物、关系与世界规则，核对原文后收录。", module: "导入世界、人物与设定。", rulebook: "提取人物与设定，审阅后收录。", script: "从文本提取人物、场次与事件。" }[kind]}><Select value={kind} disabled={upload.isPending} options={[{ value: "novel", label: "小说与世界资料" }, { value: "module", label: "世界模组" }, { value: "rulebook", label: "规则书与设定集" }, { value: "script", label: "剧本文本" }]} onChange={(value) => { setKind(value); setFile(null); }} /></Field>
      <QueryState q={worlds}>{(items) => <div className="form-grid"><Field label="收录到" hint="选择已有世界时，设定冲突会在审阅中标出。"><Select value={into} placeholder="创建一个新世界" options={items.map((w) => ({ value: w.id, label: w.name }))} onChange={setInto} disabled={upload.isPending} /></Field>{kind !== "module" ? <Field label={kind === "script" ? "剧本名称（可选）" : "世界名称（可选）"}><TextInput value={name} onChange={setName} placeholder="留空时从文件生成" disabled={upload.isPending} /></Field> : null}</div>}</QueryState>
      <FilePicker key={kind} label="选择导入文件" value={file} hint={file ? `${String(Math.max(1, Math.ceil(file.size / 1024)))} KB · 已选择` : `支持 ${accept.replaceAll(",", " / ")}`} accept={accept} disabled={upload.isPending} onChange={setFile} />
      {!validFile ? <Banner tone="danger">这个文件格式不适用于当前导入方式，请重新选择。</Banner> : null}
      {kind === "rulebook" || kind === "novel" ? <p className="muted">解析会调用已配置的 AI 服务，可能产生费用；审阅后才会收录。{!allowPdf ? "PDF 请先转换为文字。" : ""}</p> : null}
      <div className="toolbar"><Button className="button-primary" disabled={!file || !validFile} loading={upload.isPending} onClick={() => { if (file) upload.mutate(file); }}>{kind === "module" ? "载入世界模组" : "开始导入"}</Button></div>
    </section>}
  </main>;
}
