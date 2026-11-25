import type { SeatDetail, StateItem } from "@fireside/api-client";
import { isNumber, isString, seatRoleLabels } from "@fireside/domain";
import { MarkdownText } from "./KnowledgePanel";
import { SeatAvatar } from "./CastList";

/** Align numbers in a column and show long text states on a separate row. */

export function StateList({ items }: { items: readonly StateItem[] }) {
  if (!items.length) return <p className="fs-field__hint">GM 还没记下什么。</p>;

  return <dl className="fs-facts">{items.map((item) => <div key={item.key} className={isNumber(item.value) ? "is-num" : undefined}><dt>{item.key}</dt><dd>{isString(item.value) ? item.value : JSON.stringify(item.value)}</dd></div>)}</dl>;
}

function Part({ label, text }: { label: string; text?: string | null }) {
  return text ? <div className="fs-sheet__section"><h4>{label}</h4><p>{text}</p></div> : null;
}

export function SeatCardView({ seat, seatColor, avatarRef = null }: { gameId: string; seat: SeatDetail; seatColor?: string; avatarRef?: string | null }) {

  return <section className="fs-sheet" aria-label={`${seat.name}的人物文档`}>
    <header className="fs-sheet__head">
      <SeatAvatar seat={{ name: seat.name, role: seat.role, avatar_ref: avatarRef }} color={seatColor} size="lg" />
      <div><h3>{seat.name}</h3><p>{seatRoleLabels[seat.role]}</p></div>
    </header>
    <Part label="简介" text={seat.summary} />
    <div className="fs-sheet__section"><h4>正文</h4><MarkdownText text={seat.body_markdown} /></div>
    {seat.state.length ? <div className="fs-sheet__section"><h4>状态</h4><StateList items={seat.state} /></div> : null}
  </section>;
}
