import { subscribeWorld, type ImportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Badge, Button, Field, Select, Table } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { usePolicy } from "../entities/settings";
import { useWorlds } from "../entities/world";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";

const RUNNING = ["uploaded", "parsing", "accepting"];
const ENTITY_KIND_LABELS: Partial<Record<string, string>> = terms.entityKind;

function ImportReview({ jobId, worldId }: { jobId: string; worldId?: string | null }) {
  const c = useClient();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: qk.importJob(jobId),
    queryFn: () => c.GET<ImportJob>(`/imports/${jobId}`),
    refetchInterval: (query) => (RUNNING.includes(query.state.data?.status ?? "uploaded") ? 2000 : false),
  });
  useEffect(() => {
    if (!worldId) return;
    const sub = subscribeWorld(c, worldId, {}, (e) => {
      if (e.type === "import.progress" && e.data.payload.job_id === jobId) void qc.invalidateQueries({ queryKey: qk.importJob(jobId) });
    });
    return () => { sub.close(); };
  }, [c, qc, worldId, jobId]);
  const [picked, setPicked] = useState<string[]>([]);
  const keys = [qk.importJob(jobId), qk.worlds(), ["facts"], ["entities"]];
  const acceptAll = useAction(() => c.POST(`/imports/${jobId}/accept`, { body: { all: true } }), { invalidate: keys, successText: "已收进世界" });
  const acceptSome = useAction(() => c.POST(`/imports/${jobId}/accept`, { body: { item_ids: picked } }), { invalidate: keys, successText: "已收进世界" });
  const reject = useAction(() => c.POST(`/imports/${jobId}/reject`), { invalidate: keys });
  const resume = useAction(() => c.POST(`/imports/${jobId}/resume`), { invalidate: keys });
  return (
    <QueryState q={q}>
      {(job) => (
        <section>
          <h2>审阅</h2>
          {job.stats?.chunks_total ? <p>已读 {job.stats.chunks_done ?? 0} / {job.stats.chunks_total} 段</p> : null}
          {RUNNING.includes(job.status) ? <p>正在读…</p> : null}
          {job.status === "failed" ? (
            <p>
              没读完。<Button loading={resume.isPending} onClick={() => { resume.mutate(); }}>接着读</Button>
            </p>
          ) : null}
          {job.status === "done" ? (
            <p>
              已完成。{job.world_id ? <Link to={`/worlds/${job.world_id}`}>去看这个世界</Link> : null}{" "}
              {job.world_id ? <Link to={`/?new=1&world=${job.world_id}`}>在此世界开一部新剧本</Link> : null}
            </p>
          ) : null}
          {job.status === "proposed" ? (
            <>
              <Table
                rows={job.items ?? []}
                rowKey={(i) => i.id}
                empty="没有可收的条目"
                columns={[
                  {
                    key: "pick",
                    header: "收",
                    render: (i) => (
                      <input
                        type="checkbox"
                        disabled={i.status !== "proposed" && i.status !== "conflicted"}
                        checked={picked.includes(i.id)}
                        onChange={(e) => { setPicked(e.target.checked ? [...picked, i.id] : picked.filter((x) => x !== i.id)); }}
                      />
                    ),
                  },
                  { key: "kind", header: "类", render: (i) => <Badge>{i.kind === "fact" ? "世" : ENTITY_KIND_LABELS[i.payload.kind ?? "character"] ?? "人物"}</Badge> },
                  { key: "text", header: "内容", render: (i) => i.payload.statement ?? i.payload.name ?? "" },
                  { key: "status", header: "状态", render: (i) => ({ proposed: "提议", accepted: "已收", rejected: "不收", conflicted: "相抵" })[i.status] },
                ]}
              />
              <Button loading={acceptAll.isPending} onClick={() => { acceptAll.mutate(); }}>全部接受</Button>{" "}
              <Button disabled={picked.length === 0} loading={acceptSome.isPending} onClick={() => { acceptSome.mutate(); }}>只接受勾选</Button>{" "}
              <Button loading={reject.isPending} onClick={() => { reject.mutate(); }}>放弃这次导入</Button>
            </>
          ) : null}
        </section>
      )}
    </QueryState>
  );
}

export function ImportPage() {
  const c = useClient();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const worlds = useWorlds().data ?? [];
  const policy = usePolicy().data;
  const allowPdf = Boolean((policy?.import as { allow_pdf?: boolean } | undefined)?.allow_pdf);
  const [into, setInto] = useState(params.get("into") ?? "");
  const [moduleFile, setModuleFile] = useState<File | null>(null);
  const [bookFile, setBookFile] = useState<File | null>(null);
  const [job, setJob] = useState<ImportJob | null>(null);
  const fields = into ? { into_world_id: into } : undefined;
  const loadModule = useAction((file: File) => c.upload<ImportJob>("/imports/module", file, fields), {
    invalidate: [qk.worlds()],
    onSuccess: (j) => {
      if (j.status === "proposed") setJob(j);
      else void nav(`/worlds/${String(j.world_id)}`);
    },
    successText: "已加载为世界",
  });
  const importBook = useAction((file: File) => c.upload<ImportJob>("/imports/rulebook", file, fields), { invalidate: [qk.worlds()], onSuccess: setJob });
  const worldOpts = worlds.map((w) => ({ value: w.id, label: w.name }));
  return (
    <main>
      <h1>导入</h1>
      <Field label="导入到">
        <Select value={into} placeholder="新世界" options={worldOpts} onChange={setInto} />
      </Field>
      <section>
        <h2>{terms.loadModule}</h2>
        <p>别人分享的、或你自己导出的模组文件（.json / .zip）会变成一个世界；这次演出里发生的事不会跟着来。</p>
        <input type="file" accept=".json,.zip" onChange={(e) => { setModuleFile(e.target.files?.[0] ?? null); }} />{" "}
        <Button disabled={!moduleFile} loading={loadModule.isPending} onClick={() => { if (moduleFile) loadModule.mutate(moduleFile); }}>加载</Button>
      </section>
      <section>
        <h2>{terms.importRulebook} / 设定集</h2>
        <p>开放授权的规则书、你自己的设定笔记（.md / .txt / .json），拆成属于世界的设定，导入前逐条给你看。</p>
        {!allowPdf ? <p><small>关于 PDF：官方版本不提供任意 PDF 的导入入口——这个项目不为洗稿而建。你自己的材料请先转成文字。</small></p> : null}
        <input type="file" accept={allowPdf ? ".md,.txt,.json,.pdf" : ".md,.txt,.json"} onChange={(e) => { setBookFile(e.target.files?.[0] ?? null); }} />{" "}
        <Button disabled={!bookFile} loading={importBook.isPending} onClick={() => { if (bookFile) importBook.mutate(bookFile); }}>开始读</Button>
      </section>
      {job ? <ImportReview jobId={job.id} worldId={job.world_id} /> : null}
    </main>
  );
}
