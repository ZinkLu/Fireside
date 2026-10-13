import { Navigate, useSearchParams } from "react-router";
import { useSeatNames } from "../entities/stage";
import { useChannelScope } from "../shared/view/channelScope";
import { TraceList } from "../widgets/agentTraces/AgentTraceViews";

export function TracesPage() {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  return <main className="page traces-page"><header className="page-header"><h1>演出记录</h1></header><TraceList channelId={channelId} seatName={seatName} heading="全部记录" /></main>;
}

/** 旧的「角色配置」页：档案已并入剧本设置的「阵容」，演出记录单独成页。 */
export function LegacyAgentsRedirect() {
  const { channelId } = useChannelScope();
  const [params] = useSearchParams();
  return <Navigate replace to={params.get("tab") === "traces" ? `/channels/${channelId}/traces` : `/channels/${channelId}/settings?section=cast`} />;
}
