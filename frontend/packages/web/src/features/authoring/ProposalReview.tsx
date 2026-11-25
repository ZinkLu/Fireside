import { isApiError } from "@fireside/api-client";
import type { JsonObject } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { Banner, Button, Checkbox, Collapsible, Dialog, Field, Select, Tag, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useLocation } from "react-router";
import { useDocumentDirectory, useWorld } from "../../entities/world";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { modulePath, worldEditorPath } from "../../shared/modules";
import { ExternalLink } from "../../shared/ui/ExternalLink";
import { useNotify } from "../../shared/ui/notice";
import { EntryAttributes } from "./EntryAttributes";
import { useModule } from "../../entities/modules/api";
import { AuthoringContent } from "./AuthoringContent";
import { useAuthoringClient, targetChangeKeys } from "./api";
import { useAuthoring, useAuthoringDismiss, useAuthoringWorkspace } from "./context";
import {
  buildResolutionPayload,
  conflictFields,
  conflictReasonLabel,
  hasReviewConflicts,
  initialManualDraft,
  latestProposal,
  operationChanges,
  operationLabels,
  proposalPrompt,
  safeCitationUrl,
  splitPickedOperations,
  type ManualConflictDraft,
} from "./model";
import type { AuthoringCitation, AuthoringOperation, AuthoringProposal, AuthoringResolution, ConflictChoice } from "./types";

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

/** Re-type a generated attributes record: the contract erases its JsonValue schema to unknown. */
function attributeRecord(value: NonNullable<AuthoringOperation["attributes"]>): JsonObject {
  // SAFETY: Operation.attributes is server JSON per the generated schema, which erases
  // the JsonValue contract to unknown; the cast restores it without copying the record.
  return value as JsonObject;
}

/** Apply request body; `resolutions` is present only when conflicts were reviewed. */
interface ApplyProposalBody {
  operation_indexes: number[];
  expected_revision: number;
  resolutions?: AuthoringResolution[];
}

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
      {operation.attributes ? <fieldset><legend>属性</legend><EntryAttributes attributes={attributeRecord(operation.attributes)} onChange={attributes => { patch(index, { attributes }); }} disabled={save.isPending} /></fieldset> : null}
      {operation.body_markdown !== undefined && operation.body_markdown !== null ? <DocumentEditor label="提案正文" value={operation.body_markdown} onChange={body_markdown => { patch(index, { body_markdown }); }} disabled={save.isPending} /> : null}
      {operation.description !== undefined && operation.description !== null ? <Field label="世界简介"><TextArea value={operation.description} onChange={(description) => { patch(index, { description }); }} rows={4} /></Field> : null}
      {operation.aliases ? <Field label="别名"><TextInput value={operation.aliases.join("、")} onChange={(value) => { patch(index, { aliases: value.split(/[、,，\n]/).map((alias) => alias.trim()).filter(Boolean) }); }} /></Field> : null}
    </section>)}</div>{save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
  </Dialog>;
}

function ConflictThreeWayReview({
  operation,
  index,
  revision,
  names,
  choice,
  draft,
  busy,
  onChoice,
  onDraftChange,
}: {
  operation: AuthoringOperation;
  index: number;
  revision: number;
  names: Record<string, string>;
  choice?: ConflictChoice;
  draft?: ManualConflictDraft;
  busy: boolean;
  onChoice: (next: ConflictChoice) => void;
  onDraftChange: (next: ManualConflictDraft) => void;
}) {
  const [manualSeed, setManualSeed] = useState(0);
  const conflict = operation.conflict;

  if (!conflict) return null;
  const rows = conflictFields(conflict, names);
  const basePaneLabel = conflict.reason === "missing_baseline" ? "基准版本（记录不可用，仅显示提案前内容）" : "基准版本";
  const canUseProposal = conflict.reason !== "entity_deleted" && conflict.reason !== "missing_parent" && !(operation.action === "create_entity" && conflict.reason === "name_conflict");
  const canManual = conflict.reason !== "entity_deleted" && conflict.reason !== "missing_parent";
  const currentDraft = draft ?? initialManualDraft(operation, "theirs");

  const loadPreset = (source: "theirs" | "ours") => {
    onDraftChange(initialManualDraft(operation, source));
    setManualSeed((n) => n + 1);
  };

  return <div className="authoring-conflict-review" role="region" aria-label="冲突复核">
    <div className="authoring-conflict-header">
      <Tag tone="warning">需复核冲突</Tag>
      <span className="authoring-conflict-reason">{conflictReasonLabel(conflict.reason)}</span>
    </div>
    {rows.map((row) => <div key={row.key} className="authoring-conflict-field">
      <span className="authoring-conflict-field-label">{row.label}</span>
      <div className="authoring-conflict-grid">
        <div className="authoring-conflict-pane is-base">
          <small>{basePaneLabel}</small>
          {row.key === "body_markdown" && row.base ? <ProposalProse value={row.base} /> : <p>{row.base || "（无基准内容）"}</p>}
        </div>
        <div className="authoring-conflict-pane is-ours">
          <small>提案版本</small>
          {row.key === "body_markdown" && row.ours ? <ProposalProse value={row.ours} /> : <p>{row.ours || "（清空）"}</p>}
        </div>
        <div className="authoring-conflict-pane is-theirs">
          <small>当前文档</small>
          {row.key === "body_markdown" && row.theirs ? <ProposalProse value={row.theirs} /> : <p>{row.theirs || "（空）"}</p>}
        </div>
      </div>
    </div>)}
    <div className="authoring-conflict-choices" role="group" aria-label="冲突处理方式">
      <Button variant={choice === "use_proposal" ? "primary" : undefined} aria-pressed={choice === "use_proposal"} disabled={!canUseProposal || busy} onClick={() => { onChoice("use_proposal"); }}>采用提案版</Button>
      <Button variant={choice === "keep_current" ? "primary" : undefined} aria-pressed={choice === "keep_current"} disabled={busy} onClick={() => { onChoice("keep_current"); }}>保留现版</Button>
      <Button variant={choice === "manual" ? "primary" : undefined} aria-pressed={choice === "manual"} disabled={!canManual || busy} onClick={() => { onChoice("manual"); }}>手动编辑后采纳</Button>
    </div>
    {choice === "manual" ? <div className="authoring-conflict-manual">
      <div className="toolbar authoring-conflict-presets">
        <Button disabled={busy} onClick={() => { loadPreset("theirs"); }}>载入当前文档</Button>
        <Button disabled={busy} onClick={() => { loadPreset("ours"); }}>载入提案版本</Button>
      </div>
      {currentDraft.name !== undefined ? <Field label="名称"><TextInput value={currentDraft.name} onChange={(name) => { onDraftChange({ ...currentDraft, name }); }} maxLength={120} disabled={busy} /></Field> : null}
      {currentDraft.summary !== undefined ? <Field label="公开简介"><TextArea value={currentDraft.summary} onChange={(summary) => { onDraftChange({ ...currentDraft, summary }); }} disabled={busy} /></Field> : null}
      {currentDraft.description !== undefined ? <Field label="简介"><TextArea value={currentDraft.description} onChange={(description) => { onDraftChange({ ...currentDraft, description }); }} rows={3} disabled={busy} /></Field> : null}
      {currentDraft.aliases !== undefined ? <Field label="别名"><TextInput value={currentDraft.aliases.join("、")} onChange={(value) => { onDraftChange({ ...currentDraft, aliases: value.split(/[、,，\n]/).map((a) => a.trim()).filter(Boolean) }); }} disabled={busy} /></Field> : null}
      {currentDraft.attributes !== undefined ? <fieldset><legend>属性</legend><EntryAttributes attributes={currentDraft.attributes} onChange={(attributes) => { onDraftChange({ ...currentDraft, attributes }); }} disabled={busy} /></fieldset> : null}
      {currentDraft.body_markdown !== undefined ? <DocumentEditor key={`${String(revision)}-${String(index)}-${String(manualSeed)}`} label="手动编辑正文" value={currentDraft.body_markdown} onChange={(body_markdown) => { onDraftChange({ ...currentDraft, body_markdown }); }} disabled={busy} /> : null}
      {currentDraft.file_tree !== undefined ? <fieldset><legend>文档树</legend>
        {currentDraft.file_tree.map(node => <div className="toolbar" key={node.id}>
          {node.kind === "folder" ? <Field label="文件夹名称"><TextInput value={node.name} onChange={(name) => { onDraftChange({ ...currentDraft, file_tree: currentDraft.file_tree?.map(n => n.id === node.id ? { ...n, name } : n) }); }} disabled={busy} /></Field> : <span>{node.name || names[node.id] || node.id}</span>}
          <Field label="所属文件夹"><Select value={node.parent_id ?? ""} options={[
            { value: "", label: "根目录" }, ...(currentDraft.file_tree ?? []).filter(n => n.kind === "folder" && n.id !== node.id).map(n => ({ value: n.id, label: n.name })),
          ]} onChange={(value) => { onDraftChange({ ...currentDraft, file_tree: currentDraft.file_tree?.map(n => n.id === node.id ? { ...n, parent_id: value || null } : n) }); }} disabled={busy} /></Field>
        </div>)}
      </fieldset> : null}
    </div> : null}
  </div>;
}

export function ProposalReview({ proposal: initial, compact = false }: { proposal: AuthoringProposal; compact?: boolean }) {
  const client = useAuthoringClient();
  const notify = useNotify();
  const openAssistant = useAuthoring();
  const { context } = useAuthoringWorkspace();
  const [picked, setPicked] = useState(() => initial.operations.map((_, index) => index));
  const [editing, setEditing] = useState(false);
  const [local, setLocal] = useState<AuthoringProposal | null>(null);
  const [choices, setChoices] = useState<Partial<Record<number, ConflictChoice>>>({});
  const [manualDrafts, setManualDrafts] = useState<Partial<Record<number, ManualConflictDraft>>>({});
  const proposal = latestProposal(initial, local);
  const isRuleProposal = !proposal.module_id && context?.scope === "rule" && context.worldId === proposal.world_id;
  const entries = useDocumentDirectory(initial.world_id).data ?? [];
  const names = Object.fromEntries(entries.map((entity) => [entity.id, entity.name] as const));

  const apply = useAction(
    (vars: { operation_indexes: number[]; resolutions?: AuthoringResolution[] }) => {
      const body: ApplyProposalBody = {
        operation_indexes: vars.operation_indexes,
        expected_revision: proposal.revision,
      };

      if (vars.resolutions?.length) body.resolutions = vars.resolutions;

      return client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/apply`, { body });
    },
    {
      invalidate: targetChangeKeys(proposalTarget(initial)),
      onSuccess: (saved) => {
        setLocal(saved);

        if (saved.status === "applied") {
          setChoices({});
          setManualDrafts({});
          notify(
            saved.applied_operation_indexes.length
              ? `所选内容已写入${isRuleProposal ? "规则" : scopeLabel(initial)}`
              : "已保留当前内容，提案已处理",
            "success",
          );
        } else {
          setChoices({});
          setManualDrafts({});
        }
      },
      onError: () => true,
    },
  );

  const reject = useAction(() => client.POST<AuthoringProposal>(`/authoring/proposals/${initial.id}/reject`), {
    invalidate: targetChangeKeys(proposalTarget(initial)), successText: "提案已拒绝", onSuccess: setLocal, onError: () => true,
  });

  const reload = useAction(() => client.GET<AuthoringProposal>(`/authoring/proposals/${initial.id}`), {
    invalidate: targetChangeKeys(proposalTarget(initial)),
    onSuccess: (latest) => { setLocal(latest); setChoices({}); setManualDrafts({}); apply.reset(); reject.reset(); },
    onError: () => true,
  });

  const pending = proposal.status === "pending";
  const busy = apply.isPending || reject.isPending || reload.isPending;
  const error = apply.error ?? reject.error ?? reload.error;
  const conflict = isApiError(error) && error.status === 409;
  const needsReview = hasReviewConflicts(proposal);
  const { clean: pickedClean, conflicts: pickedConflicts } = splitPickedOperations(proposal, picked);
  const allPickedConflictsResolved = pickedConflicts.every((idx) => Boolean(choices[idx]));

  const submitApply = () => {
    const resolutions: AuthoringResolution[] = [];

    for (const idx of pickedConflicts) {
      const choice = choices[idx];
      const opConflict = proposal.operations[idx]?.conflict;

      if (choice && opConflict) {
        resolutions.push(buildResolutionPayload(idx, choice, opConflict, manualDrafts[idx]));
      }
    }

    apply.mutate({ operation_indexes: picked, resolutions });
  };

  return <section className={`authoring-proposal${compact ? " is-compact" : ""}`} aria-label="审阅 AI 变更提案">
    <div className="authoring-proposal-heading"><h3>变更提案</h3><Tag tone={proposal.status === "applied" ? "success" : proposal.status === "rejected" ? "danger" : "warning"}>{{ pending: needsReview ? "需复核冲突" : "待审阅", applied: "已处理", rejected: "已拒绝" }[proposal.status]}</Tag></div>
    {proposal.target ? <p className="authoring-hint">写入目标：{proposal.module_id ? `本模组「${proposal.target.name}」` : isRuleProposal ? `规则「${proposal.target.name}」` : `世界「${proposal.target.name}」`}</p> : null}
    <AuthoringContent content={proposal.summary} />
    {needsReview ? <Banner tone="warning">部分改动与当前内容存在冲突，尚未写入。请逐项选择处理方式后继续采纳，或仅采纳无冲突项。</Banner> : null}
    {proposal.operations.length ? <div className="authoring-operations">{proposal.operations.map((operation, index) => {
      const accepted = proposal.applied_operation_indexes.includes(index);
      const title = operation.name ?? operation.before?.name ?? (operation.entity_id ? names[operation.entity_id] : undefined);
      const isConflictOp = pending && operation.merge_status === "needs_review" && Boolean(operation.conflict);

      return <article className={`authoring-operation${isConflictOp ? " is-conflict" : ""}`} key={index}>
        <div className="authoring-operation-heading"><Checkbox checked={pending ? picked.includes(index) : accepted} disabled={!pending || busy} onChange={(checked) => { setPicked(checked ? [...picked, index] : picked.filter((item) => item !== index)); }} label={<><strong>{operationLabels[operation.action]}</strong>{title ? <span> · {title}</span> : null}</>} />{!pending ? <small>{proposal.status === "rejected" ? "已拒绝" : accepted ? "已采纳" : "已略过"}</small> : operation.merge_status === "clean" ? <small>无冲突</small> : null}</div>
        {isConflictOp ? <ConflictThreeWayReview
          operation={operation}
          index={index}
          revision={proposal.revision}
          names={names}
          choice={choices[index]}
          draft={manualDrafts[index]}
          busy={busy}
          onChoice={(next) => {
            setChoices((prev) => ({ ...prev, [index]: next }));

            if (next === "manual" && !manualDrafts[index]) {
              setManualDrafts((prev) => ({ ...prev, [index]: initialManualDraft(operation, "theirs") }));
            }
          }}
          onDraftChange={(next) => { setManualDrafts((prev) => ({ ...prev, [index]: next })); }}
        /> : <div className="authoring-diff">{operationChanges(operation).map((change) => <div key={change.key} className="authoring-diff-field"><span>{change.label}</span>{change.before ? <div className="authoring-diff-before"><small>原内容</small>{change.key === "body_markdown" ? <ProposalProse value={change.before} /> : <p>{change.before}</p>}</div> : null}<div className="authoring-diff-after"><small>{change.before ? "修改后" : "新增内容"}</small>{change.key === "body_markdown" && change.after ? <ProposalProse value={change.after} /> : <p>{change.after || "（清空）"}</p>}</div></div>)}</div>}
      </article>;
    })}</div> : <p className="authoring-hint">这次没有生成变更。</p>}
    <AuthoringSources citations={proposal.citations} worldId={proposal.world_id} moduleId={proposal.module_id} />
    {error ? <Banner tone="danger">{conflict ? "目标资料或提案已发生变化，本次没有写入。请检查最新提案，或基于最新资料重新生成。" : errorText(error)}{conflict ? <div className="toolbar"><Button loading={reload.isPending} onClick={() => { reload.mutate(); }}>加载最新提案</Button><Button onClick={() => { openAssistant({ ...proposalTarget(proposal), prompt: `Regenerate this proposal using the current documents:\n${proposalPrompt(proposal, names)}`, mode: "edit" }); }}>重新生成提案</Button></div> : null}</Banner> : null}
    {pending ? <div className="toolbar authoring-proposal-actions">
      <Button variant="primary" disabled={!picked.length || busy || conflict || (pickedConflicts.length > 0 && !allPickedConflictsResolved)} loading={apply.isPending} onClick={submitApply}>
        {pickedConflicts.length > 0 ? "确认冲突处理并采纳" : `采纳所选 ${String(picked.length)} 项`}
      </Button>
      {pickedConflicts.length > 0 && pickedClean.length > 0 ? <Button disabled={busy || conflict} loading={apply.isPending} onClick={() => { apply.mutate({ operation_indexes: pickedClean }); }}>仅采纳无冲突 {pickedClean.length} 项</Button> : null}
      <Button disabled={busy || conflict} onClick={() => { setEditing(true); }}>编辑提案</Button>
      <Button disabled={busy} onClick={() => { openAssistant({ ...proposalTarget(proposal), mode: "edit", prompt: `Revise this proposal:\n${proposalPrompt(proposal, names)}\nRequested changes:` }); }}>继续调整</Button>
      <Button disabled={busy} loading={reject.isPending} onClick={() => { reject.mutate(); }}>拒绝提案</Button>
    </div> : null}
    {editing ? <ProposalEditor proposal={proposal} onClose={() => { setEditing(false); }} onSaved={(saved) => { setLocal(saved); setChoices({}); setManualDrafts({}); setEditing(false); }} /> : null}
  </section>;
}
