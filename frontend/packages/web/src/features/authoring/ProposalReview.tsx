import { isApiError } from "@fireside/api-client";
import { Banner, Button, Checkbox, Collapsible, Dialog, DocumentEditor, Field, Select, Tag, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useLocation } from "react-router";
import { useDocumentDirectory, useWorld } from "../../entities/world";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { modulePath, worldEditorPath } from "../../shared/modules";
import { ExternalLink } from "../../shared/ui/ExternalLink";
import { EntryAttributes } from "./EntryAttributes";
import { useModule } from "../../entities/modules/api";
import { AuthoringContent } from "./AuthoringContent";
import { useAuthoringClient, targetChangeKeys } from "./api";
import { useAuthoring, useAuthoringDismiss, useAuthoringWorkspace } from "./context";
import { latestProposal, operationChanges, operationLabels, proposalPrompt, safeCitationUrl } from "./model";
import type { AuthoringCitation, AuthoringOperation, AuthoringProposal } from "./types";

export function AuthoringSources({ citations, worldId, moduleId }: { citations: AuthoringCitation[]; worldId: string | null; moduleId?: string | null }) {
  const dismiss = useAuthoringDismiss();
  const { context } = useAuthoringWorkspace();
  const { pathname } = useLocation();
  if (!citations.length) return null;
  const entryPath = (id: string) => {
    const query = new URLSearchParams({ doc: id }).toString();
    if (moduleId) return modulePath(moduleId, query);
    if (context?.scope === "rule" && context.worldId === worldId) return `${pathname}?${query}`;
    return worldEditorPath(worldId ?? "", query);
  };
  return <Collapsible className="authoring-reference" summary={`参考资料（${String(citations.length)}）`}><ul className="authoring-sources">{citations.map((source, index) => {
    const url = safeCitationUrl(source.url);
    return <li key={`${source.kind}-${source.id}-${String(index)}`}>
      {url ? <ExternalLink href={url}>{source.label}</ExternalLink> : source.kind === "entity" ? <Link onClick={dismiss} to={entryPath(source.id)}>{source.label}</Link> : <span>{source.label}</span>}
      {source.excerpt ? <blockquote>{source.excerpt}</blockquote> : null}
    </li>;
  })}</ul></Collapsible>;
}

const proposalTarget = (proposal: AuthoringProposal) => proposal.module_id ? { worldId: "", moduleId: proposal.module_id } : { worldId: proposal.world_id };
const scopeLabel = (proposal: AuthoringProposal) => proposal.module_id ? "本模组" : "世界";

function ProposalProse({ value }: { value: string }) {
  return <DocumentEditor label="提案正文预览" value={value} onChange={() => undefined} readOnly />;
}

function ProposalEditor({ proposal, onClose, onSaved }: { proposal: AuthoringProposal; onClose: () => void; onSaved: (proposal: AuthoringProposal) => void }) {
  const client = useAuthoringClient();
  const module = useModule(proposal.module_id ?? "");
  const world = useWorld(proposal.module_id ? undefined : proposal.world_id);
  const schema = module.data?.rule_schema ?? world.data?.rule_schema;
  const [operations, setOperations] = useState(proposal.operations);
  const patch = (index: number, update: Partial<AuthoringOperation>) => { setOperations((current) => current.map((operation, i) => i === index ? { ...operation, ...update } : operation)); };
  const save = useAction(() => client.PATCH<AuthoringProposal>(`/authoring/proposals/${proposal.id}`, { body: { operations, expected_revision: proposal.revision } }), { invalidate: targetChangeKeys(proposalTarget(proposal)), onSuccess: onSaved, onError: () => true });
  return <Dialog open onClose={() => { if (!save.isPending) onClose(); }} title="编辑变更提案" footer={<><Button onClick={onClose} disabled={save.isPending}>取消</Button><Button variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存提案</Button></>}>
    <div className="world-form">{operations.map((operation, index) => <section className="authoring-edit-operation" key={index}><h3>{operationLabels[operation.action]}</h3>
      {operation.file_tree && <fieldset><legend>文档树</legend>
        {operation.file_tree.map(node => <div className="toolbar" key={node.id}>
          {node.kind === "folder" ? <Field label="文件夹名称"><TextInput value={node.name} onChange={name => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,name} : n)}); }} /></Field> : <span>{node.name || node.id}</span>}
          <Field label="所属文件夹"><Select value={node.parent_id ?? ""} options={[
            {value:"",label:"根目录"}, ...(operation.file_tree ?? []).filter(n => n.kind === "folder" && n.id !== node.id).map(n => ({value:n.id,label:n.name})),
          ]} onChange={value => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,parent_id:value || null} : n)}); }} /></Field>
        </div>)}
      </fieldset>}
      {operation.name !== undefined && operation.name !== null ? <Field label="名称"><TextInput value={operation.name} onChange={(name) => { patch(index, { name }); }} maxLength={120} /></Field> : null}
      {schema && (operation.action === "create_entity" || operation.doc_type) ? <Field label="文档类型">
        <Select value={operation.doc_type ?? "text"}
          options={schema.doc_types.map(type => ({ value: type.key, label: type.label }))}
          disabled={save.isPending} onChange={kind => {
            patch(index, {doc_type: kind});
          }} />
      </Field> : null}
      {operation.summary !== null && operation.summary !== undefined && <Field label="公开简介"><TextArea value={operation.summary} onChange={summary => { patch(index, {summary}); }} /></Field>}
      {operation.attributes ? <fieldset><legend>属性</legend><EntryAttributes attributes={operation.attributes} onChange={attributes => { patch(index, { attributes }); }} disabled={save.isPending} /></fieldset> : null}
      {operation.body_markdown !== undefined && operation.body_markdown !== null ? <DocumentEditor label="提案正文" value={operation.body_markdown} onChange={body_markdown => { patch(index, { body_markdown }); }} disabled={save.isPending} /> : null}
      {operation.description !== undefined && operation.description !== null ? <Field label="世界简介"><TextArea value={operation.description} onChange={(description) => { patch(index, { description }); }} rows={4} /></Field> : null}
      {operation.aliases ? <Field label="别名"><TextInput value={operation.aliases.join("、")} onChange={(value) => { patch(index, { aliases: value.split(/[、,，\n]/).map((alias) => alias.trim()).filter(Boolean) }); }} /></Field> : null}
    </section>)}</div>{save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
  </Dialog>;
}

export function ProposalReview({ proposal: initial, compact = false }: { proposal: AuthoringProposal; compact?: boolean }) {
  const client = useAuthoringClient();
  const openAssistant = useAuthoring();
  const { context } = useAuthoringWorkspace();
  const [picked, setPicked] = useState(() => initial.operations.map((_, index) => index));
  const [editing, setEditing] = useState(false);
  const [local, setLocal] = useState<AuthoringProposal | null>(null);
  const proposal = latestProposal(initial, local);
  const isRuleProposal = !proposal.module_id && context?.scope === "rule" && context.worldId === proposal.world_id;
  const entries = useDocumentDirectory(initial.world_id).data ?? [];
  const names = Object.fromEntries(entries.map((entity) => [entity.id, entity.name] as const));
  const apply = useAction(() => client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/apply`, { body: { operation_indexes: picked, expected_revision: proposal.revision } }), {
    invalidate: targetChangeKeys(proposalTarget(initial)), successText: `所选内容已写入${isRuleProposal ? "规则" : scopeLabel(initial)}`, onSuccess: setLocal, onError: () => true,
  });
  const reject = useAction(() => client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/reject`), {
    invalidate: targetChangeKeys(proposalTarget(initial)), successText: "提案已拒绝", onSuccess: setLocal, onError: () => true,
  });
  const reload = useAction(() => client.GET<AuthoringProposal>(`/authoring/proposals/${initial.id}`), {
    invalidate: targetChangeKeys(proposalTarget(initial)), onSuccess: (latest) => { setLocal(latest); apply.reset(); reject.reset(); }, onError: () => true,
  });
  const pending = proposal.status === "pending";
  const busy = apply.isPending || reject.isPending || reload.isPending;
  const error = apply.error ?? reject.error ?? reload.error;
  const conflict = isApiError(error) && error.status === 409;
  return <section className={`authoring-proposal${compact ? " is-compact" : ""}`} aria-label="审阅 AI 变更提案">
    <div className="authoring-proposal-heading"><h3>变更提案</h3><Tag tone={proposal.status === "applied" ? "success" : proposal.status === "rejected" ? "danger" : "warning"}>{{ pending: "待审阅", applied: "已处理", rejected: "已拒绝" }[proposal.status]}</Tag></div>
    {proposal.target ? <p className="authoring-hint">写入目标：{proposal.module_id ? `本模组「${proposal.target.name}」` : isRuleProposal ? `规则「${proposal.target.name}」` : `世界「${proposal.target.name}」`}</p> : null}
    <AuthoringContent content={proposal.summary} />
    {proposal.operations.length ? <div className="authoring-operations">{proposal.operations.map((operation, index) => {
      const accepted = proposal.applied_operation_indexes.includes(index);
      const title = operation.name ?? operation.before?.name ?? (operation.entity_id ? names[operation.entity_id] : undefined);
      return <article className="authoring-operation" key={index}>
        <div className="authoring-operation-heading"><Checkbox checked={pending ? picked.includes(index) : accepted} disabled={!pending || busy} onChange={(checked) => { setPicked(checked ? [...picked, index] : picked.filter((item) => item !== index)); }} label={<><strong>{operationLabels[operation.action]}</strong>{title ? <span> · {title}</span> : null}</>} />{!pending ? <small>{proposal.status === "rejected" ? "已拒绝" : accepted ? "已采纳" : "已略过"}</small> : null}</div>
        <div className="authoring-diff">{operationChanges(operation).map((change) => <div key={change.key} className="authoring-diff-field"><span>{change.label}</span>{change.before ? <div className="authoring-diff-before"><small>原内容</small>{change.key === "body_markdown" ? <ProposalProse value={change.before} /> : <p>{change.before}</p>}</div> : null}<div className="authoring-diff-after"><small>{change.before ? "修改后" : "新增内容"}</small>{change.key === "body_markdown" && change.after ? <ProposalProse value={change.after} /> : <p>{change.after || "（清空）"}</p>}</div></div>)}</div>
      </article>;
    })}</div> : <p className="authoring-hint">这次没有生成变更。</p>}
    <AuthoringSources citations={proposal.citations} worldId={proposal.world_id} moduleId={proposal.module_id} />
    {error ? <Banner tone="danger">{conflict ? "目标资料或提案已发生变化，本次没有写入。请检查最新提案，或基于最新资料重新生成。" : errorText(error)}{conflict ? <div className="toolbar"><Button loading={reload.isPending} onClick={() => { reload.mutate(); }}>加载最新提案</Button><Button onClick={() => { openAssistant({ ...proposalTarget(proposal), prompt: `Regenerate this proposal using the current documents:\n${proposalPrompt(proposal, names)}`, mode: "edit" }); }}>重新生成提案</Button></div> : null}</Banner> : null}
    {pending ? <div className="toolbar authoring-proposal-actions"><Button variant="primary" disabled={!picked.length || busy || conflict} loading={apply.isPending} onClick={() => { apply.mutate(); }}>采纳所选 {picked.length} 项</Button><Button disabled={busy || conflict} onClick={() => { setEditing(true); }}>编辑提案</Button><Button disabled={busy} onClick={() => { openAssistant({ ...proposalTarget(proposal), mode: "edit", prompt: `Revise this proposal:\n${proposalPrompt(proposal, names)}\nRequested changes:` }); }}>继续调整</Button><Button disabled={busy} loading={reject.isPending} onClick={() => { reject.mutate(); }}>拒绝提案</Button></div> : null}
    {editing ? <ProposalEditor proposal={proposal} onClose={() => { setEditing(false); }} onSaved={(saved) => { setLocal(saved); setEditing(false); }} /> : null}
  </section>;
}
