import type { WorldDetail, WorldWorkspace } from "@fireside/api-client";
import { Banner, Button, Dialog, Field, Select, TextArea, TextInput, type MenuItem } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useWorld } from "../entities/world";
import { ruleOptions, useRules } from "../entities/rules/api";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES } from "../shared/modules";
import { QueryState } from "../shared/ui/QueryState";
import { DocumentWorkspace } from "../widgets/editor/DocumentWorkspace";

type WorldDialog = "info" | "import" | "media" | "fork" | "delete" | null;

function WorldEditorContent({ world }: { world: WorldWorkspace }) {
  const worldId = world.id;
  const client = useClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const rules = useRules();
  const [boundRule, setBoundRule] = useState(world.rules);
  const [dialog, setDialog] = useState<WorldDialog>(null);
  const [infoName, setInfoName] = useState(world.name);
  const [infoDesc, setInfoDesc] = useState(world.description);
  const [forkName, setForkName] = useState("");



  useEffect(() => {
    document.title = `${world.name} · ${APP_MODULES.worlds.label} · Fireside`;
    return () => { document.title = "Fireside"; };
  }, [world.name]);

  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const patchWorld = (body: { name?: string; description?: string; rules?: string }) => {
    const run = queue.current.then(async () => {
      const updated = await client.PATCH<WorldDetail>(`/worlds/${worldId}`, { body });
      qc.setQueryData<WorldDetail>(qk.world(worldId), (prev) => (prev ? { ...prev, ...updated } : updated));
      void qc.invalidateQueries({ queryKey: qk.worlds() });
      return updated;
    });
    queue.current = run.then(() => undefined, () => undefined);
    return run;
  };

  const removeWorld = useAction(() => client.DELETE(`/worlds/${worldId}`), {
    invalidate: [qk.worlds()],
    onSuccess: () => { void navigate(APP_MODULES.worlds.to); },
    onError: () => true,
  });

  const forkWorld = useAction((name: string) => client.POST<WorldDetail>(`/worlds/${worldId}/fork`, { body: { name } }), {
    invalidate: [qk.worlds()],
    successText: "已复制世界",
    onSuccess: (copy) => { setDialog(null); void navigate(`/worlds/${copy.id}`); },
    onError: () => true,
  });

  const menuItems: MenuItem[] = [
    {
      key: "info",
      label: "世界信息…",
      onSelect: () => {
        setInfoName(world.name);
        setInfoDesc(world.description);
        setDialog("info");
      },
    },
    { key: "module", label: "基于这个世界新建模组", onSelect: () => { void navigate(`/modules?new=1&world=${worldId}`); } },
    {
      key: "fork",
      label: "复制这个世界…",
      onSelect: () => {
        forkWorld.reset();
        setForkName(`${world.name}（副本）`);
        setDialog("fork");
      },
    },
    { key: "delete", label: "删除世界…", danger: true, onSelect: () => { removeWorld.reset(); setDialog("delete"); } },
  ];


  return (
    <>
      <DocumentWorkspace scope="world" containerId={worldId} title={world.name} storedTree={world.file_tree}
        schema={world.rule_schema} backTo={APP_MODULES.worlds.to} menu={menuItems} />
      <Dialog
        open={dialog === "info"}
        title="世界信息"
        onClose={() => { setDialog(null); }}
        footer={
          <>
            <Button onClick={() => { setDialog(null); }}>取消</Button>
            <Button
              variant="primary"
              disabled={!infoName.trim()}
              onClick={() => {
                void patchWorld({ name: infoName.trim(), description: infoDesc, rules: boundRule }).then(() => { setDialog(null); });
              }}
            >
              保存
            </Button>
          </>
        }
      >
        <div className="ed-dialog-grid">
          <Field label="世界名称">
            <TextInput value={infoName} maxLength={120} onChange={setInfoName} />
          </Field>
          <Field label="绑定规则"><Select value={boundRule} onChange={setBoundRule} options={ruleOptions(rules.data)} /></Field>
          <Field label="世界简介">
            <TextArea rows={5} value={infoDesc} onChange={setInfoDesc} placeholder="简述这个世界的基调与背景…" />
          </Field>
        </div>
      </Dialog>

      <Dialog
        open={dialog === "fork"}
        title="复制这个世界"
        onClose={() => { if (!forkWorld.isPending) setDialog(null); }}
        footer={
          <Button
            variant="primary"
            disabled={!forkName.trim()}
            loading={forkWorld.isPending}
            onClick={() => { forkWorld.mutate(forkName.trim()); }}
          >
            复制
          </Button>
        }
      >
        <div className="ed-dialog-grid">
          <Field label="新世界的名称">
            <TextInput value={forkName} maxLength={120} disabled={forkWorld.isPending} onChange={setForkName} />
          </Field>
          {forkWorld.error ? <Banner tone="danger">{errorText(forkWorld.error)}</Banner> : null}
        </div>
      </Dialog>

      <Dialog
        open={dialog === "delete"}
        title={`删除「${world.name}」？`}
        onClose={() => { if (!removeWorld.isPending) setDialog(null); }}
        footer={
          <>
            <Button disabled={removeWorld.isPending} onClick={() => { setDialog(null); }}>保留世界</Button>
            <Button variant="danger" loading={removeWorld.isPending} onClick={() => { removeWorld.mutate(); }}>确认删除</Button>
          </>
        }
      >
        <p>这个操作无法撤销。已经从它建出的模组不受影响。</p>
        {removeWorld.error ? <Banner tone="danger">{errorText(removeWorld.error)}</Banner> : null}
      </Dialog>
    </>
  );
}

export function WorldPage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  return (
    <QueryState q={world}>
      {(detail) => <WorldEditorContent key={detail.id} world={detail} />}
    </QueryState>
  );
}
