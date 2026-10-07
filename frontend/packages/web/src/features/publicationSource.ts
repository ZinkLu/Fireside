import type { Act, Branch } from "@fireside/api-client";

/** A branch includes inherited ancestors, never a sibling line's committed acts. */
export function committedPublicationActs(acts: readonly Act[], branch: Branch | undefined): Act[] {
  const byId = new Map(acts.map((act) => [act.id, act]));
  const lineage: Act[] = [];
  const seen = new Set<string>();
  let id = branch?.draft_act_id ?? branch?.tip_act_id;
  while (id && !seen.has(id)) {
    seen.add(id);
    const act = byId.get(id);
    if (!act) break;
    if (act.status === "committed") lineage.push(act);
    id = act.parent_act_id;
  }
  return lineage.reverse();
}
