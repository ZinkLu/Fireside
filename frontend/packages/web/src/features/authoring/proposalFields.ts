import type { DiffSplitMode } from "./textDiff";
import type { JsonObject } from "@fireside/domain";
import type { AuthoringOperation, AuthoringProposal } from "./types";

export const proposalTarget = (proposal: AuthoringProposal) => proposal.module_id ? { worldId: "", moduleId: proposal.module_id } : { worldId: proposal.world_id };

export const scopeLabel = (proposal: AuthoringProposal) => proposal.module_id ? "本模组" : "世界";

/** Re-type a generated attributes record: the contract erases its JsonValue schema to unknown. */
export function attributeRecord(value: NonNullable<AuthoringOperation["attributes"]>): JsonObject {
  // SAFETY: Operation.attributes is server JSON per the generated schema, which erases
  // the JsonValue contract to unknown; the cast restores it without copying the record.
  return value as JsonObject;
}

export const fieldSplitMode = (key: string): DiffSplitMode => key === "file_tree" || key === "attributes" || key === "aliases" ? "lines" : "prose";
