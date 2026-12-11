import authoringStyles from "./authoring.module.css";
import { Field, Select } from "@fireside/ui";
import { useState } from "react";
import { QueryState } from "@/entities/queries";
import { useAuthoringProposals } from "./api";
import { ProposalReview } from "./ProposalReview";
import type { ConversationTarget } from "./conversationState";
import type { AuthoringProposal } from "./types";

function proposalLabel(proposal: AuthoringProposal) {
  const summary = proposal.summary.trim().replace(/\s+/g, " ");
  const title = summary.length > 52 ? `${summary.slice(0, 52)}…` : summary || "变更提案";
  const time = new Date(proposal.created_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });

  return `${title} · ${time}`;
}

/** Review all proposals for the current world or module. */
export function WorldProposalHistory({ target }: { target: ConversationTarget }) {
  const proposals = useAuthoringProposals(target);
  const [status, setStatus] = useState<"pending" | "resolved">("pending");
  const [selectedId, setSelectedId] = useState("");

  return <QueryState q={proposals} loading="正在读取已保存的提案…">{items => {
    const pending = items.filter(proposal => proposal.status === "pending");
    const resolved = items.filter(proposal => proposal.status !== "pending");
    const visible = status === "pending" ? pending : resolved;
    const selected = visible.find(proposal => proposal.id === selectedId) ?? visible.at(0);

    return <div className="authoring-proposal-browser">
      <div className={authoringStyles["authoring-review-controls"]}>
        <Field label="提案状态"><Select triggerClassName={authoringStyles["authoring-choice-control"]} value={status} onChange={next => { setStatus(next); setSelectedId(""); }} options={[{ value: "pending", label: `待审阅 · ${String(pending.length)}` }, { value: "resolved", label: `已处理 · ${String(resolved.length)}` }]} /></Field>
        {selected ? <Field label="选择提案"><Select triggerClassName={authoringStyles["authoring-choice-control"]} value={selected.id} onChange={setSelectedId} options={visible.map(proposal => ({ value: proposal.id, label: proposalLabel(proposal) }))} /></Field> : null}
      </div>
      {selected ? <ProposalReview key={selected.id} proposal={selected} compact /> : <p className={authoringStyles["authoring-hint"]}>{status === "pending" ? "此刻没有待审阅的改动提案。" : "还没有审阅过的历史提案。"}</p>}
    </div>;
  }}</QueryState>;
}
