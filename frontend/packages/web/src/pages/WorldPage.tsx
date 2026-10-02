import { Button, Field, Tabs, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useEntities, useWorld } from "../entities/world";
import { HandwriteFactForm } from "../features/factActions";
import { useClient } from "../shared/api/client";
import { useWorldStream } from "../shared/api/realtime";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { EntitiesPanel } from "../widgets/EntitiesPanel";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";
import { MediaPanel } from "../widgets/MediaPanel";

type Tab = "entities" | "facts" | "graph" | "media";

function WorldHeader({ worldId }: { worldId: string }) {
  const c = useClient();
  const nav = useNavigate();
  const q = useWorld(worldId);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const save = useAction(() => c.PATCH(`/worlds/${worldId}`, { body: { name, description: desc } }), {
    invalidate: [qk.world(worldId), qk.worlds()],
    onSuccess: () => { setEditing(false); },
  });
  const del = useAction(() => c.DELETE(`/worlds/${worldId}`), { invalidate: [qk.worlds()], onSuccess: () => { void nav("/"); } });
  return (
    <QueryState q={q}>
      {(w) => (
        <header>
          <h1>{w.name} · 世界</h1>
          {w.description ? <p>{w.description}</p> : null}
          <p>
            <Button
              onClick={() => {
                setName(w.name);
                setDesc(w.description ?? "");
                setEditing(!editing);
              }}
            >
              改名 / 描述
            </Button>{" "}
            <Link to={`/?new=1&world=${w.id}`}>在此世界开一部新剧本</Link> <Link to={`/worlds/${w.id}/export`}>导出模组</Link>{" "}
            <Link to={`/import?into=${w.id}`}>导入到这个世界</Link>{" "}
            <Button onClick={() => { if (window.confirm("删掉这个世界？")) del.mutate(); }}>删除世界</Button>
          </p>
          {editing ? (
            <div>
              <Field label="名字"><TextInput value={name} onChange={setName} /></Field>
              <Field label="描述"><TextArea value={desc} onChange={setDesc} /></Field>
              <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button>
            </div>
          ) : null}
        </header>
      )}
    </QueryState>
  );
}

export function WorldPage() {
  const { worldId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab: Tab = rawTab ? (rawTab as Tab) : "entities";
  const characters = (useEntities(worldId).data ?? []).filter((e) => e.kind === "character");
  useWorldStream(worldId);
  return (
    <main>
      <WorldHeader worldId={worldId} />
      <Tabs<Tab>
        value={tab}
        onChange={(t) => { setParams({ tab: t }); }}
        items={[
          { key: "entities", label: "人物与地点" },
          { key: "facts", label: "设定" },
          { key: "graph", label: "关系图" },
          { key: "media", label: "素材" },
        ]}
      >
        {tab === "entities" ? <EntitiesPanel worldId={worldId} editable /> : null}
        {tab === "facts" ? (
          <>
            <HandwriteFactForm worldId={worldId} characters={characters} />
            <FactsPanel worldId={worldId} query={{}} asSeat="author" editable />
          </>
        ) : null}
        {tab === "graph" ? <GraphPanel worldId={worldId} branch={null} asSeat="author" /> : null}
        {tab === "media" ? <MediaPanel worldId={worldId} /> : null}
      </Tabs>
    </main>
  );
}
