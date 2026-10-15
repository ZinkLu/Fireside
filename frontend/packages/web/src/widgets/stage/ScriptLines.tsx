// 稿纸的一行：落库的事件与模型正在写的块共用同一套排版（D-070）。
// 正在写的块逐字铺开并记下显示到哪里；它落库成事件后，事件那一行从同一位置接着铺开，不会一下子跳完。
import type { Event } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Action, Button, InnerThought, Narration, Speech, StageCue, StreamingText } from "@fireside/ui";
import { useEffect, type ReactNode } from "react";
import type { LiveBlockState } from "../../shared/api/qk";
import { recordProgress, setRevealing } from "../../shared/ui/streamingReveal";
import { authorSeatOf, lineText } from "./scriptLineText";


function ScriptLine({ kind, who, children }: { kind: string; who: ReactNode; children: ReactNode }) {
  switch (kind) {
    case "speech":
      return <Speech speaker={who}>{children}</Speech>;
    case "action":
      return <Action actor={who}>{children}</Action>;
    case "inner_monologue":
      return <InnerThought who={who} label={terms.innerThought}>{children}</InnerThought>;
    case "narration":
      return <Narration who={terms.narrator}>{children}</Narration>;
    case "degraded_summary":
    case "adjudication_result":
    case "system":
      return <StageCue>{children}</StageCue>;
    default:
      return (
        <p>
          <small>{who}</small> {children}
        </p>
      );
  }
}

/** 一条事件；``body`` 替换默认的文字（例如正在铺开的文字）。 */
export function EventLine({ e, seatName, onInspectSeat, body }: { e: Event; seatName: (id: string) => string; onInspectSeat?: (id: string, actId: string) => void; body?: ReactNode }) {
  const authorSeatId = authorSeatOf(e);
  const name = "seat_id" in e.author ? seatName(e.author.seat_id) : e.author.role === "driver" ? terms.narrator : "";
  const who = authorSeatId && onInspectSeat ? <Button className="script-speaker-button" aria-label={`查看${name}的人物信息`} onClick={() => { onInspectSeat(authorSeatId, e.act_id); }}>{name}</Button> : name;
  return <ScriptLine kind={e.kind} who={who}>{body ?? lineText(e.kind, e.content.text)}</ScriptLine>;
}

/** 模型正在写的一块：逐字铺开，末尾光标；记下显示到哪里，供落库后的事件行接着写。 */
export function LiveBlockLine({ block, seatName }: { block: LiveBlockState; seatName: (id: string) => string }) {
  const key = `${block.unitId}\n${block.blockId}`;
  const text = lineText(block.kind, block.text);
  useEffect(() => () => { setRevealing(key, false); }, [key]);
  return <div className={`script-event script-event-${block.kind} is-live`} aria-busy="true">
    <ScriptLine kind={block.kind} who={block.authorSeatId ? seatName(block.authorSeatId) : terms.narrator}>
      <StreamingText text={text} live onProgress={(shown, total) => { recordProgress(key, block, text, shown); setRevealing(key, shown < total); }} />
    </ScriptLine>
  </div>;
}

/** 刚落库的事件的文字：从 ``from``（正在写的那一块显示到的位置，没有就从头）接着铺开。 */
export function TypedText({ event, text, from }: { event: Event; text: string; from: number }) {
  const key = `event:${event.id}`;
  useEffect(() => () => { setRevealing(key, false); }, [key]);
  const owner = { runId: event.run_id ?? "", kind: event.kind, authorSeatId: authorSeatOf(event) };
  return <StreamingText text={text} from={from} onProgress={(shown, total) => { recordProgress(key, owner, text, shown); setRevealing(key, shown < total); }} />;
}
