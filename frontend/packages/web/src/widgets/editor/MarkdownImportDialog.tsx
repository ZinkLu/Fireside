import { importMarkdown, previewMarkdownImport } from "@/entities/documents";
import type { MarkdownFile, MarkdownImportPreview, MarkdownImportResult } from "@fireside/api-client";
import { Banner, Button, Dialog, FilePicker, Select } from "@fireside/ui";
import { useState } from "react";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import markdownImportStyles from "./markdown-import.module.css";

type EntryAction = "create" | "replace" | "skip";

/** Entries written elsewhere (an export, another tool, the assistant) come back by name; clashes are decided by the author. */
export function MarkdownImportDialog({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const client = useClient();
  const [files, setFiles] = useState<MarkdownFile[]>([]);
  const [plan, setPlan] = useState<MarkdownImportPreview | null>(null);
  const [actions, setActions] = useState<Record<string, EntryAction>>({});
  const [result, setResult] = useState<MarkdownImportResult | null>(null);

  const read = useAction(async (picked: File[]) => {
    const texts = await Promise.all(picked.map(async file => ({
      filename: file.webkitRelativePath ? file.webkitRelativePath.replace(/^[^/]+\//, "") : file.name,
      text: await file.text(),
    })));

    const preview = await previewMarkdownImport(client, worldId, { files: texts });

    return { texts, preview };
  }, { onSuccess: ({ texts, preview }) => {
    setFiles(texts); setPlan(preview); setResult(null);
    setActions(Object.fromEntries(preview.entries.map(entry => [entry.filename, entry.existing_id ? "skip" : "create"])));
  }, onError: () => true });

  const commit = useAction(() => importMarkdown(client, worldId, { files, actions }), {
    invalidate: [qk.entityDirectory(worldId), qk.allEntities(), qk.allModuleDetails(), qk.worlds(), qk.world(worldId)], onSuccess: setResult, onError: () => true,
  });

  const nothing = plan ? plan.entries.every(entry => actions[entry.filename] === "skip") : true;

  const footer = result ? <Button variant="primary" onClick={onClose}>完成</Button>
    : <Button variant="primary" loading={commit.isPending} disabled={!plan || nothing}
      disabledReason={!plan ? "先选择文件" : nothing ? "所有词条都选择了跳过" : undefined}
      onClick={() => { commit.mutate(); }}>导入</Button>;

  return <Dialog open title="导入 Markdown" onClose={() => { if (!commit.isPending) onClose(); }} footer={footer}>
    <div data-testid="markdown-import" className={markdownImportStyles["markdown-import"]}>
      {result ? <p role="status">已新建 {result.created.length} 个词条{result.replaced.length ? `，替换 ${String(result.replaced.length)} 个` : ""}{result.skipped.length ? `，跳过 ${String(result.skipped.length)} 个` : ""}。</p> : <>
        <FilePicker label="选择 Markdown 文件" accept=".md,.markdown,text/markdown" multiple disabled={read.isPending || commit.isPending}
          onChange={() => undefined} onFiles={picked => { read.mutate(picked); }} />
        {read.error ? <Banner tone="danger">{errorText(read.error)}</Banner> : null}
        {plan ? <>
          <section aria-label="将导入的词条">
            <h3>词条</h3>
            <ul className={markdownImportStyles["markdown-import-list"]}>{plan.entries.map(entry => <li key={entry.filename}>
              <span><strong>{entry.name}</strong><small>{entry.filename}{entry.existing_id ? " · 已有同名词条" : ""}</small></span>
              <Select className={markdownImportStyles["markdown-import-kind"]} aria-label={`「${entry.name}」的处理`} value={actions[entry.filename] ?? "skip"} onChange={action => { setActions({ ...actions, [entry.filename]: action }); }}
                options={entry.existing_id ? [{ value: "skip", label: "跳过" }, { value: "replace", label: "替换同名词条" }] : [{ value: "create", label: "新建" }, { value: "skip", label: "跳过" }]} />
            </li>)}</ul>
          </section>
          {commit.error ? <Banner tone="danger">{errorText(commit.error)}</Banner> : null}
        </> : null}
      </>}
    </div>
  </Dialog>;
}
