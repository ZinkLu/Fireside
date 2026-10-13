import type { Seat } from "@fireside/api-client";
import { canSee, terms } from "@fireside/domain";
import { Button, Collapsible } from "@fireside/ui";
import { Link } from "react-router";
import { useState } from "react";
import { useSeats } from "../../entities/channel";
import { useSeatNames } from "../../entities/stage";
import { useSwitchView } from "../../features/switchView";
import { useSetOccupant } from "../../features/takeSeat";
import { useChannelScope } from "../../shared/view/channelScope";
import { AgentTracesDrawer } from "../agentTraces/AgentTracesDrawer";

const occupantLabel = (s: Seat) => (s.occupant.kind === "agent" ? "AI 演绎" : s.occupant.kind === "human" ? "真人演绎" : terms.emptySeat);

export function SeatTray({ presentSeatIds }: { presentSeatIds?: string[] }) {
  const { channelId, viewMode } = useChannelScope();
  const seatsQuery = useSeats();
  const { seats, nameOf } = useSeatNames(channelId);
  const { enter, entering, busy } = useSwitchView(channelId);
  const setOcc = useSetOccupant(channelId);
  const canSwitch = canSee(viewMode, "seatSwitch");
  const canInspect = canSee(viewMode, "agents");
  const [tracesSeat, setTracesSeat] = useState<{ id: string; name: string } | null>(null);
  if (seatsQuery.isError) return <p role="alert">角色席位加载失败。<Button onClick={() => { void seatsQuery.refetch(); }}>重试</Button></p>;
  if (seatsQuery.isPending) return <p className="creative-muted" role="status">正在加载角色席位…</p>;
  return (
    <section className="seat-tray" aria-label="席位">
      <div className="section-heading"><h2>登场人物</h2><span className="creative-count">{seats.filter((s) => s.role === "character").length}</span></div>
      <div className="seat-stack">
        {seats.filter((s) => s.role === "character").map((s) => {
          const absent = presentSeatIds && !presentSeatIds.includes(s.id);
          const identity = <><span className="seat-identity"><strong>{nameOf(s)}</strong><small>{viewMode.kind === "seat" && viewMode.seatId === s.id ? "当前席位" : occupantLabel(s)}</small></span>{presentSeatIds ? <span className={`seat-presence${absent ? " is-absent" : ""}`}>{absent ? "不在场" : "在场"}</span> : null}</>;
          return canSwitch ? <Collapsible className={`seat-card${absent ? " is-absent" : ""}`} key={s.id} summary={identity}>
              <div className="seat-actions">
                <Button loading={entering === s.id} disabled={busy} onClick={() => void enter(s, nameOf(s))}>{terms.takeSeat}</Button>
                {s.occupant.kind !== "agent" ? (
                  <Button loading={setOcc.isPending && setOcc.variables.seatId === s.id} onClick={() => { setOcc.mutate({ seatId: s.id, occupant: { kind: "agent" } }); }}>交给 AI 演绎</Button>
                ) : null}
                {canInspect ? <Button onClick={() => { setTracesSeat({ id: s.id, name: nameOf(s) }); }}>调用记录</Button> : null}
              </div>
          </Collapsible> : <div className={`seat-card seat-readonly${absent ? " is-absent" : ""}`} key={s.id}>{identity}{canInspect ? <div className="seat-actions"><Button onClick={() => { setTracesSeat({ id: s.id, name: nameOf(s) }); }}>调用记录</Button></div> : null}</div>;
        })}
        {seats.every((s) => s.role !== "character") ? <p className="creative-muted">暂无角色席位。{canSwitch ? <Link to={`/channels/${channelId}/settings`}>添加席位</Link> : null}</p> : null}
      </div>
      {canSwitch ? <div className="seat-footnote"><Link to={`/theatre/${channelId}`}>进入{terms.theatre}</Link></div> : null}
      <AgentTracesDrawer open={tracesSeat !== null} onClose={() => { setTracesSeat(null); }} seatId={tracesSeat?.id} seatTitle={tracesSeat ? `${tracesSeat.name} · 调用记录` : undefined} />
    </section>
  );
}
