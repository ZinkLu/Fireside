import { subscribeWorld, type Fact, type ImportItem, type ImportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Badge, Banner, Button, Checkbox, Field, FilePicker, Select, TextInput, Collapsible } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { usePolicy } from "../entities/settings";
import { useWorlds } from "../entities/world";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { useAuthoring } from "../features/authoring/context";
import { QueryState } from "../shared/ui/QueryState";

const RUNNING = ["uploaded", "parsing", "accepting"];
const ENTITY_KIND_LABELS: Partial<Record<string, string>> = terms.entityKind;
const STATUS_LABELS = { uploaded: "等待解析", parsing: "正在阅读", proposed: "等待审阅", accepting: "正在收录", done: "导入完成", failed: "读取中断" };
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
    const sub = subscribeWorld(c, worldId, {}, (e) => {
      if (e.type === "import.progress" && e.data.payload.job_id === jobId) void qc.invalidateQueries({ queryKey: qk.importJob(jobId) });
    });
    return () => { sub.close(); };
  }, [c, qc, worldId, jobId]);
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
    return <section className="panel" aria-live="polite">
      <div className="section-heading"><div><h2>审阅导入内容</h2></div><Badge>{STATUS_LABELS[job.status]}</Badge></div>
      <div className="stat-grid"><div className="stat-card"><span className="muted">阅读进度</span><strong>{job.stats?.chunks_done ?? 0} / {job.stats?.chunks_total ?? 0}</strong><small>段落</small></div><div className="stat-card"><span className="muted">已收录</span><strong>{job.counts?.accepted ?? job.stats?.items_accepted ?? 0}</strong><small>条内容</small></div><div className="stat-card"><span className="muted">待审阅</span><strong>{totalPending}</strong><small>条内容</small></div></div>
      {RUNNING.includes(job.status) ? <Banner tone="info">正在提取人物与设定。进度会自动更新，刷新页面后也可以继续查看。</Banner> : null}
      {(job.stats?.chunks_failed ?? 0) > 0 ? <Banner tone="danger" action={<Button loading={resume.isPending} disabled={RUNNING.includes(job.status)} onClick={() => { resume.mutate(); }}>重试失败段落</Button>}>有 {job.stats?.chunks_failed} 段未完成提取，当前结果不包含这些内容。</Banner> : null}
      {job.status === "failed" ? <Banner tone="danger" action={<Button loading={resume.isPending} onClick={() => { resume.mutate(); }}>继续读取</Button>}>{job.error?.message ?? "读取暂时中断，已完成的进度会保留。"}</Banner> : null}
      {job.status === "done" ? <Banner tone="info" action={job.world_id ? <Link to={`/worlds/${job.world_id}`}>查看世界 →</Link> : undefined}>这次导入已完成。{job.hint ?? ""}</Banner> : null}
      {job.world_id && (job.status === "done" || job.status === "proposed") ? <div className="toolbar"><Link to={`/worlds/${job.world_id}?tab=build`}>打开世界构建模式</Link><Button onClick={() => { openAssistant({ worldId: job.world_id ?? undefined, mode: "edit", prompt: "请检查已经导入基础 Wiki 的内容，并补充缺失的人物、背景或规则。我会在联网补充中填写要搜索的关键词。" }); }}>AI 补充世界资料</Button></div> : null}
      {job.status === "done" && job.channel_id ? <p><Link className="button-primary" to={`/channels/${job.channel_id}`}>打开导入的剧本</Link></p> : null}
      {job.self_check?.unexplained?.length ? <Collapsible  summary={<>有 {job.self_check.unexplained.length} 处信息流向需要你确认</>}><ul>{job.self_check.unexplained.map((note, index) => <li key={index}>{note}</li>)}</ul></Collapsible> : null}
      {job.status === "done" && job.world_id && !job.channel_id ? <p><Link className="button-primary" to={`/?new=1&world=${job.world_id}`}>新建剧本</Link></p> : null}
      {items.length ? <div className="stack">
        <div className="toolbar"><Checkbox checked={pending.length > 0 && selected.length === pending.length} indeterminate={selected.length > 0 && selected.length < pending.length} disabled={!pending.length || busy} label="选择本页待审阅内容" onChange={(checked) => { setPicked(checked ? pending.map((i) => i.id) : []); }} /><span className="muted">已选 {selected.length} 条</span></div>
        {items.map((item) => {
          const payload = payloadOf(item);
          const canReview = item.status === "proposed" || item.status === "conflicted";
          return <article key={item.id} className="review-item panel" data-conflict={item.status === "conflicted" || undefined}>
            <div className="toolbar"><Checkbox aria-label={`选择${payload.name ?? payload.statement ?? "条目"}`} disabled={!canReview || busy} checked={selected.includes(item.id)} onChange={(checked) => { setPicked(checked ? [...picked, item.id] : picked.filter((x) => x !== item.id)); }} /><Badge>{item.kind === "fact" ? "世界设定" : ENTITY_KIND_LABELS[payload.kind ?? "character"] ?? "人物"}</Badge><small className="muted">{{ proposed: "待收录", accepted: "已收录", rejected: "已略过", conflicted: "与既有设定相抵" }[item.status]}</small></div>
            <p><strong>{payload.statement ?? payload.name ?? "未命名内容"}</strong></p>
            {payload.summary ? <p className="muted">{payload.summary}</p> : null}
            {item.source_excerpt ? <Collapsible  summary={<>查看原文出处</>}><blockquote>{item.source_excerpt}</blockquote></Collapsible> : null}
            {item.conflict ? <Collapsible  summary={<>对照既有设定</>}><ExistingFact id={item.conflict.existing_fact_id} /><p className="muted">使用导入内容会替换这条既有设定。</p></Collapsible> : null}
            {canReview ? <div className="toolbar"><Button disabled={busy} onClick={() => { accept.mutate([item.id]); }}>{item.status === "conflicted" ? "使用导入内容" : "收录这条"}</Button><Button disabled={busy} onClick={() => { reject.mutate([item.id]); }}>{item.status === "conflicted" ? "保留既有设定" : "略过这条"}</Button></div> : null}
          </article>;
        })}
        <div className="toolbar"><Button disabled={!pages.length} onClick={() => { setCursor(pages.at(-1)); setPages(pages.slice(0, -1)); setPicked([]); }}>上一页</Button><span className="muted">第 {pages.length + 1} 页</span><Button disabled={!job.next_cursor} onClick={() => { setPages([...pages, cursor]); setCursor(job.next_cursor ?? undefined); setPicked([]); }}>下一页</Button></div>
      </div> : job.status === "proposed" ? <div className="empty-state">暂时没有待审阅内容。</div> : null}
      {job.status === "proposed" ? <div className="toolbar"><Button className="button-primary" disabled={!selected.length || busy} loading={accept.isPending} onClick={() => { accept.mutate(selected); }}>收录所选 {selected.length || ""} 条</Button>{job.counts?.conflicted ? <ConfirmButton disabled={busy} confirmation={`全部收录将使用导入内容替换 ${String(job.counts.conflicted)} 条相抵的既有设定，继续吗？`} onConfirm={() => { accept.mutate(null); }}>全部收录</ConfirmButton> : <Button disabled={busy} onClick={() => { accept.mutate(null); }}>全部收录</Button>}<ConfirmButton disabled={busy} loading={reject.isPending} confirmation="略过本次所有尚未收录的内容？已收录的内容会保留。" onConfirm={() => { reject.mutate(null); }}>略过剩余内容</ConfirmButton></div> : null}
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
    <header className="page-header"><div><h1>导入</h1></div><Link to="/">返回书房</Link></header>
    <section className="panel">
      <div className="section-heading"><div><h2>导入类型</h2></div></div>
      <div className="card-grid">{([{ value: "novel", title: "小说与世界资料", description: "分段提取人物、关系与世界规则，核对原文后收录。", hint: "Markdown / TXT / JSON" }, { value: "module", title: "世界模组", description: "导入世界、人物与设定。", hint: "JSON / ZIP" }, { value: "rulebook", title: "规则书与设定集", description: "提取人物与设定，审阅后收录。", hint: "Markdown / TXT / JSON" }, { value: "script", title: "剧本文本", description: "从文本提取人物、场次与事件。", hint: "Markdown / TXT / JSON" }] as const).map((item) => <Button key={item.value} type="button" className="choice-card" aria-pressed={kind === item.value} disabled={upload.isPending} onClick={() => { setKind(item.value); setFile(null); }}><strong>{item.title}</strong><p>{item.description}</p><small>{item.hint}</small></Button>)}</div>
      <QueryState q={worlds}>{(items) => <div className="form-grid"><Field label="收录到" hint="选择已有世界时，设定冲突会在审阅中标出。"><Select value={into} placeholder="创建一个新世界" options={items.map((w) => ({ value: w.id, label: w.name }))} onChange={setInto} disabled={upload.isPending} /></Field>{kind !== "module" ? <Field label={kind === "script" ? "剧本名称（可选）" : "世界名称（可选）"}><TextInput value={name} onChange={setName} placeholder="留空时从文件生成" disabled={upload.isPending} /></Field> : null}</div>}</QueryState>
      <FilePicker key={kind} label="选择导入文件" value={file} hint={file ? `${(file.size / 1024).toFixed(0)} KB · 已选择` : `支持 ${accept.replaceAll(",", " / ")}`} accept={accept} disabled={upload.isPending} onChange={setFile} />
      {!validFile ? <Banner tone="danger">这个文件格式不适用于当前导入方式，请重新选择。</Banner> : null}
      {kind === "rulebook" || kind === "novel" ? <p className="muted">文本会分段提交给已配置的 AI 服务，生成结果需审阅后收录。{!allowPdf ? "当前安装支持文字文件，PDF 请先转换为文字。" : "当前安装已启用 PDF 读取。"} 内容提取会调用文字服务。</p> : null}
      <div className="toolbar"><Button className="button-primary" disabled={!file || !validFile} loading={upload.isPending} onClick={() => { if (file) upload.mutate(file); }}>{kind === "module" ? "载入世界模组" : "开始导入"}</Button></div>
    </section>
    {jobId ? <ImportReview key={jobId} jobId={jobId} /> : null}
  </main>;
}
