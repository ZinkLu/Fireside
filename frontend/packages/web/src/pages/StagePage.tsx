import { isFullActDetail } from "@fireside/api-client";
import { Select } from "@fireside/ui";
import { useSearchParams } from "react-router";
import { useActDetail } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { DriverTray } from "../widgets/stage/DriverTray";
import { HandTray } from "../widgets/stage/HandTray";
import { OpenActForm } from "../widgets/stage/OpenActForm";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { SeatTray } from "../widgets/stage/SeatTray";
import { AnnotationsPanel } from "../widgets/stage/AnnotationsPanel";
import { ScenePlate } from "../widgets/stage/ScenePlate";

export function StagePage() {
  const { channelId } = useChannelScope();
  const [, setParams] = useSearchParams();
  const model = useStageModel();
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const detailQ = useActDetail(model.draftActId ?? model.currentActId);
  const detail = detailQ.data;
  const full = detail && isFullActDetail(detail) ? detail : undefined;
  const currentBlock = model.screen.data?.acts.find((b) => b.act.id === detail?.act.id);
  const subIds = [...new Set((currentBlock?.events ?? []).map((e) => e.sub_channel_id).filter(Boolean) as string[])];
  const tl = model.timeline.data;

  return (
    <main>
      {model.isAuthor && tl ? (
        <p>
          {"当前线："}
          <Select
            value={model.branchId ?? ""}
            options={tl.branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === tl.canon_branch_id ? "（正传）" : ""}` }))}
            onChange={(b) => { setParams({ branch: b }); }}
          />
        </p>
      ) : null}
      <ScenePlate actId={model.currentActId} />
      <SeatTray presentSeatIds={detail?.record.present_seat_ids} />
      {model.isAuthor ? <AnnotationsPanel currentActId={model.draftActId} /> : null}
      <QueryState q={model.screen} loading="正在铺开稿纸…">
        {(screen) => <ScriptPaper screen={screen} seatName={seatName} />}
      </QueryState>
      <hr />
      {model.isAuthor ? (
        model.draftActId ? (
          full ? <DriverTray key={full.act.id} detail={full} seats={seats} nameOf={nameOf} screenSubIds={subIds} /> : <p>正在取这一幕…</p>
        ) : model.branchId ? (
          <OpenActForm key={model.branchId} branchId={model.branchId} seats={seats} nameOf={nameOf} />
        ) : null
      ) : (
        <HandTray detail={detail} seats={seats} nameOf={nameOf} />
      )}
    </main>
  );
}
