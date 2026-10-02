import type { Entity, Fact, Knowledge } from "@fireside/api-client";
import { terms, type AsSeat } from "@fireside/domain";
import { Badge, Button, Drawer, List, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useEntities, useFactDetail, useFacts } from "../entities/world";
import { FactActions } from "../features/factActions";
import { QueryState } from "../shared/ui/QueryState";

function knowsText(f: Fact, names: Map<string, string>) {
  // 线上的 knowledge 可能缺 known_by，按空处理。
  const knowledge: Partial<Knowledge> = f.knowledge;
  if (knowledge.scope === "common") return "所有人知道";
  return `只有${(knowledge.known_by ?? []).map((id) => names.get(id) ?? "某人").join("、") || "驱动席"}知道`;
}

function FactDetailDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const q = useFactDetail(id);
  return (
    <Drawer open={Boolean(id)} onClose={onClose} title="设定详情">
      <QueryState q={q}>
        {(d) => (
          <div>
            <p>{d.statement}</p>
            {d.references ? <p>被提到 {d.references.count} 次{d.references.last_depth ? `，最近在第 ${String(d.references.last_depth)} 幕` : ""}</p> : null}
            <h4>修订记录</h4>
            <List items={d.revision_chain ?? []} itemKey={(f) => f.id} empty="没有修订" render={(f) => f.statement} />
            <h4>不再作数的记录</h4>
            <List items={d.terminations ?? []} itemKey={(t) => t.id} empty="一直作数" render={(t) => `${t.act_id ? "自某一幕起" : "全局"}${t.note ? ` · ${t.note}` : ""}`} />
          </div>
        )}
      </QueryState>
    </Drawer>
  );
}

/** 设定列表：世界页（全部）与剧本世界页（当前线生效）共用。 */
export function FactsPanel({
  worldId, query, asSeat, editable, showLayer = true,
}: { worldId: string; query: Record<string, string | undefined>; asSeat: AsSeat; editable: boolean; showLayer?: boolean }) {
  const [layer, setLayer] = useState<"" | "world" | "channel">("");
  const [q, setQ] = useState("");
  const [detail, setDetail] = useState<string | null>(null);
  const facts = useFacts(worldId, { ...query, layer: layer || undefined, q: q || undefined }, asSeat);
  const entities: Entity[] = useEntities(worldId).data ?? [];
  const names = new Map(entities.map((e) => [e.id, e.name]));
  const characters = entities.filter((e) => e.kind === "character");
  return (
    <section>
      <div>
        {showLayer ? (
          <Select
            aria-label="筛选"
            value={layer}
            placeholder="全部"
            options={[{ value: "world", label: terms.layer.world }, { value: "channel", label: terms.layer.channel }]}
            onChange={setLayer}
          />
        ) : null}{" "}
        <TextInput value={q} onChange={setQ} placeholder="搜索" />
      </div>
      <QueryState q={facts}>
        {(fs) => (
          <List
            items={fs}
            itemKey={(f) => f.id}
            empty="这里还没有设定——推一幕，或手写一条"
            render={(f) => (
              <div>
                {showLayer ? <Badge>{f.layer === "world" ? "世" : "此"}</Badge> : null} {f.statement}{"\u3000"}<small>{knowsText(f, names)}</small>
                {f.effective === false || f.terminated_at_act ? <small>{"\u3000"}不再作数</small> : null}{" "}
                <Button onClick={() => { setDetail(f.id); }}>详情</Button> {editable ? <FactActions fact={f} characters={characters} /> : null}
              </div>
            )}
          />
        )}
      </QueryState>
      {detail ? <FactDetailDrawer id={detail} onClose={() => { setDetail(null); }} /> : null}
    </section>
  );
}
