import { terms } from "@fireside/domain";
import { Button, Drawer } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useActDetail, useChannel, useSeats } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { useSwitchView } from "../features/switchView";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { FactsPanel } from "../widgets/FactsPanel";
import { HandTray } from "../widgets/stage/HandTray";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { ScenePlate } from "../widgets/stage/ScenePlate";
import "../widgets/stage/creative.css";

/** 剧场：以角色身份游玩（拥有者先认领一个席位）。 */
export function TheatrePage() {
  const { channelId, viewMode, asSeat } = useChannelScope();
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const { enter, exit, busy } = useSwitchView(channelId);
  const model = useStageModel();
  const detailQ = useActDetail(viewMode.kind === "seat" ? model.currentActId : null);
  const seatsQ = useSeats();
  const channel = useChannel(channelId).data;
  const [knowOpen, setKnowOpen] = useState(false);

  if (viewMode.kind === "author") {
    return (
      <main className="creative-page theatre-page">
        <header className="page-header"><div><h1>{terms.theatre}</h1></div><Link to={`/channels/${channelId}`}>回到舞台 ↗</Link></header>
        <div className="theatre-invitation"><p className="page-eyebrow">{channel?.title ?? "剧本"}</p><h2>选择角色席位</h2><p>入场后仅显示该角色可见的信息。</p></div>
        <QueryState q={seatsQ} loading="正在加载角色席位…">{() => <><div className="theatre-seat-grid">{seats.filter((s) => s.role === "character").map((s, index) => <article className="theatre-seat-card panel" key={s.id}><span className={`seat-monogram seat-tone-${String(index % 3)}`} aria-hidden="true">{nameOf(s).slice(0, 1)}</span><h2>{nameOf(s)}</h2><p>{s.occupant.kind === "agent" ? "目前由 AI 演绎" : s.occupant.kind === "human" ? "目前由真人演绎" : "空席位"}</p><Button className="button-primary" loading={busy} onClick={() => void enter(s, nameOf(s))}>使用此角色 →</Button></article>)}</div>
        {seats.every((s) => s.role !== "character") ? <div className="empty-state panel"><h3>暂无角色席位</h3><p>请先在剧本设置中添加席位。</p><Link to={`/channels/${channelId}/settings`}>安排角色席位 →</Link></div> : null}</>}</QueryState>
      </main>
    );
  }
  const branchId = model.branchId;
  const mySeat = seats.find((seat) => seat.id === viewMode.seatId);
  const characterName = mySeat ? nameOf(mySeat) : viewMode.displayName;
  return (
    <main className="creative-page theatre-page theatre-playing">
      <header className="page-header">
        <div><p className="page-eyebrow">剧场 · 角色视角</p><h1>{characterName}</h1><p className="page-description">仅显示当前角色可见的信息。</p></div><div className="toolbar"><Button onClick={() => { setKnowOpen(!knowOpen); }}>我所知</Button>
        {!viewMode.locked ? <Button loading={busy} onClick={() => void exit()}>回到作者视角</Button> : null}</div>
      </header>
      <ScenePlate actId={model.currentActId} />
      <QueryState q={model.screen}>{(s) => <ScriptPaper screen={s} seatName={seatName} />}</QueryState>
      {model.currentActId ? <QueryState q={detailQ} loading="正在加载席位…">{(detail) => <HandTray key={detail.act.id} detail={detail} seats={seats} nameOf={nameOf} />}</QueryState> : <HandTray detail={undefined} seats={seats} nameOf={nameOf} />}
      {knowOpen && channel && branchId ? (
        <Drawer open onClose={() => { setKnowOpen(false); }} title="我所知">
          <FactsPanel worldId={channel.world_id} query={{ effective: "true", branch: branchId, channel: channelId }} asSeat={asSeat} editable={false} showLayer={false} />
        </Drawer>
      ) : null}
    </main>
  );
}
