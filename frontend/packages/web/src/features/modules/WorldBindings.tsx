import { Checkbox } from "@fireside/ui";
import type { WorldSource } from "@fireside/api-client";
import { useWorlds } from "../../entities/worlds/queries";

export function WorldBindings({base, selected, pins = [], onChange}: {
  base: string; selected: string[]; pins?: WorldSource[]; onChange: (ids: string[]) => void;
}) {
  const worlds = useWorlds();
  const choices = new Map(pins.map(source => [source.world_id, source.name]));

  for (const world of worlds.data ?? []) choices.set(world.id, world.name);
  choices.delete(base);

  if (!choices.size) return null;

  return <fieldset><legend>可引用的公共世界</legend>
    {Array.from(choices, ([id, name]) => <Checkbox key={id} label={name} checked={selected.includes(id)}
      onChange={checked => { onChange(checked ? [...selected, id] : selected.filter(value => value !== id)); }} />)}
  </fieldset>;
}
