import type { Suspension } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { List } from "@fireside/ui";
import { Link } from "react-router";
import { useDiagnostics, usePermissions } from "../entities/channel";
import { useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";

const OOC: Record<string, string> = { stuck: "卡住", bored: "无聊", confused: "看不懂", meta: "跳出戏外" };

function SuspensionList({ items, empty, verb }: { items: Suspension[]; empty: string; verb: string }) {
  return (
    <List
      items={items}
      itemKey={(s) => s.subject_id}
      empty={empty}
      render={(s) => `「${s.label}」${actDepthLabel(s.introduced_depth)}写入，此后 ${String(s.suspended_for)} 幕${verb}`}
    />
  );
}

export function InsightsPage() {
  const { channelId } = useChannelScope();
  const { branchId } = useStageModel();
  const diag = useDiagnostics(channelId, branchId);
  const perms = usePermissions(channelId).data;
  return (
    <main>
      <h1>诊断</h1>
      <QueryState q={diag}>
        {(d) => (
          <>
            <section>
              <h2>分歧衰减</h2>
              <List
                items={d.decay}
                itemKey={(x) => `${String(x.fork_act_id)}-${x.other_branch_id}`}
                empty={`还没有${terms.keyAct}——只有一条路的时候，谈不上分歧活不活`}
                render={(x) => x.per_depth_diff.map((p) => `${actDepthLabel(p.depth)} ${String(p.count)}`).join(" · ")}
              />
            </section>
            <section>
              <h2>伏笔悬置</h2>
              <SuspensionList items={d.suspensions} empty="没有悬着的线头" verb="未再提起" />
            </section>
            <section>
              <h2>死设定</h2>
              <SuspensionList items={d.dead_facts} empty="设定都在被用" verb="从未产生后果" />
            </section>
            <section>
              <h2>{terms.conflict}（待裁决 {d.open_conflicts.count}）</h2>
              {d.open_conflicts.count ? <Link to={`/channels/${channelId}`}>去舞台裁决</Link> : <p>没有待裁决的相抵</p>}
            </section>
            {perms?.ooc_channel !== false ? (
              <section>
                <h2>桌外</h2>
                <List items={d.ooc_signals} itemKey={(x) => x.event_id} empty="没有桌外的话" render={(x) => `「${x.quote}」${OOC[x.tag] ?? ""}`} />
              </section>
            ) : null}
          </>
        )}
      </QueryState>
    </main>
  );
}
