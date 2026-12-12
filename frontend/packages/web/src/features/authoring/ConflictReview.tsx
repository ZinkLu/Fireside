import { fieldSplitMode } from "./proposalFields";
import authoringStyles from "./authoring.module.css";
import { DocumentEditor } from "@fireside/editor";
import { Button, Field, Select, Tag, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { EntryAttributes } from "./EntryAttributes";
import {
  conflictFields,
  conflictReasonLabel,
  initialManualDraft,
  type ManualConflictDraft,
} from "./model";
import {
  buildThreeWayDiff,
} from "./textDiff";
import type { AuthoringOperation, ConflictChoice } from "./types";
import { DiffSpans, CollapsedUnchanged } from "./ProposalComparison";

export function ConflictThreeWayReview({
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
                  ? <p><DiffSpans spans={item.baseSpans} /></p>
                  : <p className={authoringStyles["authoring-pane-empty"]}>{row.base ? "（本段新增）" : "（无基准内容）"}</p>}
              </div>
              <div data-testid="authoring-conflict-pane" data-version="ours" className={`${authoringStyles["authoring-conflict-pane"]} is-ours`} data-label="提案版本">
                {item.oursSpans.length
                  ? <p><DiffSpans spans={item.oursSpans} /></p>
                  : <p className={authoringStyles["authoring-pane-empty"]}>{row.ours ? "（本段已删除）" : "（清空）"}</p>}
              </div>
              <div data-testid="authoring-conflict-pane" data-version="theirs" className={`${authoringStyles["authoring-conflict-pane"]} is-theirs`} data-label="当前文档">
                {item.theirsSpans.length
                  ? <p><DiffSpans spans={item.theirsSpans} /></p>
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
