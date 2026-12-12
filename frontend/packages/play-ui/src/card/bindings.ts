import { isJsonValue, type JsonValue } from "@fireside/domain/json";
import { seatRoleLabels } from "@fireside/domain/table";
import type { SheetSeat } from "./CharacterSheet";
import { documentLabel } from "./documentLabels.ts";
import type { CardNode } from "./parse";

export function bindings(seat: SheetSeat, root: CardNode) {
  const values = new Map<string, JsonValue>();
  const names = new Map<string, string>();

  for (const { key, value } of seat.state) {
    if (isJsonValue(value)) values.set(key, value);
    names.set(key.trim().toLowerCase(), key);
  }

  for (const [alias, key] of Object.entries(seat.state_aliases ?? {})) {
    if (!names.has(alias.toLowerCase())) names.set(alias.toLowerCase(), key);
  }

  const resolve = (key: string) => (values.has(key) ? key : (names.get(key.trim().toLowerCase()) ?? key));

  const builtins = new Map([
    ["$name", seat.name],
    ["$role", seatRoleLabels[seat.role]],
    ["$summary", seat.summary],
    ["$body", seat.body_markdown],
  ]);

  // Explicit fields win regardless of placement. Otherwise the first matching group owns the key.
  const explicit = new Set<string>();
  const groupByKey = new Map<string, CardNode>();

  function collect(node: CardNode) {
    const { attrs, tag, children } = node;

    if (tag === "field") {
      if (attrs.key && !builtins.has(attrs.key)) explicit.add(resolve(attrs.key));

      if (attrs.max) explicit.add(resolve(attrs.max));
    }

    if (tag === "group")
      for (const { key, group } of seat.state_fields ?? []) {
        if (!groupByKey.has(key) && (group === attrs.name || documentLabel(group) === attrs.name))
          groupByKey.set(key, node);
      }

    children.forEach(collect);
  }

  collect(root);

  return {
    itemsFor: (node: CardNode) => {
      const owner = node.tag === "group" ? node : undefined;

      return seat.state.filter(({ key }) => !explicit.has(key) && groupByKey.get(key) === owner);
    },
    get: (key: string) => builtins.get(key) ?? values.get(resolve(key)),
  };
}
