import { actDepthLabel, terms } from "@fireside/domain";
import { Button, List, Select, Table } from "@fireside/ui";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useChannel, useCompare, useTimeline } from "../entities/channel";
import { useEntities } from "../entities/world";
import { useBranchActions } from "../features/branchActions";
import { PickFactButton } from "../features/factActions";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";

export function ComparePage() {
  const { channelId } = useChannelScope();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const tl = useTimeline().data;
  const channel = useChannel(channelId).data;
  const a = params.get("a") ?? tl?.canon_branch_id ?? "";
  const b = params.get("b") ?? tl?.branches.find((x) => x.id !== a)?.id ?? "";
  const cmp = useCompare(channelId, a, b);
  const entities = useEntities(channel?.world_id).data ?? [];
  const ename = (id: string | null) => entities.find((e) => e.id === id)?.name ?? "其他";
  const actions = useBranchActions();
  const branchOpts = (tl?.branches ?? []).map((x) => ({ value: x.id, label: x.name }));
  const canon = tl?.canon_branch_id ?? a;

  return (
    <main>
      <h1>{terms.compare}</h1>
      <p>这里只陈列查得到的差异，不替你判断哪条更好。</p>
      <p>
        <Select value={a} options={branchOpts} onChange={(v) => { setParams({ a: v, b }); }} aria-label="甲" />{" "}
        <Select value={b} options={branchOpts} onChange={(v) => { setParams({ a, b: v }); }} aria-label="乙" />
      </p>
      {a && b && a !== b ? (
        <QueryState q={cmp}>
          {(c) => (
            <>
              <p>
                {c.a.name}{"\u3000"}已推到{actDepthLabel(c.a.depth)}{"\u3000"}｜{"\u3000"}{c.b.name}{"\u3000"}已推到{actDepthLabel(c.b.depth)}
              </p>
              <h2>差异项逐幕清点</h2>
              {c.note ? <p>{c.note}</p> : null}
              <p>{c.per_depth_diff.map((d) => `${actDepthLabel(d.depth)} ${String(d.count)} 条`).join("　") || "两条线还没都推过分岔的那一幕"}</p>
              <h2>此刻的差别</h2>
              <Table
                rows={c.terminal_diffs}
                rowKey={(r) => r.entity_id ?? "none"}
                empty="看不出差别"
                columns={[
                  { key: "e", header: "谁", render: (r) => ename(r.entity_id) },
                  { key: "a", header: c.a.name, render: (r) => r.a_facts.map((f) => f.statement).join("；") },
                  {
                    key: "b",
                    header: c.b.name,
                    render: (r) => (
                      <>
                        {r.b_facts.map((f) => (
                          <span key={f.fact_id}>
                            {f.statement} {c.b.branch_id !== canon ? <PickFactButton factId={f.fact_id} targetBranchId={canon} /> : null}；
                          </span>
                        ))}
                      </>
                    ),
                  },
                ]}
              />
              <h2>只在一条线上发生的事</h2>
              <List
                items={c.exclusive_events}
                itemKey={(x) => x.event_id}
                empty="没有"
                render={(x) => (
                  <>
                    {x.branch_id === c.a.branch_id ? c.a.name : c.b.name} · {actDepthLabel(x.act_depth)}{" "}
                    <Link to={`/channels/${channelId}?branch=${x.branch_id}&act=${x.act_id}`}>回看</Link>{" "}
                    {x.branch_id !== canon ? x.fact_ids.map((f) => <PickFactButton key={f} factId={f} targetBranchId={canon} />) : null}
                  </>
                )}
              />
              <h2>谁的命运岔开了</h2>
              <List items={c.fates} itemKey={(x) => x.entity_id} empty="没有" render={(x) => `${ename(x.entity_id)}：${String(x.a_status)} ｜ ${String(x.b_status)}`} />
              <p>定谁为正传，另一条自动留作番外。番外不删——随时回得去，设定也捡得回来。</p>
              <Button onClick={() => { void nav(`/channels/${channelId}/lines`); }}>先不定，继续并行</Button>{" "}
              {[c.a, c.b].map((h) => {
                const other = h === c.a ? c.b : c.a;
                return (
                  <Button
                    key={h.branch_id}
                    onClick={() => { actions.setCanon.mutate(h.branch_id, { onSuccess: () => { actions.abandon.mutate(other.branch_id); } }); }
                    }
                  >
                    以「{h.name}」为{terms.canon}
                  </Button>
                );
              })}
            </>
          )}
        </QueryState>
      ) : (
        <p>选两条不同的线。</p>
      )}
    </main>
  );
}
