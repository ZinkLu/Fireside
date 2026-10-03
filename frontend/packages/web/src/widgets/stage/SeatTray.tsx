import type { Seat } from "@fireside/api-client";
import { canSee, terms } from "@fireside/domain";
import { Button, Collapsible } from "@fireside/ui";
import { Link } from "react-router";
import { useSeatNames } from "../../entities/stage";
import { useSwitchView } from "../../features/switchView";
import { useSetOccupant } from "../../features/takeSeat";
import { useChannelScope } from "../../shared/view/channelScope";

const occupantLabel = (s: Seat) => (s.occupant.kind === "agent" ? "AI 演绎" : s.occupant.kind === "human" ? "真人演绎" : terms.emptySeat);

export function SeatTray({ presentSeatIds }: { presentSeatIds?: string[] }) {
  const { channelId, viewMode } = useChannelScope();
  const { seats, nameOf } = useSeatNames(channelId);
  const { enter, busy } = useSwitchView(channelId);
  const setOcc = useSetOccupant(channelId);
  const canSwitch = canSee(viewMode, "seatSwitch");
  return (
    <section className="seat-tray" aria-label="席位">
      <div className="section-heading"><h2>登场人物</h2><span className="creative-count">{seats.filter((s) => s.role === "character").length}</span></div>
      <div className="seat-stack">
        {seats.filter((s) => s.role === "character").map((s, i) => (
          <Collapsible className={`seat-card${presentSeatIds && !presentSeatIds.includes(s.id) ? " is-absent" : ""}`} key={s.id} summary={<><span className={`seat-monogram seat-tone-${String(i % 3)}`} aria-hidden="true">{nameOf(s).slice(0, 1)}</span><span className="seat-identity"><strong>{nameOf(s)}</strong><small>{viewMode.kind === "seat" && viewMode.seatId === s.id ? "你在演" : occupantLabel(s)}</small></span><span className={`seat-presence${presentSeatIds && !presentSeatIds.includes(s.id) ? " is-absent" : ""}`} title={presentSeatIds && !presentSeatIds.includes(s.id) ? "本幕不在场" : "在场"} /></>}>

            {canSwitch ? (
              <div className="seat-actions">
                <Button loading={busy} onClick={() => void enter(s, nameOf(s))}>{terms.takeSeat}</Button>
                {s.occupant.kind !== "agent" ? (
                  <Button onClick={() => { setOcc.mutate({ seatId: s.id, occupant: { kind: "agent" } }); }}>{terms.handToAgent}</Button>
                ) : null}
              </div>
            ) : <p className="creative-muted">{presentSeatIds && !presentSeatIds.includes(s.id) ? "本幕不在场" : "本幕在场"}</p>}
          </Collapsible>
        ))}
        {seats.every((s) => s.role !== "character") ? <p className="creative-muted">暂无角色席位。可在剧本设置中添加。</p> : null}
      </div>
      {canSwitch ? <div className="seat-footnote"><Link to={`/theatre/${channelId}`}>进入{terms.theatre} <span aria-hidden="true">↗</span></Link></div> : null}
    </section>
  );
}
