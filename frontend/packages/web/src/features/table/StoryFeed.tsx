import type { GameDraft, GameEvent, SeatPublic } from "@fireside/api-client";
import { continuesAuthor, isNumber, isString, seatNameOf, speakerOf } from "@fireside/domain";
import { Action, Collapsible, hasScriptWrapper, Narration, Speech, StageCue, StreamingText, useReducedMotion } from "@fireside/ui";
import { memo, type CSSProperties } from "react";
import { Icon } from "../../shared/ui/Icon";
import { DiceCheck } from "./DiceCheck";
import { seatColorOf } from "./seatColor";

type RollOutcome = NonNullable<GameEvent["detail"]["roll"]>;

interface LineProps { event: GameEvent; previous?: GameEvent; seats: readonly SeatPublic[]; mine: string | null; from?: number; liveCheck?: boolean }

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

const seatStyle = (seat?: string): SeatStyle | undefined => seat ? { "--seat": seat } : undefined;

/** Animate new content after the streamed draft and render existing history immediately. */
function Reveal({ text, from }: { text: string; from?: number }) {
  return from === undefined ? text : <StreamingText text={text} from={from} />;
}

function Verdict({ roll }: { roll: RollOutcome }) {
  if (roll.success === undefined || roll.success === null) return null;

  return roll.success ? <span className="fs-verdict is-success">成功</span> : <span className="fs-verdict is-fail">失败</span>;
}

function Need({ roll }: { roll: RollOutcome }) {
  if (!isNumber(roll.target)) return null;
  const condition = roll.comparator === ">=" ? `${String(roll.target)} 或以上` : roll.comparator === "<=" ? `${String(roll.target)} 或以下` : roll.comparator === ">" ? `大于 ${String(roll.target)}` : `小于 ${String(roll.target)}`;
  return <span className="fs-roll__need">掷出 {condition}即成功</span>;
}

/** Inline roll card for narrow layouts. */
function RollInline({ roll, name, seat, liveCheck }: { roll: RollOutcome; name: string; seat?: string; liveCheck?: boolean }) {
  const reduced = useReducedMotion();

  return <p className="fs-roll fs-roll--inline" style={seatStyle(seat)}>
    <DiceCheck roll={roll} moving={!!liveCheck && !reduced} />
    {roll.secret && <span className="fs-verdict is-hidden">暗骰</span>}
    <span className="fs-roll__who">{name}</span>
    <span>{roll.reason}</span>
    <span className="fs-roll__math">{roll.formula} = <b>{roll.value}</b></span>
    <Need roll={roll} /><Verdict roll={roll} />
  </p>;
}

function SceneCue({ event }: { event: GameEvent }) {
  return <h2 className="fs-scene-cue"><span className="fs-scene-cue__title">{event.text}</span></h2>;
}

function CalcCue({ event }: { event: GameEvent }) {
  const mechanics = event.detail.mechanics;

  if (isString(mechanics?.controller_changed) || mechanics?.requested_roll) return null;
  if (mechanics?.screen_roll) return <StageCue>GM 在帷幕后掷了骰。</StageCue>;
  if (event.kind === "system") return null;
  if (!isString(mechanics?.code)) return <StageCue>{event.text}</StageCue>;

  return <Collapsible className="fs-calc-cue" summary={isString(mechanics.reason) && mechanics.reason ? mechanics.reason : "计算记录"}>
    <pre>{mechanics.code}</pre>
    <pre>{JSON.stringify(mechanics.result, null, 2)}</pre>
  </Collapsible>;
}

/** Compare numeric values to determine the direction of a change. */
function StateLine({ event }: { event: GameEvent }) {
  const change = event.detail.state;

  if (!change) return <StageCue>{event.text}</StageCue>;
  const owner = change.seat_name ? `${change.seat_name}的` : "";
  const prev = Number(change.previous);
  const next = Number(change.value);
  const numeric = isNumber(change.previous) && isNumber(change.value);
  const direction = numeric ? next > prev ? " fs-state--up" : next < prev ? " fs-state--down" : "" : "";

  return <p className={`fs-state${direction}`}>
    <span>{owner}{change.key}</span>
    {change.previous !== null ? <span className="fs-state__from">{isString(change.previous) ? change.previous : JSON.stringify(change.previous)}</span> : null}
    {change.previous !== null ? <Icon name="arrow" size={14} /> : null}
    <span className="fs-state__to">{change.value === null ? "已清除" : isString(change.value) ? change.value : JSON.stringify(change.value)}</span>
  </p>;
}

export const EventLine = memo(function EventLine({ event, previous, seats, from, liveCheck }: LineProps) {
  const seat = seatColorOf(seats, event.author_seat_id);
  const speaker = continuesAuthor(previous, event) ? undefined : speakerOf(seats, event);

  switch (event.kind) {
    case "narration": return <Narration><Reveal text={event.text} from={from} /></Narration>;
    case "speech": return <Speech speaker={speaker} seat={seat} quoted={hasScriptWrapper(event.text, "speech")}><Reveal text={event.text} from={from} /></Speech>;
    case "action": return <Action actor={speaker} seat={seat} quoted={hasScriptWrapper(event.text, "action")}><Reveal text={event.text} from={from} /></Action>;
    case "roll": return event.detail.roll ? <RollInline liveCheck={liveCheck} roll={event.detail.roll} name={event.detail.roll.actor || seatNameOf(seats, event.author_seat_id)} seat={seat} /> : <StageCue>{event.text}</StageCue>;
    case "scene": return <SceneCue event={event} />;
    case "state": return <StateLine event={event} />;
    default: return <CalcCue event={event} />;
  }
});

export function DraftLine({ draft, seats, onProgress }: { draft: GameDraft; seats: readonly SeatPublic[]; onProgress?: (shown: number) => void }) {
  const name = seatNameOf(seats, draft.seat_id);
  const seat = seatColorOf(seats, draft.seat_id);
  const text = <StreamingText text={draft.text} live onProgress={onProgress} />;

  if (draft.field === "narration") return <Narration>{text}</Narration>;
  if (draft.field === "action") return <Action actor={name} seat={seat} quoted={hasScriptWrapper(draft.text, "action")}>{text}</Action>;
  return <Speech speaker={name} seat={seat} quoted={hasScriptWrapper(draft.text, "speech")}>{text}</Speech>;
}
