import { pollTask, type Branch, type ExportFormat, type ExportJob } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, Select, Toggle } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useParams } from "react-router";
import { useChannel, useTimeline } from "../entities/channel";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { useChannelScope } from "../shared/view/channelScope";

const FORMATS: { value: ExportFormat; label: string }[] = [
  { value: "json", label: "JSON" },
  { value: "markdown", label: "Markdown" },
  { value: "html", label: "网页" },
  { value: "pdf", label: "打印为 PDF" },
  { value: "bundle", label: "打包（含素材）" },
  { value: "foundry", label: "Foundry VTT" },
];

function ExportForm({ worldId, branches, defaultBranch, allowScript }: { worldId: string; branches: Branch[]; defaultBranch?: string; allowScript: boolean }) {
  const c = useClient();
  const qc = useQueryClient();
  const [kind, setKind] = useState<"script" | "module">(allowScript ? "script" : "module");
  const [branch, setBranch] = useState(defaultBranch ?? "");
  const [format, setFormat] = useState<ExportFormat>("json");
  const [polish, setPolish] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const job = useQuery({ queryKey: qk.exportJob(jobId ?? ""), queryFn: () => c.GET<ExportJob>(`/exports/${String(jobId)}`), enabled: Boolean(jobId) });
  const start = useAction(
    () =>
      c.POST<ExportJob>("/exports", {
        body: { kind, ...(kind === "script" ? { branch_id: branch } : { world_id: worldId }), format, options: { prose_polish: polish } },
      }),
    {
      onSuccess: (j) => {
        qc.setQueryData(qk.exportJob(j.id), j);
        setJobId(j.id);
        if (j.status !== "ready" && j.status !== "failed") {
          void pollTask(() => c.GET<ExportJob>(`/exports/${j.id}`), { isTerminal: (x) => x.status === "ready" || x.status === "failed" }).then((x) =>
            qc.setQueryData(qk.exportJob(x.id), x),
          );
        }
      },
    },
  );
  const j = job.data;
  return (
    <section>
      {allowScript ? (
        <Select
          value={kind}
          options={[{ value: "script", label: `${terms.exportScript}：设定 + 发生的事` }, { value: "module", label: `${terms.exportModule}：只取属于世界的设定` }]}
          onChange={setKind}
        />
      ) : (
        <p>{terms.exportModule}：只取属于世界的设定——这次演出里发生的事不跟着走。</p>
      )}
      {kind === "script" ? (
        <Field label={terms.branch}>
          <Select value={branch} options={branches.map((b) => ({ value: b.id, label: b.name }))} onChange={setBranch} />
        </Field>
      ) : null}
      <Field label="格式"><Select value={format} options={FORMATS} onChange={setFormat} /></Field>
      <Toggle checked={polish} onChange={setPolish} label="润色成散文（可选，会产生花费）" />
      <p>
        <Button disabled={kind === "script" && !branch} loading={start.isPending} onClick={() => { start.mutate(); }}>导出</Button>
      </p>
      {j ? (
        <div>
          {j.status === "ready" ? (
            <>
              <a href={c.url(`/exports/${j.id}/download`)} download>下载</a>{" "}
              <Button onClick={() => frame.current?.contentWindow?.print()}>打印…</Button> <small>打印为 PDF：在浏览器的打印对话框里选"存储为 PDF"</small>
              <div>
                <iframe ref={frame} title="预览" src={c.url(`/exports/${j.id}/preview`)} width="100%" height="480" />
              </div>
            </>
          ) : j.status === "failed" ? (
            <p role="alert">导出没有成功</p>
          ) : (
            <p>正在生成…</p>
          )}
        </div>
      ) : null}
    </section>
  );
}

export function ChannelExportPage() {
  const { channelId } = useChannelScope();
  const channel = useChannel(channelId).data;
  const tl = useTimeline().data;
  if (!channel || !tl) return <p>正在取…</p>;
  return (
    <main>
      <h1>出口</h1>
      <p>同一个世界，两种拿走的方式。</p>
      <ExportForm worldId={channel.world_id} branches={tl.branches} defaultBranch={tl.canon_branch_id} allowScript />
    </main>
  );
}

export function WorldExportPage() {
  const { worldId = "" } = useParams();
  return (
    <main>
      <h1>{terms.exportModule}</h1>
      <ExportForm worldId={worldId} branches={[]} allowScript={false} />
    </main>
  );
}
