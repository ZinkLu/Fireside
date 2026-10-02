import type { StylePreset } from "@fireside/api-client";
import { Button, Field, List, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";

export function useStylePresets(worldId: string) {
  const c = useClient();
  return useQuery({ queryKey: ["stylePresets", worldId], queryFn: () => c.GET<StylePreset[]>(`/worlds/${worldId}/style-presets`) });
}

/** 画风：列表、新建、设为缺省、删除。 */
export function StylePresetsPanel({ worldId }: { worldId: string }) {
  const c = useClient();
  const q = useStylePresets(worldId);
  const keys = [["stylePresets", worldId]];
  const [name, setName] = useState("");
  const [prefix, setPrefix] = useState("");
  const [suffix, setSuffix] = useState("");
  const [negative, setNegative] = useState("");
  const create = useAction(
    () => c.POST(`/worlds/${worldId}/style-presets`, { body: { name, prompt_prefix: prefix, prompt_suffix: suffix, negative: negative || null } }),
    { invalidate: keys, onSuccess: () => { setName(""); setPrefix(""); setSuffix(""); setNegative(""); } },
  );
  const setDefault = useAction((id: string) => c.PUT(`/worlds/${worldId}/style-presets/default`, { body: { style_preset_id: id } }), { invalidate: keys });
  const remove = useAction((id: string) => c.DELETE(`/style-presets/${id}`), { invalidate: keys });
  return (
    <section>
      <h3>画风</h3>
      <List
        items={q.data ?? []}
        itemKey={(p) => p.id}
        empty="还没有画风"
        render={(p) => (
          <>
            {p.name}
            {p.is_default ? "（缺省）" : ""} <small>{[p.prompt_prefix, p.prompt_suffix].filter(Boolean).join(" … ")}</small>{" "}
            {!p.is_default ? <Button onClick={() => setDefault.mutate(p.id)}>设为缺省</Button> : null} <Button onClick={() => remove.mutate(p.id)}>删掉</Button>
          </>
        )}
      />
      <fieldset>
        <legend>新建画风</legend>
        <Field label="名字"><TextInput value={name} onChange={setName} /></Field>
        <Field label="描述前缀"><TextInput value={prefix} onChange={setPrefix} /></Field>
        <Field label="描述后缀"><TextInput value={suffix} onChange={setSuffix} /></Field>
        <Field label="不要出现的东西"><TextInput value={negative} onChange={setNegative} /></Field>
        <Button disabled={!name.trim()} loading={create.isPending} onClick={() => create.mutate()}>新建</Button>
      </fieldset>
    </section>
  );
}
