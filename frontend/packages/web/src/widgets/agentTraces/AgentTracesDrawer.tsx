// 席位演出记录抽屉：创作舞台上点击某个角色席位查看它的演出过程（上下文构建 / 思考 / 工具调用）。
import { Drawer } from "@fireside/ui";
import { useSeatNames } from "../../entities/stage";
import { useChannelScope } from "../../shared/view/channelScope";
import { TraceList } from "./AgentTraceViews";

export function AgentTracesDrawer({
  open,
  onClose,
  seatId,
  seatTitle,
}: {
  open: boolean;
  onClose: () => void;
  seatId?: string;
  seatTitle?: string;
}) {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  const nameOf = (id: string) => seatName(id);
  return (
    <Drawer open={open} onClose={onClose} title={seatTitle ?? "演出记录"}>
      {open ? (
        <TraceList channelId={channelId} seatName={nameOf} filters={seatId ? { seatId } : {}} heading={seatId ? `${nameOf(seatId)} · 演出记录` : "演出记录"} />
      ) : null}
    </Drawer>
  );
}
