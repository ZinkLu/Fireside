import { terms } from "@fireside/domain";
import { Button, Drawer, List } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useActDetail, useChannel } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { useSwitchView } from "../features/switchView";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { FactsPanel } from "../widgets/FactsPanel";
import { HandTray } from "../widgets/stage/HandTray";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";

/** 剧场：以角色身份游玩（拥有者先认领一个席位）。 */
export function TheatrePage() {
  const { channelId, viewMode, asSeat } = useChannelScope();
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const { enter, exit, busy } = useSwitchView(channelId);
  const model = useStageModel();
  const detail = useActDetail(viewMode.kind === "seat" ? model.currentActId : null).data;
  const channel = useChannel(channelId).data;
  const [knowOpen, setKnowOpen] = useState(false);

  if (viewMode.kind === "author") {
    return (
      <main>
        <h1>{terms.theatre}</h1>
        <p>选一个角色坐下：</p>
        <List
          items={seats.filter((s) => s.role === "character")}
          itemKey={(s) => s.id}
          render={(s) => (
            <Button loading={busy} onClick={() => void enter(s, nameOf(s))}>
              {nameOf(s)}
            </Button>
          )}
        />
        <Link to={`/channels/${channelId}`}>回到舞台</Link>
      </main>
    );
  }
  const branchId = model.branchId;
  return (
    <main>
      <header>
        你是 {viewMode.displayName} <Button onClick={() => { setKnowOpen(!knowOpen); }}>我所知</Button>{" "}
        {!viewMode.locked ? <Button onClick={() => void exit()}>退出</Button> : null}
      </header>
      <QueryState q={model.screen}>{(s) => <ScriptPaper screen={s} seatName={seatName} />}</QueryState>
      <HandTray detail={detail} seats={seats} nameOf={nameOf} />
      {knowOpen && channel && branchId ? (
        <Drawer open onClose={() => { setKnowOpen(false); }} title="我所知">
          <FactsPanel worldId={channel.world_id} query={{ effective: "true", branch: branchId, channel: channelId }} asSeat={asSeat} editable={false} showLayer={false} />
        </Drawer>
      ) : null}
    </main>
  );
}
