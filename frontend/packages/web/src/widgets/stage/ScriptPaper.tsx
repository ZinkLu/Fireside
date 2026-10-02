import type { Event, ScreenView } from "@fireside/api-client";
import { actDepthLabel, canSee, terms } from "@fireside/domain";
import { Action, Collapsible, InnerThought, Narration, PrivateInset, Speech, StageCue } from "@fireside/ui";
import type { ReactNode } from "react";
import { useChannelScope } from "../../shared/view/channelScope";

const SUB_CHANNEL_LABELS: Partial<Record<string, string>> = terms.subChannel;

type Item = { kind: "event"; event: Event } | { kind: "inset"; subId: string; subKind: string; events: Event[] };

function groupEvents(events: Event[]): Item[] {
  const items: Item[] = [];
  const insets = new Map<string, Extract<Item, { kind: "inset" }>>();
  for (const e of events) {
    if (!e.sub_channel_id) {
      items.push({ kind: "event", event: e });
      continue;
    }
    let inset = insets.get(e.sub_channel_id);
    if (!inset) {
      inset = { kind: "inset", subId: e.sub_channel_id, subKind: e.sub_channel?.kind ?? (e.kind === "direction_note" ? "director" : "private"), events: [] };
      insets.set(e.sub_channel_id, inset);
      items.push(inset);
    }
    inset.events.push(e);
  }
  return items;
}

export function EventLine({ e, seatName }: { e: Event; seatName: (id: string) => string }) {
  const who = "seat_id" in e.author ? seatName(e.author.seat_id) : e.author.role === "driver" ? terms.narrator : "";
  switch (e.kind) {
    case "speech":
      return <Speech speaker={who}>{e.content.text.replace(/^[“"「]|[”"」]$/g, "")}</Speech>;
    case "action":
      return <Action actor={who}>{e.content.text}</Action>;
    case "inner_monologue":
      return <InnerThought who={who} label={terms.innerThought}>{e.content.text}</InnerThought>;
    case "narration":
      return <Narration who={terms.narrator}>{e.content.text}</Narration>;
    case "degraded_summary":
    case "adjudication_result":
    case "system":
      return <StageCue>{e.content.text}</StageCue>;
    default:
      return (
        <p>
          <small>{who}</small> {e.content.text}
        </p>
      );
  }
}

/** 稿纸：按幕分块，旧幕折叠，当前幕展开。 */
export function ScriptPaper({ screen, seatName, footer }: { screen: ScreenView; seatName: (id: string) => string; footer?: ReactNode }) {
  const { viewMode } = useChannelScope();
  const isAuthor = viewMode.kind === "author";
  if (screen.acts.length === 0) return <p>稿纸还是空的——给第一幕一个方向。</p>;
  return (
    <article aria-label={terms.paper}>
      {screen.acts.map((b, i) => {
        const last = i === screen.acts.length - 1;
        const head = `${actDepthLabel(b.act.depth)}${b.act.title ? `\u3000${b.act.title}` : ""}${b.act.status === "draft" ? "　进行中" : ""}`;
        const body = (
          <div aria-live={last ? "polite" : undefined}>
            {groupEvents(b.events).map((it) =>
              it.kind === "event" ? (
                <EventLine key={it.event.id} e={it.event} seatName={seatName} />
              ) : it.subKind === "director" && !canSee(viewMode, "directorNotes") ? null : (
                <PrivateInset
                  key={it.subId}
                  label={`${SUB_CHANNEL_LABELS[it.subKind] ?? terms.subChannel.private}（${String(it.events.length)} 条）`}
                  note={isAuthor ? "只有你看得见" : undefined}
                >
                  {it.events.map((e) => (
                    <EventLine key={e.id} e={e} seatName={seatName} />
                  ))}
                </PrivateInset>
              ),
            )}
          </div>
        );
        return (
          <section key={b.act.id} id={`act-${b.act.id}`}>
            {last ? (
              <>
                <h3>{head}</h3>
                {body}
              </>
            ) : (
              <Collapsible summary={head}>{body}</Collapsible>
            )}
          </section>
        );
      })}
      {footer}
    </article>
  );
}
