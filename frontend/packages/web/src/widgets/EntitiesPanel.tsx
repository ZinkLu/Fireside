import type { CharacterProfile, Entity, EntityKind } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Drawer, Field, List, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useEntities } from "../entities/world";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";

const KINDS = Object.entries(terms.entityKind).map(([value, label]) => ({ value: value as EntityKind, label }));

function NewEntityForm({ worldId }: { worldId: string }) {
  const c = useClient();
  const [kind, setKind] = useState<EntityKind>("character");
  const [name, setName] = useState("");
  const [summary, setSummary] = useState("");
  const add = useAction(() => c.POST(`/worlds/${worldId}/entities`, { body: { kind, name, summary } }), {
    invalidate: [["entities", worldId]],
    onSuccess: () => {
      setName("");
      setSummary("");
    },
  });
  return (
    <fieldset>
      <legend>＋ 人物 / 地点 / 物件 / 势力</legend>
      <Select value={kind} options={KINDS} onChange={setKind} aria-label="种类" /> <TextInput value={name} onChange={setName} placeholder="名字" />{" "}
      <TextInput value={summary} onChange={setSummary} placeholder="一行简介" />{" "}
      <Button disabled={!name.trim()} loading={add.isPending} onClick={() => { add.mutate(); }}>添上</Button>
    </fieldset>
  );
}

type TextProfileField = "persona" | "voice" | "motivation" | "play_notes";
const PROFILE_FIELDS: [TextProfileField, string][] = [
  ["persona", "性格"], ["voice", "说话方式"], ["motivation", "想要什么"], ["play_notes", "演法备注（只有驱动席看得见）"],
];

function EntityDrawer({ entity, onClose }: { entity: Entity; onClose: () => void }) {
  const c = useClient();
  const [name, setName] = useState(entity.name);
  const [summary, setSummary] = useState(entity.summary ?? "");
  const [profile, setProfile] = useState<CharacterProfile>(entity.profile ?? {});
  const [beliefs, setBeliefs] = useState((entity.profile?.initial_beliefs ?? []).join("\n"));
  const keys = [["entities", entity.world_id]];
  const save = useAction(
    () =>
      c.PATCH(`/entities/${entity.id}`, {
        body: {
          name, summary,
          ...(entity.kind === "character" ? { profile: { ...profile, initial_beliefs: beliefs.split("\n").filter(Boolean) } } : {}),
        },
      }),
    { invalidate: keys, successText: "已保存" },
  );
  const archive = useAction(() => c.DELETE(`/entities/${entity.id}`), { invalidate: keys, onSuccess: onClose });
  return (
    <Drawer open onClose={onClose} title={entity.kind === "character" ? terms.profile : entity.name}>
      <Field label="名字"><TextInput value={name} onChange={setName} /></Field>
      <Field label="简介"><TextInput value={summary} onChange={setSummary} /></Field>
      {entity.kind === "character" ? (
        <>
          {PROFILE_FIELDS.map(([k, label]) => (
            <Field key={k} label={label}>
              <TextArea value={profile[k] ?? ""} onChange={(v) => { setProfile({ ...profile, [k]: v }); }} />
            </Field>
          ))}
          <Field label="开局时以为的事（每行一条，可以是假的）"><TextArea value={beliefs} onChange={setBeliefs} /></Field>
        </>
      ) : null}
      <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button>{" "}
      <Button loading={archive.isPending} onClick={() => { archive.mutate(); }}>收起不用</Button>
    </Drawer>
  );
}

export function EntitiesPanel({ worldId, editable }: { worldId: string; editable: boolean }) {
  const q = useEntities(worldId);
  const [open, setOpen] = useState<Entity | null>(null);
  return (
    <section>
      {editable ? <NewEntityForm worldId={worldId} /> : null}
      <QueryState q={q}>
        {(es) => (
          <List
            items={es.filter((e) => e.status !== "archived")}
            itemKey={(e) => e.id}
            empty="先立几条设定，再上人物"
            render={(e) => (
              <>
                [{terms.entityKind[e.kind]}] {e.name} {e.summary ? `· ${e.summary}` : ""}{" "}
                {editable ? <Button onClick={() => { setOpen(e); }}>查看 / 编辑</Button> : null}
              </>
            )}
          />
        )}
      </QueryState>
      {open ? <EntityDrawer key={open.id} entity={open} onClose={() => { setOpen(null); }} /> : null}
    </section>
  );
}
