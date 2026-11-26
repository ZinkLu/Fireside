import type { GameDetail } from "@fireside/api-client";
import { isNumber } from "@fireside/domain";
import { Banner, Button, TextArea, TextInput } from "@fireside/ui";
import { useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { useGameAction } from "./api";
import { seatColorOf } from "./seatColor";

const newKey = () => crypto.randomUUID().replaceAll("-", "");

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

/** Reuse the request key if the same submission is retried. */
function useClientKey() {
  const key = useRef(newKey());

  return { current: () => key.current, next: () => { key.current = newKey(); } };
}

function sendOnEnter(send: () => void) {
  return (event: KeyboardEvent) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;

    if (window.matchMedia("(pointer: coarse)").matches) return;
    event.preventDefault();
    send();
  };
}

export function PlayerComposer({ game }: { game: GameDetail }) {
  const [speech, setSpeech] = useState("");
  const [action, setAction] = useState("");
  const clientKey = useClientKey();

  const post = useGameAction<undefined>(game.id, "posts", () => ({ speech: speech.trim(), action: action.trim(), client_key: clientKey.current() }), {
    onDone: () => { setSpeech(""); setAction(""); clientKey.next(); },
  });

  const empty = !speech.trim() && !action.trim();
  const send = () => { if (!empty && !post.isPending) post.mutate(undefined); };
  const name = game.me?.name ?? "";
  const mineTurn = game.pending_speakers.includes(game.my_seat_id ?? "");
  const seat = seatColorOf(game.seats, game.my_seat_id);
  const formStyle: SeatStyle | undefined = seat ? { "--seat": seat } : undefined;

  // Show the actor, dialogue and action together.
  return <form className={`fs-composer${mineTurn ? " is-turn" : ""}`} aria-label="发言" style={formStyle} onSubmit={(event) => { event.preventDefault(); send(); }}>
    {post.error ? <Banner tone="danger">{errorText(post.error)}</Banner> : null}
    <div className="fs-composer__box">
      <p className="fs-composer__who" aria-hidden="true">{name}{mineTurn ? <span className="fs-composer__turn">轮到你</span> : null}</p>
      <TextArea className="fs-composer__speech" aria-label={`${name}说`} rows={1} value={speech} onChange={setSpeech} onKeyDown={sendOnEnter(send)} maxLength={2000} placeholder="说点什么…" />
      <div className="fs-composer__row">
        <span className="fs-composer__do" aria-hidden="true">动作</span>
        <TextInput className="fs-composer__action" aria-label={`${name}做`} value={action} onChange={setAction} onKeyDown={sendOnEnter(send)} maxLength={2000} placeholder="（做点什么，可选）" />
        <Button className="fs-composer__send" variant={mineTurn && game.pending_roll?.seat_id !== game.my_seat_id ? "primary" : undefined} icon type="submit" aria-label="发送" title="发送（Enter）" disabled={empty} loading={post.isPending}><Icon name="send" size={16} /></Button>
      </div>
    </div>
  </form>;
}

export function GmComposer({ game }: { game: GameDetail }) {
  const [text, setText] = useState("");
  const clientKey = useClientKey();
  const [group, setGroup] = useState(game.scene_group ?? "main");

  const narrate = useGameAction<undefined>(game.id, "narration", () => ({ group, text: text.trim(), client_key: clientKey.current() }), {
    onDone: () => { setText(""); clientKey.next(); },
  });

  const send = () => { if (text.trim() && !narrate.isPending) narrate.mutate(undefined); };

  return <form className="fs-composer fs-composer--gm" aria-label="GM 发言" onSubmit={(event) => { event.preventDefault(); send(); }}>
    {narrate.error ? <Banner tone="danger">{errorText(narrate.error)}</Banner> : null}
    <div className="fs-composer__box">
      <TextInput aria-label="目标分队" value={group} onChange={setGroup} />
      <TextArea className="fs-composer__speech" aria-label="GM 说" rows={2} value={text} onChange={setText} onKeyDown={sendOnEnter(send)} maxLength={2000} placeholder="描述发生了什么，或回应玩家的行动…" />
      <div className="fs-composer__row fs-composer__row--end">
        <Button className="fs-composer__send" variant={!game.busy && !game.pending_roll ? "primary" : undefined} icon type="submit" aria-label="发送" title="发送（Enter）" disabled={!text.trim()} loading={narrate.isPending}><Icon name="send" size={16} /></Button>
      </div>
    </div>
  </form>;
}

/** The assigned roller can act. Other seats see a pending request. */
export function RollPrompt({ game, seatId, request, who, waiting }: { game: GameDetail; seatId: string; request: NonNullable<GameDetail["pending_roll"]>; who: string; waiting?: boolean }) {
  const { reason, target, formula } = request;
  const key = useClientKey();
  const roll = useGameAction<undefined>(game.id, "rolls", () => ({seat_id: seatId, client_key: key.current()}), {onDone: key.next});
  const mine = seatId === game.my_seat_id;
  const condition = isNumber(target) ? request.comparator === ">=" ? `${String(target)} 或以上` : request.comparator === "<=" ? `${String(target)} 或以下` : request.comparator === ">" ? `大于 ${String(target)}` : `小于 ${String(target)}` : "";
  const need = condition ? `掷出 ${condition}即成功` : "";
  const label = waiting ? `等${who}掷骰` : mine ? "轮到你掷骰" : `${who}的检定`;

  return <section className={`fs-roll-prompt${waiting ? " fs-roll-prompt--waiting" : mine ? " is-mine" : " fs-roll-prompt--gm"}`} aria-label={label}>
    <div className="fs-roll-prompt__die"><Icon name="d10" size={38} /></div>
    <div>
      <p className="fs-roll-prompt__eyebrow">{waiting ? `等${who}` : mine ? "轮到你" : "可以由你代掷"}</p>
      <h3 className="fs-roll-prompt__title">GM 请{who}掷骰{reason ? `：${reason}` : ""}</h3>
      <p className="fs-roll-prompt__math">{formula}{need ? ` · ${need}` : ""}</p>
    </div>
    {waiting ? <span className="fs-thinking">等{who}掷骰<span className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span></span>
      : <div className="fs-roll-prompt__act"><Button variant={mine || game.me?.role === "gm" ? "primary" : undefined} size="lg" loading={roll.isPending} onClick={() => { roll.mutate(undefined); }}><Icon name="d10" size={16} />掷 {formula}</Button>{roll.error ? <Banner tone="danger">{errorText(roll.error)}</Banner> : null}</div>}
  </section>;
}
