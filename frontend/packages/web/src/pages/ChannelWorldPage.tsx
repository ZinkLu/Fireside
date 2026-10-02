import { canSee, terms } from "@fireside/domain";
import { Tabs } from "@fireside/ui";
import { useState } from "react";
import type { Suspension } from "@fireside/api-client";
import { actDepthLabel } from "@fireside/domain";
import { List } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useChannel } from "../entities/channel";
import { useClient } from "../shared/api/client";
import { useStageModel } from "../entities/stage";
import { useChannelScope } from "../shared/view/channelScope";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";

/** 内嵌观测：从未产生后果的设定（作者视图）。 */
function DeadFacts({ worldId, branchId }: { worldId: string; branchId: string }) {
  const c = useClient();
  const q = useQuery({
    queryKey: ["deadFacts", worldId, branchId],
    queryFn: () => c.GET<Suspension[]>(`/worlds/${worldId}/diagnostics/dead-facts`, { query: { branch: branchId } }),
  });
  if (!q.data?.length) return null;
  return (
    <section>
      <h3>从未产生后果的设定</h3>
      <List items={q.data} itemKey={(s) => s.subject_id} render={(s) => `「${s.label}」${actDepthLabel(s.introduced_depth)}写入，此后 ${String(s.suspended_for)} 幕从未产生后果`} />
    </section>
  );
}

/** 当前线的世界：生效设定（角色视图下为"我所知"）。 */
export function ChannelWorldPage() {
  const { channelId, viewMode, asSeat } = useChannelScope();
  const channel = useChannel(channelId).data;
  const { branchId } = useStageModel();
  const [tab, setTab] = useState<"facts" | "graph">("facts");
  const isAuthor = canSee(viewMode, "secretFacts");
  if (!channel || !branchId) return <p>正在取…</p>;
  return (
    <main>
      <h1>{isAuthor ? `这条线上生效的${terms.fact}` : "我所知"}</h1>
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { key: "facts", label: terms.fact },
          { key: "graph", label: isAuthor ? "关系图" : "我所知道的关系" },
        ]}
      >
        {tab === "facts" && isAuthor ? <DeadFacts worldId={channel.world_id} branchId={branchId} /> : null}
        {tab === "facts" ? (
          <FactsPanel
            worldId={channel.world_id}
            query={{ effective: "true", branch: branchId, channel: channelId }}
            asSeat={asSeat}
            editable={isAuthor}
            showLayer={isAuthor}
          />
        ) : (
          <GraphPanel worldId={channel.world_id} branch={branchId} asSeat={asSeat} />
        )}
      </Tabs>
    </main>
  );
}
