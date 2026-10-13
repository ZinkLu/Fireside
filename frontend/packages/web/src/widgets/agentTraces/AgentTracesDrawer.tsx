// 席位调用记录抽屉：舞台上点击某个角色席位查看它每次调用的过程（上下文构建 / 思考 / 工具调用）。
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
    <Drawer open={open} onClose={onClose} title={seatTitle ?? "调用记录"}>
      {open ? (
        <TraceList channelId={channelId} seatName={nameOf} filters={seatId ? { seatId } : {}} heading={seatId ? `${nameOf(seatId)} · 调用记录` : "调用记录"} />
      ) : null}
    </Drawer>
  );
}
