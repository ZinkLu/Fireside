import type { Seat } from "@fireside/api-client";
import { looksLikeDialogue, terms } from "@fireside/domain";
import { Button, Field, MultiCheck, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useState } from "react";
import { useOpenAct } from "../../features/actActions";

export function DialogueHint({ text }: { text: string }) {
  return looksLikeDialogue(text) ? <p><small>你写的像是台词。台词由席位上的角色自己说出来——试着只留下{terms.intent}。</small></p> : null;
}

/** 无草稿时：给下一幕一个方向并开幕。 */
export function OpenActForm({ branchId, seats, nameOf }: { branchId: string; seats: Seat[]; nameOf: (s: Seat) => string }) {
  const characterSeats = seats.filter((s) => s.role === "character");
  const [text, setText] = useState("");
  const [granularity, setGranularity] = useState<"intent" | "scene">("intent");
  // 席位可能晚于表单到达：未手动改过之前缺省"全部在场"
  const [presentEdited, setPresent] = useState<string[] | null>(null);
  const present = presentEdited ?? characterSeats.map((s) => s.id);
  const [title, setTitle] = useState("");
  const [keyAct, setKeyAct] = useState(false);
  const open = useOpenAct(branchId);
  return (
    <fieldset>
      <legend>给下一幕一个{terms.direction.label}</legend>
      <Select
        aria-label="方向粒度"
        value={granularity}
        options={[{ value: "intent", label: terms.direction.intent }, { value: "scene", label: terms.direction.scene }]}
        onChange={setGranularity}
      />
      <Field label="本幕方向" hint="席位上的角色看不见方向">
        <TextArea value={text} onChange={setText} />
      </Field>
      <DialogueHint text={text} />
      <Field label="标题"><TextInput value={title} onChange={setTitle} /></Field>
      <Field label="在场">
        <MultiCheck options={characterSeats.map((s) => ({ value: s.id, label: nameOf(s) }))} value={present} onChange={setPresent} />
      </Field>
      <Toggle checked={keyAct} onChange={setKeyAct} label={`标为${terms.keyAct}`} />
      <p>
        <Button
          disabled={!text.trim()}
          loading={open.isPending}
          onClick={() =>
            open.mutate({
              direction: { text, granularity },
              present_seat_ids: present,
              title: title || undefined,
              is_key_act: keyAct,
            })
          }
        >
          开幕
        </Button>
      </p>
    </fieldset>
  );
}
