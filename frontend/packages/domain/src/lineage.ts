import type { Act, ActId } from "@fireside/api-client";

/** root … act（遇环截断）。 */
export function lineagePath(acts: readonly Pick<Act, "id" | "parent_act_id">[], actId: ActId): ActId[] {
  const byId = new Map(acts.map((a) => [a.id, a]));
  const out: ActId[] = [];
  const seen = new Set<ActId>();
  let cur: ActId | null | undefined = actId;
  while (cur && !seen.has(cur)) {
    seen.add(cur);
    out.push(cur);
    cur = byId.get(cur)?.parent_act_id ?? null;
  }
  return out.reverse();
}

export function lineageIndex(acts: readonly Pick<Act, "id" | "parent_act_id">[], tipActId: ActId): ReadonlyMap<ActId, number> {
  return new Map(lineagePath(acts, tipActId).map((id, i) => [id, i]));
}
