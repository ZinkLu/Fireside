import type { Branch, Quote } from "@fireside/api-client";
import { layoutTrackGraph, terms } from "@fireside/domain";
import { Button, List, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useTimeline } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useBranchActions } from "../features/branchActions";
import { TaskStatus } from "../features/TaskStatus";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";

const STYLE = { ink: terms.canon, indigo: `${terms.branch}（推进中）`, dashed: `${terms.extra} / ${terms.discarded}` };

function BranchRow({ b, isCanon, actions }: { b: Branch; isCanon: boolean; actions: ReturnType<typeof useBranchActions> }) {
  const { channelId } = useChannelScope();
  const { quote } = useMoney();
  const [name, setName] = useState(b.name);
  const [n, setN] = useState(1);
  const [q, setQ] = useState<Quote | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  return (
    <div>
      <b>{b.name}</b> {isCanon ? `（${terms.canon}）` : b.status === "abandoned" ? `（${terms.extra}）` : `（${terms.branch}）`}{" "}
      <Link to={`/channels/${channelId}?branch=${b.id}`}>回到舞台</Link>{" "}
      <TextInput value={name} onChange={setName} aria-label="改名" />{" "}
      <Button disabled={name === b.name || !name.trim()} onClick={() => { actions.rename.mutate({ id: b.id, name }); }}>改名</Button>{" "}
      {!isCanon ? <Button onClick={() => { actions.setCanon.mutate(b.id); }}>定为{terms.canon}</Button> : null}{" "}
      {!isCanon && b.status !== "abandoned" ? <Button onClick={() => { actions.abandon.mutate(b.id); }}>标为{terms.discarded}</Button> : null}{" "}
      <span>
        往前推 <input type="number" min={1} max={20} value={n} onChange={(e) => { setN(Number(e.target.value) || 1); }} /> 幕{" "}
        <Button onClick={() => { actions.advanceQuote.mutate({ id: b.id, acts: n }, { onSuccess: setQ }); }}>先报价</Button>{" "}
        <Button
          cost={quote(q)}
          onClick={() => { actions.advance.mutate({ id: b.id, acts: n, budget: (q?.total_usd_micros ?? 0) || undefined }, { onSuccess: (r) => { setTaskId(r.task_id); } }); }}
        >
          推进
        </Button>{" "}
        {taskId ? <TaskStatus taskId={taskId} label="自动推进" /> : null}
      </span>
    </div>
  );
}

export function LinesPage() {
  const { channelId } = useChannelScope();
  const nav = useNavigate();
  const timeline = useTimeline();
  const actions = useBranchActions((bid) => { void nav(`/channels/${channelId}?branch=${bid}`); });
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  return (
    <main>
      <h1>{terms.branch}</h1>
      <p>大多数幕只有一条路——只有{terms.keyAct}才分岔。点任意一幕，可以回去换一条路；当前的进度会原样留作{terms.extra}。</p>
      <QueryState q={timeline}>
        {(tl) => {
          const layout = layoutTrackGraph(tl);
          return (
            <>
              <h2>图例</h2>
              <List items={layout.columns} itemKey={(c) => c.branchId} render={(c) => `第 ${String(c.col + 1)} 列：${c.name} · ${STYLE[c.lineStyle]}`} />
              <h2>走过的幕</h2>
              <List
                items={layout.nodes}
                itemKey={(n) => n.id}
                empty="还没有开过幕"
                render={(n) => (
                  <div>
                    {"　".repeat(n.col)}● {n.depthLabel} {n.act.title ?? ""}
                    {n.isKeyAct ? `【${terms.keyAct}】` : ""}
                    {n.isDraft ? "（草稿）" : ""}
                    {n.isTip ? "（推到此处）" : ""}
                    {n.act.direction ? <small>{"\u3000"}{n.act.direction.slice(0, 40)}</small> : null}{" "}
                    <Link to={`/channels/${channelId}?branch=${n.act.branch_id}&act=${n.id}`}>回看</Link>{" "}
                    {n.act.status === "committed" ? (
                      <>
                        <Button onClick={() => { if (window.confirm("之后的幕原样留作番外，一步可回；回去换路不删任何东西。")) actions.redraft.mutate(n.id); }}>
                          {terms.redraft}
                        </Button>{" "}
                        <Button onClick={() => { actions.create.mutate({ fromActId: n.id }); }}>{terms.branchFrom}</Button>
                      </>
                    ) : null}
                  </div>
                )}
              />
              <h2>每条线</h2>
              <List items={tl.branches} itemKey={(x) => x.id} render={(x) => <BranchRow b={x} isCanon={x.id === tl.canon_branch_id} actions={actions} />} />
              <h2>{terms.compare}两条线</h2>
              <p>
                <select value={a} onChange={(e) => { setA(e.target.value); }} aria-label="甲">
                  <option value="">选一条</option>
                  {tl.branches.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>{" "}
                <select value={b} onChange={(e) => { setB(e.target.value); }} aria-label="乙">
                  <option value="">选另一条</option>
                  {tl.branches.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>{" "}
                <Button disabled={!a || !b || a === b} onClick={() => { void nav(`/channels/${channelId}/compare?a=${a}&b=${b}`); }}>
                  {terms.compare}两条线
                </Button>{" "}
                <small>纯查询 · 不新增花费</small>
              </p>
            </>
          );
        }}
      </QueryState>
    </main>
  );
}
