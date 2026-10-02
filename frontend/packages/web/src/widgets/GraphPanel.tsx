import type { AsSeat } from "@fireside/domain";
import { List } from "@fireside/ui";
import { useGraph } from "../entities/world";
import { QueryState } from "../shared/ui/QueryState";

const PRED: Record<string, string> = {
  located_in: "位于", status_is: "状态是", owns: "拥有", related_to: "关系是", knows: "知道", believes: "以为",
  wants: "想要", hostile_to: "敌对于", allied_with: "结盟于", member_of: "属于", has_trait: "特质", owes: "欠", holds: "持有",
};

/** 关系图（以文字列表呈现）。 */
export function GraphPanel({ worldId, branch, asSeat }: { worldId: string; branch: string | null; asSeat: AsSeat }) {
  const q = useGraph(worldId, branch, asSeat);
  return (
    <section>
      <h3>{asSeat === "author" ? "关系图" : "我所知道的关系"}</h3>
      <QueryState q={q}>
        {(g) => {
          const name = (x: string | { literal: string }) => (typeof x === "string" ? g.nodes.find((n) => n.id === x)?.name ?? "某人" : x.literal);
          return (
            <>
              <p>人物与事物：{g.nodes.map((n) => n.name).join("、") || "暂无"}</p>
              <List
                items={g.state_edges}
                itemKey={(e) => e.fact_id}
                empty="还没有可画的关系"
                render={(e) => (
                  <>
                    {e.modality === "believed" ? `（${name(e.subject)}以为）` : ""}
                    {name(e.subject)} {PRED[e.predicate] ?? e.predicate} {name(e.object)}
                  </>
                )}
              />
              {g.event_edges.length ? (
                <>
                  <h4>发生过的</h4>
                  <List items={g.event_edges} itemKey={(e) => e.event_id} render={(e) => `${name(e.subject)} ${PRED[e.predicate] ?? e.predicate} ${name(e.object)}${e.depth ? `（第 ${String(e.depth)} 幕）` : ""}`} />
                </>
              ) : null}
              {asSeat === "author" && g.conflicts.length ? <p>有 {g.conflicts.length} 处相抵</p> : null}
            </>
          );
        }}
      </QueryState>
    </section>
  );
}
