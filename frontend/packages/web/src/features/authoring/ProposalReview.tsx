import authoringStyles from "./authoring.module.css";
import { applyProposal, getProposal, rejectProposal, updateProposal } from "@/entities/authoring";
import { isApiError } from "@fireside/api-client";
import type { JsonObject } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { Banner, Button, Checkbox, Collapsible, Dialog, Field, Select, Tag, TextArea, TextInput, ExternalLink } from "@fireside/ui";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { useWorld } from "@/entities/worlds";
import { useDocumentDirectory } from "@/entities/documents";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { modulePath, worldEditorPath } from "@/entities/navigation";
import { useNotify } from "@/shared/ui/notice";
import { EntryAttributes } from "./EntryAttributes";
import { useModule } from "@/entities/modules";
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
import {
  buildThreeWayDiff,
  buildTwoWayDiff,
  circledNumber,
  type DiffSplitMode,
  type InlineDiffSpan,
  type PaneDiffSpan,
} from "./textDiff";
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

  return <Collapsible className={authoringStyles["authoring-reference"]} triggerClassName={authoringStyles["authoring-reference-toggle"]} summary={`参考资料（${String(citations.length)}）`}><ul className={authoringStyles["authoring-sources"]}>{citations.map((source, index) => {
    const url = safeCitationUrl(source.url);

    return <li key={`${source.kind}-${source.id}-${String(index)}`}>
      {url ? <ExternalLink href={url}>{source.label}</ExternalLink> : source.kind === "entity" ? <Link onClick={dismiss} to={entryPath(source.id)}>{source.label}</Link> : <span>{source.label}</span>}
      {source.excerpt ? <blockquote>{source.excerpt}</blockquote> : null}
    </li>;
  })}</ul></Collapsible>;
}

const proposalTarget = (proposal: AuthoringProposal) => proposal.module_id ? { worldId: "", moduleId: proposal.module_id } : { worldId: proposal.world_id };
const scopeLabel = (proposal: AuthoringProposal) => proposal.module_id ? "本模组" : "世界";
const fieldSplitMode = (key: string): DiffSplitMode => key === "file_tree" || key === "attributes" || key === "aliases" ? "lines" : "prose";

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

function renderInlineSpans(spans: readonly (InlineDiffSpan | PaneDiffSpan)[]) {
  return spans.map((span, index) => {
    if (span.kind === "removed") return <del key={index} data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{span.text}</del>;

    if (span.kind === "added") return <ins key={index} data-testid="authoring-ins" className={authoringStyles["authoring-ins"]}>{span.text}</ins>;

    return <span key={index}>{span.text}</span>;
  });
}

function CollapsedUnchanged({ paragraphs, mode }: { paragraphs: readonly string[]; mode: DiffSplitMode }) {
  const [open, setOpen] = useState(false);
  const unit = mode === "lines" ? "行" : "段";

  return <div className={`${authoringStyles["authoring-fold"]}${open ? " is-open" : ""}`}>
    <Button variant="ghost" size="sm" className={authoringStyles["authoring-fold-toggle"]} aria-expanded={open} onClick={() => { setOpen((prev) => !prev); }}>
      {open ? `收起 ${String(paragraphs.length)} ${unit}未改动内容` : `展开 ${String(paragraphs.length)} ${unit}未改动内容`}
    </Button>
    {open ? <div className={`${authoringStyles["authoring-fold-body"]}${mode === "lines" ? " is-lines" : ""}`}>
      {paragraphs.map((text, index) => <p key={index}>{text}</p>)}
    </div> : null}
  </div>;
}

function TwoWayFieldComparison({
  fieldKey,
  before,
  after,
}: {
  fieldKey: string;
  before: string;
  after: string;
}) {
  const mode = fieldSplitMode(fieldKey);

  if (!before && after) {
    return fieldKey === "body_markdown"
      ? <div className={authoringStyles["authoring-paper-prose"]}><AuthoringContent content={after} /></div>
      : <p className={`${authoringStyles["authoring-paper-value"]}${mode === "lines" ? " is-lines" : ""}`}>{after}</p>;
  }

  if (before && !after) {
    return <p className={`${authoringStyles["authoring-diff-paragraph"]} is-removed${mode === "lines" ? " is-lines" : ""}`}>
      <del data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{before}</del>
    </p>;
  }

  const items = buildTwoWayDiff(before, after, mode);

  return <div className={`${authoringStyles["authoring-diff-flow"]}${mode === "lines" ? " is-lines" : ""}`}>
    {items.map((item, idx) => {
      if (item.kind === "collapsed") return <CollapsedUnchanged key={idx} paragraphs={item.paragraphs} mode={mode} />;

      if (item.kind === "added") {
        return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-added`}><ins data-testid="authoring-ins" className={authoringStyles["authoring-ins"]}>{item.after}</ins></p>;
      }

      if (item.kind === "removed") {
        return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-removed`}><del data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{item.before}</del></p>;
      }

      return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-modified`}>{renderInlineSpans(item.spans)}</p>;
    })}
  </div>;
}

function ProposalEditor({ proposal, onClose, onSaved }: { proposal: AuthoringProposal; onClose: () => void; onSaved: (proposal: AuthoringProposal) => void }) {
  const client = useAuthoringClient();
  const module = useModule(proposal.module_id ?? "");
  const world = useWorld(proposal.module_id ? undefined : proposal.world_id);
  const schema = module.data?.rule_schema ?? world.data?.rule_schema;
  const [operations, setOperations] = useState(proposal.operations);
  const patch = (index: number, update: Partial<AuthoringOperation>) => { setOperations((current) => current.map((operation, i) => i === index ? { ...operation, ...update } : operation)); };
  const save = useAction(() => updateProposal(client, proposal.id, { operations, expected_revision: proposal.revision }), { invalidate: targetChangeKeys(proposalTarget(proposal)), onSuccess: onSaved, onError: () => true });

  return <Dialog open onClose={() => { if (!save.isPending) onClose(); }} title="编辑变更提案" footer={<><Button onClick={onClose} disabled={save.isPending}>取消</Button><Button variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存提案</Button></>}>
    <div className="world-form">{operations.map((operation, index) => <section className={authoringStyles["authoring-edit-operation"]} key={index}><h3>{operationLabels[operation.action]}</h3>
      {operation.file_tree && <fieldset><legend>文档树</legend>
        {operation.file_tree.map(node => <div className="toolbar" key={node.id}>
          {node.kind === "folder" ? <Field label="文件夹名称"><TextInput value={node.name} onChange={name => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,name} : n)}); }} /></Field> : <span>{node.name || node.id}</span>}
          <Field label="所属文件夹"><Select triggerClassName={authoringStyles["authoring-choice-control"]} value={node.parent_id ?? ""} options={[
            {value:"",label:"根目录"}, ...(operation.file_tree ?? []).filter(n => n.kind === "folder" && n.id !== node.id).map(n => ({value:n.id,label:n.name})),
          ]} onChange={value => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,parent_id:value || null} : n)}); }} /></Field>
        </div>)}
      </fieldset>}
      {operation.name !== undefined && operation.name !== null ? <Field label="名称"><TextInput value={operation.name} onChange={(name) => { patch(index, { name }); }} maxLength={120} /></Field> : null}
      {schema && (operation.action === "create_entity" || operation.doc_type) ? <Field label="文档类型">
        <Select triggerClassName={authoringStyles["authoring-choice-control"]} value={operation.doc_type ?? "text"}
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
    <div className={authoringStyles["authoring-conflict-toolbar"]}>
      <div className={authoringStyles["authoring-conflict-header"]}>
        <Tag className={authoringStyles["authoring-conflict-badge"]} tone="warning">需复核冲突</Tag>
        <span className={authoringStyles["authoring-conflict-reason"]}>{conflictReasonLabel(conflict.reason)}</span>
      </div>
      <div className={authoringStyles["authoring-conflict-choices"]} role="group" aria-label="冲突处理方式">
        <Button size="sm" variant={choice === "use_proposal" ? "primary" : undefined} aria-pressed={choice === "use_proposal"} disabled={!canUseProposal || busy} onClick={() => { onChoice("use_proposal"); }}>采用提案版</Button>
        <Button size="sm" variant={choice === "keep_current" ? "primary" : undefined} aria-pressed={choice === "keep_current"} disabled={busy} onClick={() => { onChoice("keep_current"); }}>保留现版</Button>
        <Button size="sm" variant={choice === "manual" ? "primary" : undefined} aria-pressed={choice === "manual"} disabled={!canManual || busy} onClick={() => { onChoice("manual"); }}>手动编辑后采纳</Button>
      </div>
    </div>

    {rows.map((row) => {
      const mode = fieldSplitMode(row.key);
      const items = buildThreeWayDiff(row.base, row.ours, row.theirs, mode);

      return <div key={row.key} className={authoringStyles["authoring-conflict-field"]}>
        <span className={authoringStyles["authoring-conflict-field-label"]}>{row.label}</span>
        <div className={authoringStyles["authoring-conflict-colheads"]}>
          <span className={`${authoringStyles["authoring-conflict-colhead"]} is-base`}>{basePaneLabel}</span>
          <span className={`${authoringStyles["authoring-conflict-colhead"]} is-ours`}>提案版本</span>
          <span className={`${authoringStyles["authoring-conflict-colhead"]} is-theirs`}>当前文档</span>
        </div>
        <div className={authoringStyles["authoring-conflict-rows"]}>
          {items.length ? items.map((item, itemIdx) => {
            if (item.kind === "collapsed") {
              return <CollapsedUnchanged key={itemIdx} paragraphs={item.paragraphs} mode={mode} />;
            }

            return <div key={itemIdx} className={`${authoringStyles["authoring-conflict-grid"]} is-status-${item.status}${mode === "lines" ? " is-lines" : ""}`}>
              <div data-testid="authoring-conflict-pane" data-version="base" className={`${authoringStyles["authoring-conflict-pane"]} is-base`} data-label="基准版本">
                {item.baseSpans.length
                  ? <p>{renderInlineSpans(item.baseSpans)}</p>
                  : <p className={authoringStyles["authoring-pane-empty"]}>{row.base ? "（本段新增）" : "（无基准内容）"}</p>}
              </div>
              <div data-testid="authoring-conflict-pane" data-version="ours" className={`${authoringStyles["authoring-conflict-pane"]} is-ours`} data-label="提案版本">
                {item.oursSpans.length
                  ? <p>{renderInlineSpans(item.oursSpans)}</p>
                  : <p className={authoringStyles["authoring-pane-empty"]}>{row.ours ? "（本段已删除）" : "（清空）"}</p>}
              </div>
              <div data-testid="authoring-conflict-pane" data-version="theirs" className={`${authoringStyles["authoring-conflict-pane"]} is-theirs`} data-label="当前文档">
                {item.theirsSpans.length
                  ? <p>{renderInlineSpans(item.theirsSpans)}</p>
                  : <p className={authoringStyles["authoring-pane-empty"]}>{row.theirs ? "（本段已删除）" : "（空）"}</p>}
              </div>
            </div>;
          }) : <div className={authoringStyles["authoring-conflict-grid"]}>
            <div data-testid="authoring-conflict-pane" data-version="base" className={`${authoringStyles["authoring-conflict-pane"]} is-base`} data-label="基准版本"><p className={authoringStyles["authoring-pane-empty"]}>（无基准内容）</p></div>
            <div data-testid="authoring-conflict-pane" data-version="ours" className={`${authoringStyles["authoring-conflict-pane"]} is-ours`} data-label="提案版本"><p className={authoringStyles["authoring-pane-empty"]}>（清空）</p></div>
            <div data-testid="authoring-conflict-pane" data-version="theirs" className={`${authoringStyles["authoring-conflict-pane"]} is-theirs`} data-label="当前文档"><p className={authoringStyles["authoring-pane-empty"]}>（空）</p></div>
          </div>}
        </div>
      </div>;
    })}

    {choice === "manual" ? <div className={authoringStyles["authoring-conflict-manual"]}>
      <div className={`toolbar ${authoringStyles["authoring-conflict-presets"]}`}>
        <Button size="sm" disabled={busy} onClick={() => { loadPreset("theirs"); }}>载入当前文档</Button>
        <Button size="sm" disabled={busy} onClick={() => { loadPreset("ours"); }}>载入提案版本</Button>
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
          <Field label="所属文件夹"><Select triggerClassName={authoringStyles["authoring-choice-control"]} value={node.parent_id ?? ""} options={[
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
  const [wide, setWide] = useState(false);
  const [local, setLocal] = useState<AuthoringProposal | null>(null);
  const [choices, setChoices] = useState<Partial<Record<number, ConflictChoice>>>({});
  const [manualDrafts, setManualDrafts] = useState<Partial<Record<number, ManualConflictDraft>>>({});
  const sectionRef = useRef<HTMLElement>(null);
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

      return applyProposal(client, initial.id, body);
    },
    {
      invalidate: targetChangeKeys(proposalTarget(initial)),
      onSuccess: (saved) => {
        setLocal(saved);

        if (saved.status === "applied") {
          setChoices({});
          setManualDrafts({});
          setWide(false);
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

  const reject = useAction(() => rejectProposal(client, initial.id), {
    invalidate: targetChangeKeys(proposalTarget(initial)), successText: "提案已拒绝", onSuccess: (saved) => { setLocal(saved); setWide(false); }, onError: () => true,
  });

  const reload = useAction(() => getProposal(client, initial.id), {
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

  const prevNeedsReview = useRef(needsReview);
  useEffect(() => {
    if (!prevNeedsReview.current && needsReview) {
      const reduced = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const target = sectionRef.current?.querySelector(".authoring-conflict-review") ?? sectionRef.current;
      target?.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
    }

    prevNeedsReview.current = needsReview;
  }, [needsReview]);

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

  const sectionClasses = [
    "authoring-proposal",
    compact ? "is-compact" : "",
    pending ? "is-pending" : "",
    needsReview ? "has-conflict" : "",
    pending && wide ? "is-wide" : "",
  ].filter(Boolean).join(" ");

  return <section ref={sectionRef} className={sectionClasses} aria-label="审阅 AI 变更提案">
    <div className={authoringStyles["authoring-proposal-heading"]}>
      <h3>变更提案</h3>
      <div className={authoringStyles["authoring-proposal-heading-meta"]}>
        {pending && !needsReview ? <Button variant="ghost" size="sm" className={authoringStyles["authoring-wide-toggle"]} aria-pressed={wide} onClick={() => { setWide((prev) => !prev); }}>{wide ? "收起宽幅" : "宽幅审阅"}</Button> : null}
        <Tag tone={proposal.status === "applied" ? "success" : proposal.status === "rejected" ? "danger" : "warning"}>{{ pending: needsReview ? "需复核冲突" : "待审阅", applied: "已处理", rejected: "已拒绝" }[proposal.status]}</Tag>
      </div>
    </div>
    {proposal.target ? <p className={authoringStyles["authoring-hint"]}>写入目标：{proposal.module_id ? `本模组「${proposal.target.name}」` : isRuleProposal ? `规则「${proposal.target.name}」` : `世界「${proposal.target.name}」`}</p> : null}
    <AuthoringContent content={proposal.summary} />
    {needsReview ? <Banner tone="warning">部分改动与当前内容存在冲突，尚未写入。请逐项选择处理方式后继续采纳，或仅采纳无冲突项。</Banner> : null}
    {proposal.operations.length ? <div className={authoringStyles["authoring-operations"]}>{proposal.operations.map((operation, index) => {
      const accepted = proposal.applied_operation_indexes.includes(index);
      const title = operation.name ?? operation.before?.name ?? (operation.entity_id ? names[operation.entity_id] : undefined);
      const isConflictOp = pending && operation.merge_status === "needs_review" && Boolean(operation.conflict);
      const changes = isConflictOp ? [] : operationChanges(operation);
      const isPureAddition = !isConflictOp && (operation.action === "create_entity" || (changes.length > 0 && changes.every((change) => !change.before)));

      return <article data-testid="authoring-operation" className={`${authoringStyles["authoring-operation"]}${isConflictOp ? " is-conflict" : ""}${isPureAddition ? " is-addition" : ""}`} key={index}>
        <div className={authoringStyles["authoring-operation-heading"]}>
          <div className={authoringStyles["authoring-operation-title"]}>
            <span data-testid="authoring-op-num" className={authoringStyles["authoring-op-num"]} aria-hidden="true">{circledNumber(index)}</span>
            <Checkbox tone="paper" checked={pending ? picked.includes(index) : accepted} disabled={!pending || busy} onChange={(checked) => { setPicked(checked ? [...picked, index] : picked.filter((item) => item !== index)); }} label={<><strong>{operationLabels[operation.action]}</strong>{title ? <span> · {title}</span> : null}</>} />
          </div>
          {!pending
            ? <small className={authoringStyles["authoring-op-status"]}>{proposal.status === "rejected" ? "已拒绝" : accepted ? "已采纳" : "已略过"}</small>
            : isConflictOp
              ? <span className={`${authoringStyles["authoring-op-badge"]} is-conflict`}>需复核</span>
              : isPureAddition
                ? <span className={`${authoringStyles["authoring-op-badge"]} is-addition`}>新增内容</span>
                : operation.merge_status === "clean"
                  ? <small className={authoringStyles["authoring-op-status"]}>无冲突</small>
                  : <span className={authoringStyles["authoring-op-badge"]}>修订</span>}
        </div>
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
        /> : <div className={authoringStyles["authoring-diff"]}>{changes.map((change) => <div key={change.key} className={authoringStyles["authoring-diff-field"]}>
          <div className={authoringStyles["authoring-diff-field-head"]}>
            <span className={authoringStyles["authoring-diff-label"]}>{change.label}</span>
            {!isPureAddition && !change.before && change.after ? <small className={authoringStyles["authoring-diff-field-tag"]}>新增</small> : null}
            {change.before && !change.after ? <small className={`${authoringStyles["authoring-diff-field-tag"]} is-removed`}>已清空</small> : null}
          </div>
          <TwoWayFieldComparison fieldKey={change.key} before={change.before} after={change.after} />
        </div>)}</div>}
      </article>;
    })}</div> : <p className={authoringStyles["authoring-hint"]}>这次没有生成变更。</p>}
    <AuthoringSources citations={proposal.citations} worldId={proposal.world_id} moduleId={proposal.module_id} />
    {error ? <Banner tone="danger">{conflict ? "目标资料或提案已发生变化，本次没有写入。请检查最新提案，或基于最新资料重新生成。" : errorText(error)}{conflict ? <div className="toolbar"><Button loading={reload.isPending} onClick={() => { reload.mutate(); }}>加载最新提案</Button><Button onClick={() => { openAssistant({ ...proposalTarget(proposal), prompt: `Regenerate this proposal using the current documents:\n${proposalPrompt(proposal, names)}`, mode: "edit" }); }}>重新生成提案</Button></div> : null}</Banner> : null}
    {pending ? <div className={`toolbar ${authoringStyles["authoring-proposal-actions"]}`}>
      <Button size="sm" variant="primary" disabled={!picked.length || busy || conflict || (pickedConflicts.length > 0 && !allPickedConflictsResolved)} loading={apply.isPending} onClick={submitApply}>
        {pickedConflicts.length > 0 ? "确认冲突处理并采纳" : `采纳所选 ${String(picked.length)} 项`}
      </Button>
      {pickedConflicts.length > 0 && pickedClean.length > 0 ? <Button size="sm" disabled={busy || conflict} loading={apply.isPending} onClick={() => { apply.mutate({ operation_indexes: pickedClean }); }}>仅采纳无冲突 {pickedClean.length} 项</Button> : null}
      <Button size="sm" disabled={busy || conflict} onClick={() => { setEditing(true); }}>编辑提案</Button>
      <Button size="sm" disabled={busy} onClick={() => { openAssistant({ ...proposalTarget(proposal), mode: "edit", prompt: `Revise this proposal:\n${proposalPrompt(proposal, names)}\nRequested changes:` }); }}>继续调整</Button>
      <Button size="sm" disabled={busy} loading={reject.isPending} onClick={() => { reject.mutate(); }}>拒绝提案</Button>
    </div> : null}
    {editing ? <ProposalEditor proposal={proposal} onClose={() => { setEditing(false); }} onSaved={(saved) => { setLocal(saved); setChoices({}); setManualDrafts({}); setEditing(false); }} /> : null}
  </section>;
}
