import { useState } from "react";

import { TextArea } from "./TextArea";
import { TextInput } from "./TextInput";

export interface TurnValue {
  action: string;
  dialogue: string;
  attempt: string;
  ooc: string;
}

export interface TurnInputProps {
  who: string; // 轮到的角色名
  where: string; // 公开场合 / 私下·后院（与柳先生）
  trpg: boolean; // TRPG 模式多两栏：要判定的尝试、桌外
  busy: boolean;
  onSubmit: (turn: TurnValue) => void;
  onPeek?: () => void; // 切到这个角色的视角看看他知道什么
}

/** 人占的席位写这一轮（P3：人与 Agent 席位等价）。 */
export function TurnInput({ who, where, trpg, busy, onSubmit, onPeek }: TurnInputProps) {
  const [turn, setTurn] = useState<TurnValue>({ action: "", dialogue: "", attempt: "", ooc: "" });
  const set = (key: keyof TurnValue) => (value: string) => setTurn((t) => ({ ...t, [key]: value }));
  const empty = !turn.action.trim() && !turn.dialogue.trim() && !turn.attempt.trim();
  const submit = () => {
    onSubmit(turn);
    setTurn({ action: "", dialogue: "", attempt: "", ooc: "" });
  };
  return (
    <div className="turn-box">
      <div className="turn-head">
        <span>
          轮到你了：<strong>{who}</strong>
          <span className="dim"> · {where}</span>
        </span>
        {onPeek && (
          <button type="button" className="minor" onClick={onPeek}>
            以{who}的视角看
          </button>
        )}
      </div>
      <TextInput value={turn.action} onChange={set("action")} placeholder="动作（第三人称，可空）：合上折扇，看向门外" />
      <TextArea value={turn.dialogue} onChange={set("dialogue")} placeholder="台词（可空）" rows={2} onSubmit={submit} />
      {trpg && (
        <>
          <TextInput value={turn.attempt} onChange={set("attempt")} placeholder="要判定的尝试（可空）：撬开后门" />
          <TextInput value={turn.ooc} onChange={set("ooc")} placeholder="桌外，对同桌说（可空）：线索是不是在井里？" />
        </>
      )}
      <div className="turn-actions">
        <button type="button" onClick={submit} disabled={busy}>
          {busy ? "推演中……" : empty ? "这一轮不说话" : "写好了"}
        </button>
      </div>
    </div>
  );
}
