// 右栏：幕总结（三栏 + 裁决）/ 诊断 / 对照。角色视图下不显示——那是作者才看得见的东西。
import { ComparisonPanel, DiagnosisPanel, SummaryPanel, Tabs } from "@fireside/ui";
import type { ActSummaryView, ComparisonView } from "@fireside/ui";
import { useEffect, useMemo, useState } from "react";

import { api } from "./api";
import type { ActView, BranchFactsView, ChannelBundle, TimelineView } from "./api";
import type { Comparison, DiagnosisReport } from "./domain";
import { usageText } from "./format";

interface RightPanelProps {
  bundle: ChannelBundle;
  branchId: string;
  timeline: TimelineView | null;
  facts: BranchFactsView | null;
  report: DiagnosisReport | null;
  viewer: string;
  model: string;
  onError: (message: string) => void;
  onChanged: () => Promise<void>;
}

function summaryOf(view: ActView | null, statementOf: (id: string) => string, trpg: boolean): ActSummaryView | null {
  const s = view?.act.summary;
  if (!view || !s) return null;
  const accepted = new Set(view.accepted_candidate_ids);
  const acceptedTerminations = new Set(view.accepted_termination_ids);
  const dismissed = new Set(s.dismissed_ids);
  return {
    actNo: view.act.no,
    attainment: s.attainment,
    deviations: s.deviations,
    trpg,
    candidates: s.fact_candidates.map((f) => ({
      id: f.id,
      statement: f.statement,
      accepted: accepted.has(f.id),
      dismissed: dismissed.has(f.id),
      conflictWith: s.conflicts[f.id] ? statementOf(s.conflicts[f.id]) : undefined,
    })),
    terminations: s.termination_candidates.map((t) => ({
      id: t.id,
      statement: statementOf(t.fact_id),
      reason: t.reason,
      accepted: acceptedTerminations.has(t.id),
      dismissed: dismissed.has(t.id),
    })),
  };
}

export function RightPanel({
  bundle,
  branchId,
  timeline,
  facts,
  report,
  viewer,
  model,
  onError,
  onChanged,
}: RightPanelProps) {
  const [tab, setTab] = useState("summary");
  const [otherId, setOtherId] = useState("");
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [comparing, setComparing] = useState(false);
  const trpg = bundle.channel.mode === "trpg";

  const others = useMemo(() => bundle.branches.filter((b) => b.id !== branchId), [bundle.branches, branchId]);
  useEffect(() => {
    setComparison(null);
    setOtherId((cur) => (others.some((b) => b.id === cur) ? cur : (others[0]?.id ?? "")));
  }, [others]);

  const statementOf = useMemo(() => {
    const map = new Map<string, string>();
    [...(facts?.effective ?? []), ...(facts?.terminated ?? []), ...(facts?.elsewhere ?? [])].forEach((f) =>
      map.set(f.id, f.statement),
    );
    return (id: string) => map.get(id) ?? "（已删除的设定）";
  }, [facts]);

  if (viewer) {
    return (
      <aside className="summary">
        <p className="dim">角色视图下不显示幕总结、诊断与对照——那是作者才看得见的东西。</p>
      </aside>
    );
  }

  const source = timeline?.draft ?? timeline?.entries[timeline.entries.length - 1] ?? null;
  const act = (fn: () => Promise<unknown>) => {
    fn()
      .then(onChanged)
      .catch((e: Error) => onError(e.message));
  };

  const nameOfBranch = (id: string) => bundle.branches.find((b) => b.id === id)?.name ?? "？";
  const comparisonView: ComparisonView | null = comparison && {
    forkActNo: comparison.fork_act_no,
    nameA: nameOfBranch(comparison.branch_a),
    nameB: nameOfBranch(comparison.branch_b),
    depths: comparison.depths.map((d) => ({
      depth: d.depth,
      actNo: comparison.fork_act_no + d.depth,
      onlyA: d.only_a,
      onlyB: d.only_b,
      shared: d.shared,
      difference: d.difference,
      pendingSide: d.act_no_a === null ? "a" : d.act_no_b === null ? "b" : null,
    })),
    finalOnlyA: comparison.final_only_a,
    finalOnlyB: comparison.final_only_b,
    fates: comparison.fates.map((f) => ({ character: f.character, onlyA: f.only_a, onlyB: f.only_b })),
    usage: comparison.usage.requests ? usageText(comparison.usage) : "（全部命中已比过的记录，没有花费）",
  };

  return (
    <aside className="summary">
      <Tabs
        items={[
          { value: "summary", label: "幕总结" },
          { value: "diagnosis", label: "诊断" },
          { value: "compare", label: "对照" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "summary" && (
        <SummaryPanel
          summary={summaryOf(source, statementOf, trpg)}
          onAccept={(id) => source && act(() => api.acceptCandidate(source.act.id, id))}
          onDismiss={(id) => source && act(() => api.dismiss(source.act.id, id))}
          onAcceptTermination={(id) => source && act(() => api.acceptTermination(source.act.id, id))}
        />
      )}
      {tab === "diagnosis" && report && (
        <DiagnosisPanel
          tipActNo={report.tip_act_no}
          trpg={trpg}
          dead={report.dead_settings.map((x) => ({
            id: x.fact.id,
            statement: x.fact.statement,
            bornActNo: x.born_act_no,
            lastReferencedActNo: x.last_referenced_act_no,
            idleActs: x.idle_acts,
          }))}
          dangling={report.dangling.map((x) => ({
            id: x.fact.id,
            statement: x.fact.statement,
            bornActNo: x.born_act_no,
            lastReferencedActNo: x.last_referenced_act_no,
            idleActs: x.idle_acts,
          }))}
          ooc={report.ooc_notes.map((x) => ({ actNo: x.act_no, speaker: x.speaker, content: x.content }))}
        />
      )}
      {tab === "compare" && (
        <ComparisonPanel
          others={others.map((b) => ({ id: b.id, name: b.name }))}
          otherId={otherId}
          onOtherChange={(id) => {
            setOtherId(id);
            setComparison(null);
          }}
          busy={comparing}
          result={comparisonView}
          onCompare={() => {
            setComparing(true);
            api
              .compare(branchId, otherId, model)
              .then(setComparison)
              .catch((e: Error) => onError(e.message))
              .finally(() => setComparing(false));
          }}
        />
      )}
    </aside>
  );
}
