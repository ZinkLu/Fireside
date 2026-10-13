// 设定的写操作：修订 / 撤回 / 收进世界 / 谁知道 / 手写 / 捡回。
import type { Entity, Fact, Knowledge, PickResult, Presentation } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, MultiCheck, Select, TextArea } from "@fireside/ui";
import { useState } from "react";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";

const FACT_KEYS = [["facts"], ["graph"], ["fact"]];

export function KnowledgePicker({ value, onChange, characters }: { value: Knowledge; onChange: (k: Knowledge) => void; characters: Entity[] }) {
  return (
    <span>
      <Select
        aria-label="谁知道"
        value={value.scope}
        options={[
          { value: "common", label: terms.knowledge.common },
          { value: "secret", label: terms.knowledge.secret },
        ]}
        onChange={(scope) => { onChange({ ...value, scope }); }}
      />
      {value.scope === "secret" ? (
        <MultiCheck options={characters.map((c) => ({ value: c.id, label: c.name }))} value={value.known_by} onChange={(known_by) => { onChange({ ...value, known_by }); }} />
      ) : null}
    </span>
  );
}

export function HandwriteFactForm({ worldId, characters }: { worldId: string; characters: Entity[] }) {
  const c = useClient();
  const [statement, setStatement] = useState("");
  const [knowledge, setKnowledge] = useState<Knowledge>({ scope: "common", known_by: [] });
  const [presentation, setPresentation] = useState<Presentation>("boxed");
  const add = useAction(() => c.POST<Fact>(`/worlds/${worldId}/facts`, { body: { statement, knowledge, presentation } }), {
    invalidate: FACT_KEYS,
    onSuccess: () => { setStatement(""); },
  });
  return (
    <fieldset>
      <legend>手写一条{terms.fact}</legend>
      <Field label="一句话"><TextArea value={statement} onChange={setStatement} /></Field>
      <Field group label="谁知道"><KnowledgePicker value={knowledge} onChange={setKnowledge} characters={characters} /></Field>
      <Field label="导出时">
        <Select
          value={presentation}
          options={[{ value: "boxed", label: terms.presentation.boxed }, { value: "gm_notes", label: terms.presentation.gm_notes }]}
          onChange={setPresentation}
        />
      </Field>
      <Button disabled={!statement.trim()} loading={add.isPending} onClick={() => { add.mutate(); }}>写下</Button>
    </fieldset>
  );
}

export function FactActions({ fact, characters }: { fact: Fact; characters: Entity[] }) {
  const c = useClient();
  const [mode, setMode] = useState<"none" | "revise" | "knowledge">("none");
  const [text, setText] = useState(fact.statement);
  const [knowledge, setKnowledge] = useState<Knowledge>(fact.knowledge);
  const done = () => { setMode("none"); };
  const revise = useAction(() => c.POST(`/facts/${fact.id}/revise`, { body: { statement: text } }), { invalidate: FACT_KEYS, onSuccess: done, successText: "已修订，旧设定已失效" });
  const retract = useAction(() => c.POST(`/facts/${fact.id}/retract`, { body: {} }), { invalidate: FACT_KEYS });
  const promote = useAction(() => c.POST(`/facts/${fact.id}/promote`, { body: {} }), { invalidate: FACT_KEYS, successText: "已加入世界设定，对所有故事线生效" });
  const setKn = useAction(() => c.PATCH(`/facts/${fact.id}/knowledge`, { body: { knowledge } }), { invalidate: FACT_KEYS, onSuccess: done });
  return (
    <span>
      {fact.layer === "channel" ? <Button loading={promote.isPending} onClick={() => { promote.mutate(); }}>{terms.promote}</Button> : null}{" "}
      <Button onClick={() => { setMode(mode === "revise" ? "none" : "revise"); }}>修订</Button>{" "}
      <Button onClick={() => { setMode(mode === "knowledge" ? "none" : "knowledge"); }}>谁知道</Button>{" "}
      <ConfirmButton
        danger
        loading={retract.isPending}
        confirmation="这条设定将失效，修订记录会保留原内容。"
        confirmedLabel="撤回设定"
        onConfirm={() => { retract.mutate(); }}
      >
        撤回
      </ConfirmButton>
      {mode === "revise" ? (
        <div>
          <TextArea aria-label="修订内容" value={text} onChange={setText} /> <Button loading={revise.isPending} disabled={!text.trim()} onClick={() => { revise.mutate(); }}>保存修订</Button>
        </div>
      ) : null}
      {mode === "knowledge" ? (
        <div>
          <KnowledgePicker value={knowledge} onChange={setKnowledge} characters={characters} />{" "}
          <Button loading={setKn.isPending} onClick={() => { setKn.mutate(); }}>保存</Button>
        </div>
      ) : null}
    </span>
  );
}

export function PickFactButton({ factId, targetBranchId, label = terms.pick }: { factId: string; targetBranchId: string; label?: string }) {
  const c = useClient();
  const pick = useAction(() => c.POST<PickResult>(`/facts/${factId}/pick`, { body: { target_branch_id: targetBranchId } }), {
    invalidate: [["facts"], ["compare"], ["timeline"]],
    successText: (r) => `已采纳到正传，在两条故事线中均有效${r.draft_opened ? "。已开一幕整理草稿，回舞台定稿即生效" : ""}`,
  });
  return <Button loading={pick.isPending} disabled={pick.isSuccess} onClick={() => { pick.mutate(); }}>{pick.isSuccess ? "已采纳" : label}</Button>;
}
