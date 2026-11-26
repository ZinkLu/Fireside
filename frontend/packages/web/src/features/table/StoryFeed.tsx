import type { GameDraft, GameEvent, SeatPublic } from "@fireside/api-client";
import { continuesAuthor, isNumber, isString, seatNameOf, speakerOf } from "@fireside/domain";
import { Action, Collapsible, hasScriptWrapper, Narration, preventOrphanMiddleDot, Seal, Speech, StageCue, StreamingText, useReducedMotion } from "@fireside/ui";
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
  const critical = /d20/i.test(roll.formula) && (roll.success && roll.dice.includes(20) || !roll.success && roll.dice.includes(1));
  const label = critical ? roll.success ? "大成功" : "大失败" : roll.success ? "成功" : "失败";
  const char = critical ? roll.success ? "大吉" : "大凶" : roll.success ? "成" : "败";

  return <Seal char={char} tone={critical ? roll.success ? "success" : "danger" : "seat"} label={label} />;
}

function Need({ roll }: { roll: RollOutcome }) {
  if (!isNumber(roll.target)) return null;
  const condition = roll.comparator === ">=" ? `${String(roll.target)} 或以上` : roll.comparator === "<=" ? `${String(roll.target)} 或以下` : roll.comparator === ">" ? `大于 ${String(roll.target)}` : `小于 ${String(roll.target)}`;

  return <span className="fs-roll__need">掷出 {condition}即成功</span>;
}

function RollCard({ roll, name, seat, liveCheck }: { roll: RollOutcome; name: string; seat?: string; liveCheck?: boolean }) {
  const reduced = useReducedMotion();
  const compact = !liveCheck || reduced;
  const dieSize = roll.dice.length > 1 ? compact ? 24 : 42 : compact ? 50 : 84;
  const outcome = roll.success === true ? " is-success" : roll.success === false ? " is-fail" : "";

  return <article className={`fs-roll fs-roll--card ${compact ? "is-settled" : "is-live"}${outcome}${roll.secret ? " is-hidden" : ""}`} style={seatStyle(seat)}>
    <div className="fs-roll__dice"><DiceCheck roll={roll} moving={!!liveCheck && !reduced} size={dieSize} /></div>
    <div className="fs-roll__main">
      <div className="fs-roll__head"><span className="fs-roll__who">{name}</span>{roll.reason ? <span className="fs-roll__reason">{roll.reason}</span> : null}{roll.secret ? <span className="fs-verdict is-hidden">暗骰</span> : null}</div>
      <div className="fs-roll__result"><strong className="fs-roll__value">{roll.value}</strong><span className="fs-roll__math">{roll.formula}{roll.dice.length ? ` · ${roll.dice.join(" + ")}` : ""}</span></div>
      <Need roll={roll} />
    </div>
    <Verdict roll={roll} />
  </article>;
}

function SceneCue({ event }: { event: GameEvent }) {
  const separator = event.text.lastIndexOf(", ");
  const title = separator > 0 ? event.text.slice(0, separator) : event.text;
  const meta = separator > 0 ? event.text.slice(separator + 2) : "";

  return <h2 className="fs-scene-cue">{meta ? <span className="fs-scene-cue__meta">{meta}</span> : null}<span className="fs-scene-cue__title">{preventOrphanMiddleDot(title)}</span></h2>;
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
    case "roll": return event.detail.roll ? <RollCard liveCheck={liveCheck} roll={event.detail.roll} name={event.detail.roll.actor || seatNameOf(seats, event.author_seat_id)} seat={seat} /> : <StageCue>{event.text}</StageCue>;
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
