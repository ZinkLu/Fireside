import { CardComparison } from "./CardComparison";
import authoringStyles from "./authoring.module.css";
import { applyProposal, getProposal, rejectProposal } from "@/entities/authoring";
import { isApiError } from "@fireside/api-client";
import { Banner, Button, Checkbox, Tag } from "@fireside/ui";
import { useEffect, useRef, useState } from "react";
import { useDocumentDirectory } from "@/entities/documents";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { useNotify } from "@/shared/ui/notice";
import { AuthoringContent } from "./AuthoringContent";
import { useAuthoringClient, targetChangeKeys } from "./api";
import { useAuthoring, useAuthoringWorkspace } from "./context";
import {
  buildResolutionPayload,
  hasReviewConflicts,
  initialManualDraft,
  latestProposal,
  operationChanges,
  operationLabels,
  proposalPrompt,
  splitPickedOperations,
  type ManualConflictDraft,
} from "./model";
import {
  circledNumber,
} from "./textDiff";
import type { AuthoringProposal, AuthoringResolution, ConflictChoice } from "./types";
import { AuthoringSources } from "./AuthoringSources";
import { proposalTarget, scopeLabel } from "./proposalFields";
import { TwoWayFieldComparison } from "./ProposalComparison";
import { ProposalEditor } from "./ProposalEditor";
import { ConflictThreeWayReview } from "./ConflictReview";

/** Apply request body; `resolutions` is present only when conflicts were reviewed. */
interface ApplyProposalBody {
  operation_indexes: number[];
  expected_revision: number;
  resolutions?: AuthoringResolution[];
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
            <Checkbox checked={pending ? picked.includes(index) : accepted} disabled={!pending || busy} onChange={(checked) => { setPicked(checked ? [...picked, index] : picked.filter((item) => item !== index)); }} label={<><strong>{operationLabels[operation.action]}</strong>{title ? <span> · {title}</span> : null}</>} />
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
        {(operation.doc_type ?? operation.before?.doc_type) === "table_ui" ? <CardComparison operation={operation} proposal={proposal} /> : null}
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

export { AuthoringSources } from "./AuthoringSources";
