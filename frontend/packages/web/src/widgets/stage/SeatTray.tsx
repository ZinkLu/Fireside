import type { Seat } from "@fireside/api-client";
import { canSee, terms } from "@fireside/domain";
import { Button, List } from "@fireside/ui";
import { Link } from "react-router";
import { useSeatNames } from "../../entities/stage";
import { useSwitchView } from "../../features/switchView";
import { useSetOccupant } from "../../features/takeSeat";
import { useChannelScope } from "../../shared/view/channelScope";

const occupantLabel = (s: Seat) => (s.occupant.kind === "agent" ? "Agent" : s.occupant.kind === "human" ? "人" : terms.emptySeat);

export function SeatTray({ presentSeatIds }: { presentSeatIds?: string[] }) {
  const { channelId, viewMode } = useChannelScope();
  const { seats, nameOf } = useSeatNames(channelId);
  const { enter, busy } = useSwitchView(channelId);
  const setOcc = useSetOccupant(channelId);
  const canSwitch = canSee(viewMode, "seatSwitch");
  return (
    <section aria-label="席位">
      <h3>{terms.seat}</h3>
      <List
        items={seats.filter((s) => s.role === "character")}
        itemKey={(s) => s.id}
        render={(s) => (
          <>
            {nameOf(s)}{"\u3000"}{occupantLabel(s)}
            {presentSeatIds && !presentSeatIds.includes(s.id) ? "　不在场" : ""}
            {viewMode.kind === "seat" && viewMode.seatId === s.id ? "　你在演" : ""}
            {canSwitch ? (
              <>
                {" "}
                <Button loading={busy} onClick={() => void enter(s, nameOf(s))}>{terms.takeSeat}</Button>{" "}
                {s.occupant.kind !== "agent" ? (
                  <Button onClick={() => { setOcc.mutate({ seatId: s.id, occupant: { kind: "agent" } }); }}>{terms.handToAgent}</Button>
                ) : null}
              </>
            ) : null}
          </>
        )}
      />
      {canSwitch ? <p><small>点一个席位，换成你来演，或交还 Agent。</small> <Link to={`/theatre/${channelId}`}>进{terms.theatre}</Link></p> : null}
    </section>
  );
}
