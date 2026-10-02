import type { EntityId, SeatId } from "@fireside/api-client";

export type ViewMode =
  | { kind: "author" }
  | { kind: "seat"; seatId: SeatId; entityId: EntityId; displayName: string; locked?: boolean };

export type AsSeat = (SeatId & {}) | "author";
export const asSeatOf = (v: ViewMode): AsSeat => (v.kind === "seat" ? v.seatId : "author");

export type Feature =
  | "direction" | "summary" | "candidates" | "conflicts" | "reminders" | "annotations"
  | "lines" | "compare" | "insights" | "export" | "channelSettings" | "secretFacts" | "usage"
  | "runControls" | "seatSwitch" | "privateInsetOthers" | "directorNotes" | "globalSettings" | "study" | "agents";

const seatHidden: ReadonlySet<Feature> = new Set<Feature>([
  "direction", "summary", "candidates", "conflicts", "reminders", "annotations",
  "lines", "compare", "insights", "export", "channelSettings", "secretFacts", "usage",
  "runControls", "seatSwitch", "privateInsetOthers", "directorNotes", "agents",
]);

/** 只决定"显示什么"；"给什么"由服务端 as_seat 决定。 */
export function canSee(v: ViewMode, f: Feature): boolean {
  if (v.kind === "author") return true;
  if (v.locked) return !seatHidden.has(f) && f !== "globalSettings" && f !== "study";
  return !seatHidden.has(f);
}
