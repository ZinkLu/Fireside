// Narration, dialogue, action, and scene cues. CSS supplies quotation marks and parentheses.
// The caller supplies the speaker color through --seat.
import type { CSSProperties, ReactNode } from "react";
import { isString } from "@fireside/domain";
import { hasScriptWrapper } from "./scriptText";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

const seatStyle = (seat?: string): SeatStyle | undefined => seat ? { "--seat": seat } : undefined;

export function Narration({ children, who }: { children?: ReactNode; who?: ReactNode }) {
  if (who) return <div className="fs-narration fs-narration--block"><span className="fs-narration__by">{who}</span><p>{children}</p></div>;

  return <div className="fs-narration"><p>{children}</p></div>;
}

export function Speech({ speaker, children, note, seat, quoted }: { speaker?: ReactNode; children?: ReactNode; note?: ReactNode; seat?: string; quoted?: boolean }) {
  const wrapped = quoted ?? (isString(children) && hasScriptWrapper(children, "speech"));

  return (
    <p className={`fs-line fs-line--speech${wrapped ? " is-quoted" : ""}`} style={seatStyle(seat)}>
      {speaker ? <span className="fs-line__who">{speaker}</span> : null}
      <span className="fs-line__text">{children}</span>
      {note ? <span className="fs-line__note">{note}</span> : null}
    </p>
  );
}

export function Action({ actor, children, seat, quoted }: { actor?: ReactNode; children?: ReactNode; seat?: string; quoted?: boolean }) {
  const wrapped = quoted ?? (isString(children) && hasScriptWrapper(children, "action"));

  return (
    <p className={`fs-line fs-line--action${wrapped ? " is-quoted" : ""}`} style={seatStyle(seat)}>
      {actor ? <span className="fs-line__who">{actor}</span> : null}
      <span className="fs-line__text">{children}</span>
    </p>
  );
}

export function StageCue({ children }: { children?: ReactNode }) {
  return <p className="fs-cue">{children}</p>;
}
