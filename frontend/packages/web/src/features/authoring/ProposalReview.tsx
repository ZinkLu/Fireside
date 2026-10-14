import { isApiError } from "@fireside/api-client";
import { Banner, Button, Checkbox, Collapsible, Dialog, Field, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useEntities } from "../../entities/world";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { ExternalLink } from "../../shared/ui/ExternalLink";
import { AuthoringContent } from "./AuthoringContent";
import { useAuthoringClient, worldChangeKeys } from "./api";
import { useAuthoring, useAuthoringDismiss } from "./context";
import { latestProposal, operationChanges, operationLabels, proposalPrompt, safeCitationUrl } from "./model";
import type { AuthoringCitation, AuthoringOperation, AuthoringProposal } from "./types";

export function AuthoringSources({ citations, worldId }: { citations: AuthoringCitation[]; worldId: string }) {
  const dismiss = useAuthoringDismiss();
  if (!citations.length) return null;
  return <Collapsible className="authoring-reference" summary={`参考资料（${String(citations.length)}）`}><ul className="authoring-sources">{citations.map((source, index) => {
    const url = safeCitationUrl(source.url);
    return <li key={`${source.kind}-${source.id}-${String(index)}`}>
      {source.kind === "story" && source.url && /^\/channels\/chn_[A-Za-z0-9]+\?branch=brn_[A-Za-z0-9]+$/.test(source.url) ? <Link onClick={dismiss} to={source.url}>{source.label}</Link> : url ? <ExternalLink href={url}>{source.label}</ExternalLink> : source.kind === "entity" ? <Link onClick={dismiss} to={`/worlds/${worldId}?tab=entities&entity=${encodeURIComponent(source.id)}`}>{source.label}</Link> : <strong>{source.label}</strong>}
      {source.excerpt ? <blockquote>{source.excerpt}</blockquote> : null}
    </li>;
  })}</ul></Collapsible>;
}

const PROFILE_FIELDS = [["persona", "性格与习惯"], ["voice", "说话方式"], ["motivation", "动机与目标"], ["play_notes", "演法备注"]] as const;

function ProposalEditor({ proposal, onClose, onSaved }: { proposal: AuthoringProposal; onClose: () => void; onSaved: (proposal: AuthoringProposal) => void }) {
  const client = useAuthoringClient();
  const [operations, setOperations] = useState(proposal.operations);
  const patch = (index: number, update: Partial<AuthoringOperation>) => { setOperations((current) => current.map((operation, i) => i === index ? { ...operation, ...update } : operation)); };
  const patchProfile = (index: number, profile: NonNullable<AuthoringOperation["profile"]>, update: NonNullable<AuthoringOperation["profile"]>) => { patch(index, { profile: { ...profile, ...update } }); };
  const save = useAction(() => client.PATCH<AuthoringProposal>(`/authoring/proposals/${proposal.id}`, { body: { operations, expected_revision: proposal.revision } }), { invalidate: worldChangeKeys(proposal.world_id), onSuccess: onSaved, onError: () => true });
  return <Dialog open onClose={() => { if (!save.isPending) onClose(); }} title="编辑变更提案" footer={<><Button onClick={onClose} disabled={save.isPending}>取消</Button><Button className="button-primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存提案</Button></>}>
    <p className="authoring-hint">保存后仍需采纳，才会写入世界。</p><div className="world-form">{operations.map((operation, index) => <section className="authoring-edit-operation" key={index}><h3>{operationLabels[operation.action]}</h3>
      {operation.name !== undefined && operation.name !== null ? <Field label="名称"><TextInput value={operation.name} onChange={(name) => { patch(index, { name }); }} maxLength={120} /></Field> : null}
      {operation.summary !== undefined && operation.summary !== null ? <Field label="简介"><TextArea value={operation.summary} onChange={(summary) => { patch(index, { summary }); }} rows={4} /></Field> : null}
      {operation.statement !== undefined && operation.statement !== null ? <Field label="设定正文"><TextArea value={operation.statement} onChange={(statement) => { patch(index, { statement }); }} rows={4} /></Field> : null}
      {operation.description !== undefined && operation.description !== null ? <Field label="世界简介"><TextArea value={operation.description} onChange={(description) => { patch(index, { description }); }} rows={4} /></Field> : null}
      {operation.aliases ? <Field label="别名" hint="多个称呼用顿号分隔"><TextInput value={operation.aliases.join("、")} onChange={(value) => { patch(index, { aliases: value.split(/[、,，\n]/).map((alias) => alias.trim()).filter(Boolean) }); }} /></Field> : null}
      {operation.profile ? <>{PROFILE_FIELDS.map(([key, label]) => operation.profile?.[key] !== undefined && operation.profile[key] !== null ? <Field key={key} label={label}><TextArea value={operation.profile[key]} onChange={(value) => { patchProfile(index, operation.profile ?? {}, { [key]: value }); }} /></Field> : null)}{operation.profile.initial_beliefs ? <Field label="初始认知" hint="每行一条"><TextArea value={operation.profile.initial_beliefs.join("\n")} onChange={(value) => { patchProfile(index, operation.profile ?? {}, { initial_beliefs: value.split("\n").filter((line) => line.trim()) }); }} /></Field> : null}</> : null}
    </section>)}</div>{save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
  </Dialog>;
}

export function ProposalReview({ proposal: initial, compact = false }: { proposal: AuthoringProposal; compact?: boolean }) {
  const client = useAuthoringClient();
  const openAssistant = useAuthoring();
  const [picked, setPicked] = useState(() => initial.operations.map((_, index) => index));
  const [editing, setEditing] = useState(false);
  const [local, setLocal] = useState<AuthoringProposal | null>(null);
  const proposal = latestProposal(initial, local);
  const names = Object.fromEntries((useEntities(initial.world_id).data ?? []).map((entity) => [entity.id, entity.name]));
  const apply = useAction(() => client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/apply`, { body: { operation_indexes: picked, expected_revision: proposal.revision } }), {
    invalidate: worldChangeKeys(initial.world_id), successText: "所选内容已写入世界", onSuccess: setLocal, onError: () => true,
  });
  const reject = useAction(() => client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/reject`), {
    invalidate: worldChangeKeys(initial.world_id), successText: "提案已拒绝", onSuccess: setLocal, onError: () => true,
  });
  const reload = useAction(() => client.GET<AuthoringProposal>(`/authoring/proposals/${initial.id}`), {
    invalidate: worldChangeKeys(initial.world_id), onSuccess: (latest) => { setLocal(latest); apply.reset(); reject.reset(); }, onError: () => true,
  });
  const pending = proposal.status === "pending";
  const busy = apply.isPending || reject.isPending || reload.isPending;
  const error = apply.error ?? reject.error ?? reload.error;
  const conflict = isApiError(error) && error.status === 409;
  return <section className={`authoring-proposal${compact ? " is-compact" : ""}`} aria-label="审阅 AI 变更提案">
    <div className="authoring-proposal-heading"><h3>变更提案</h3><span className="badge">{{ pending: "待审阅", applied: "已处理", rejected: "已拒绝" }[proposal.status]}</span></div>
    <AuthoringContent content={proposal.summary} />
    {pending ? <p className="authoring-hint">采纳后写入世界；未选内容会在本次审阅中略过。</p> : null}
    {proposal.operations.length ? <div className="authoring-operations">{proposal.operations.map((operation, index) => {
      const accepted = proposal.applied_operation_indexes?.includes(index);
      const changes = operationChanges(operation, names);
      const title = operation.name ?? (typeof operation.before?.name === "string" ? operation.before.name : operation.entity_id ? names[operation.entity_id] : undefined);
      return <article className="authoring-operation" key={index}>
        <div className="authoring-operation-heading"><Checkbox checked={pending ? picked.includes(index) : Boolean(accepted)} disabled={!pending || busy} onChange={(checked) => { setPicked(checked ? [...picked, index] : picked.filter((item) => item !== index)); }} label={<><strong>{operationLabels[operation.action]}</strong>{title ? <span> · {title}</span> : null}</>} />{!pending ? <small>{proposal.status === "rejected" ? "已拒绝" : accepted ? "已采纳" : "已略过"}</small> : null}</div>
        <div className="authoring-diff">{changes.map((change) => <div key={change.key} className="authoring-diff-field"><span>{change.label}</span>{change.before ? <div className="authoring-diff-before"><small>原内容</small><p>{change.before}</p></div> : null}<div className="authoring-diff-after"><small>{change.before ? "修改后" : "新增内容"}</small><p>{change.after || "（清空）"}</p></div></div>)}</div>
      </article>;
    })}</div> : <p className="authoring-hint">这次没有生成变更。</p>}
    <AuthoringSources citations={proposal.citations} worldId={proposal.world_id} />
    {error ? <Banner tone="danger">{conflict ? "世界资料或提案已发生变化，本次没有写入。请检查最新提案，或基于最新资料重新生成。" : errorText(error)}{conflict ? <div className="toolbar"><Button loading={reload.isPending} onClick={() => { reload.mutate(); }}>加载最新提案</Button><Button onClick={() => { openAssistant({ worldId: proposal.world_id, prompt: `请基于最新的世界资料重新生成这份提案：\n${proposalPrompt(proposal, names)}`, mode: "edit" }); }}>重新生成提案</Button></div> : null}</Banner> : null}
    {pending ? <div className="toolbar authoring-proposal-actions"><Button className="button-primary" disabled={!picked.length || busy || conflict} loading={apply.isPending} onClick={() => { apply.mutate(); }}>采纳所选 {picked.length} 项</Button><Button disabled={busy || conflict} onClick={() => { setEditing(true); }}>编辑提案</Button><Button disabled={busy} onClick={() => { openAssistant({ worldId: proposal.world_id, mode: "edit", prompt: `请继续调整这份提案：\n${proposalPrompt(proposal, names)}\n调整要求：` }); }}>继续调整</Button><Button disabled={busy} loading={reject.isPending} onClick={() => { reject.mutate(); }}>拒绝提案</Button></div> : null}
    {editing ? <ProposalEditor proposal={proposal} onClose={() => { setEditing(false); }} onSaved={(saved) => { setLocal(saved); setEditing(false); }} /> : null}
  </section>;
}
