import type { Seat } from "@fireside/api-client";
import { looksLikeDialogue, terms } from "@fireside/domain";
import { Button, Collapsible, Field, MultiCheck, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useState } from "react";
import { useOpenAct } from "../../features/actActions";

export function DialogueHint({ text }: { text: string }) {
  return looksLikeDialogue(text) ? <p><small>方向中可能包含台词，建议改为{terms.intent}描述。</small></p> : null;
}

/** 无草稿时：给下一幕一个方向并开幕。 */
export function OpenActForm({ branchId, seats, nameOf, defaultExpanded = false }: { defaultExpanded?: boolean; branchId: string; seats: Seat[]; nameOf: (s: Seat) => string }) {
  const characterSeats = seats.filter((s) => s.role === "character");
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [text, setText] = useState("");
  const [granularity, setGranularity] = useState<"intent" | "scene">("intent");
  // 席位可能晚于表单到达：未手动改过之前缺省"全部在场"
  const [presentEdited, setPresent] = useState<string[] | null>(null);
  const present = presentEdited ?? characterSeats.map((s) => s.id);
  const [title, setTitle] = useState("");
  const [keyAct, setKeyAct] = useState(false);
  const open = useOpenAct(branchId);
  return (
    <fieldset className={`open-act-form${expanded ? " is-expanded" : ""}`} onKeyDown={event => { if (event.key === "Escape" && !defaultExpanded) { event.stopPropagation(); setExpanded(false); } }}>
      <legend className="stage-sr-only">下一幕</legend>
      {expanded ? <div className="open-act-fields"><Field label="本幕方向" hint="仅作者可见">
        <TextArea autoFocus value={text} onChange={setText} rows={3} placeholder="输入本幕要达成的目标或场景要求" />
      </Field>
      <DialogueHint text={text} />
      <Collapsible className="open-act-options" summary={<><span>标题与演出设置</span><small>{present.length} 位角色在场{keyAct ? ` · ${terms.keyAct}` : ""}</small></>}>
      <Field label="方向粒度"><Select
        aria-label="方向粒度"
        value={granularity}
        options={[{ value: "intent", label: terms.direction.intent }, { value: "scene", label: terms.direction.scene }]}
        onChange={setGranularity}
      /></Field>
      <Field label="本幕标题 · 选填"><TextInput value={title} onChange={setTitle} placeholder="输入标题" /></Field>
      <Field group label="在场">
        <MultiCheck options={characterSeats.map((s) => ({ value: s.id, label: nameOf(s) }))} value={present} onChange={setPresent} />
      </Field>
      <Toggle checked={keyAct} onChange={setKeyAct} label={`标为${terms.keyAct}`} />
      </Collapsible></div> : <TextInput aria-label="写下一幕的方向" placeholder="写下一幕的方向…" value={text} onChange={setText} onFocus={() => { setExpanded(true); }} />}
      <div className="open-act-submit">
        <Button
          className="button-primary"
          disabled={!text.trim()}
          loading={open.isPending}
          onClick={() => { open.mutate({
              direction: { text, granularity },
              present_seat_ids: present,
              title: title || undefined,
              is_key_act: keyAct,
            }); }
          }
        >
          开幕
        </Button>
      </div>
    </fieldset>
  );
}
