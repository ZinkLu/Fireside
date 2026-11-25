import type { GameDetail } from "@fireside/api-client";
import { ActionRow, Banner, Button, Checkbox, Dialog, Field, PanelSection, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { errorText } from "../../shared/i18n/errors";
import { useGameAction } from "./api";

const titles = { "npc-lines": "扮演路人", calculate: "本局计算器", "gm-rolls": "主持掷骰" };

type Tool = keyof typeof titles;

function ToolDialog({ game, tool, close }: { game: GameDetail; tool: Tool; close: () => void }) {
  const [key] = useState(() => crypto.randomUUID());
  const [actor, setActor] = useState("");
  const [text, setText] = useState("");
  const [group, setGroup] = useState(game.scene_group ?? "main");
  const [reason, setReason] = useState("");
  const [action, setAction] = useState("");
  const [target, setTarget] = useState("");
  const [comparator, setComparator] = useState(">=");
  const [secret, setSecret] = useState(false);

  const submit = useGameAction(game.id, tool, () => {
    if (tool === "npc-lines") return { name: actor, speech: text, action, client_key: key };

    if (tool === "calculate") return { code: text, reason, client_key: key };

    return { actor, formula: text, reason, group, secret, target: target.trim() ? Number(target) : null, comparator, client_key: key };
  }, { onDone: close });

  return (
    <Dialog
      open
      title={titles[tool]}
      onClose={close}
      footer={
        <Button variant="primary" disabled={!text.trim() || (tool !== "calculate" && !actor.trim())} loading={submit.isPending} onClick={() => { submit.mutate(); }}>
          提交
        </Button>
      }
    >
      {tool !== "calculate" && <Field label="署名"><TextInput value={actor} onChange={setActor} /></Field>}
      {tool === "gm-rolls" && <Field label="目标分队"><TextInput value={group} onChange={setGroup} /></Field>}
      <Field label={tool === "calculate" ? "算式" : tool === "gm-rolls" ? "骰式" : "台词"}><TextArea rows={3} value={text} onChange={setText} /></Field>
      {tool === "npc-lines" ? (
        <Field label="动作"><TextInput value={action} onChange={setAction} /></Field>
      ) : (
        <Field label="原因"><TextInput value={reason} onChange={setReason} /></Field>
      )}
      {tool === "gm-rolls" && (
        <>
          <Field label="门槛（可选）"><TextInput type="number" value={target} onChange={setTarget} /></Field>
          {target && <Field label="成功条件"><Select value={comparator} onChange={setComparator} options={[">=", "<=", ">", "<"].map((value) => ({ value, label: value }))} /></Field>}
          <Checkbox label="暗骰" checked={secret} onChange={setSecret} />
        </>
      )}
      {Boolean(submit.error) && <Banner tone="danger">{errorText(submit.error)}</Banner>}
    </Dialog>
  );
}

export function GmTools({ game }: { game: GameDetail }) {
  const [tool, setTool] = useState<Tool>();

  // SAFETY: Object.keys enumerates exactly the keys of the closed `titles` literal above, so every key is a Tool.
  return (
    <PanelSection title="桌上操作">
      <ActionRow>
        {(Object.keys(titles) as Tool[]).map((key) => (
          <Button key={key} size="sm" onClick={() => { setTool(key); }}>{titles[key]}</Button>
        ))}
      </ActionRow>
      {tool && <ToolDialog key={tool} game={game} tool={tool} close={() => { setTool(undefined); }} />}
    </PanelSection>
  );
}
