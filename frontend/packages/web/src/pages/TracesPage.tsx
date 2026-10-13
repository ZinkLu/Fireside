import { Link, Navigate, useSearchParams } from "react-router";
import { STORY_MODULES, STORY_SETTINGS_SECTIONS, storyPath, storySettingsPath } from "../shared/modules";
import { useSeatNames } from "../entities/stage";
import { useChannelScope } from "../shared/view/channelScope";
import { TraceList } from "../widgets/agentTraces/AgentTraceViews";

export function TracesPage() {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  return <main className="page traces-page"><header className="page-header"><div><h1>{STORY_MODULES.traces.label}</h1><p className="page-description">{STORY_MODULES.traces.description}。每个 Agent 怎么演在{" "}<Link to={storySettingsPath(channelId, "cast")}>{STORY_MODULES.settings.label} · {STORY_SETTINGS_SECTIONS.cast.label}</Link>{" "}里调整。</p></div></header><TraceList channelId={channelId} seatName={seatName} heading="全部记录" /></main>;
}

/** 旧的「角色配置」页：Agent 档案已并入剧本设置的「席位与 Agent」，调用记录单独成页。 */
export function LegacyAgentsRedirect() {
  const { channelId } = useChannelScope();
  const [params] = useSearchParams();
  return <Navigate replace to={params.get("tab") === "traces" ? storyPath(channelId, "traces") : storySettingsPath(channelId, "cast")} />;
}
