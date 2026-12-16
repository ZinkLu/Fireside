/** Table event merging, seat labels, and session setup. */
import type { GameEvent, GamePace, LobbySeat, SeatOccupant, SeatPlan, SeatPublic, SeatRole } from "@fireside/api-client";

export const seatRoleLabels: Readonly<Record<SeatRole, string>> = { gm: "GM", player: "玩家", npc: "NPC" };
export const paceLabels: Readonly<Record<GamePace, string>> = { active: "进行中", paused: "已暂停" };
export const occupantLabels: Readonly<Record<SeatOccupant, string>> = { ai: "AI", me: "我", open: "留给朋友" };

/** Events displayed in private threads: whispers and clues given to particular seats. Public clues join the story. */
export function isPrivateEvent(event: Pick<GameEvent, "kind" | "visibility">): boolean {
  return event.kind === "whisper" || (event.kind === "reveal" && event.visibility.kind !== "scene");
}

type RevealSource = Pick<GameEvent, "kind" | "seq" | "visibility" | "detail">;

/** Clues a seat holds: private reveals addressed to it and public reveals made while it was in the scene. */
export function revealsFor<E extends RevealSource>(events: readonly E[], seatId: string): E[] {
  return events
    .filter((event) => event.kind === "reveal" && (
      event.detail.shared.includes(seatId)
      || (event.visibility.kind === "scene" && event.visibility.seat_ids.includes(seatId))
    ))
    .sort((a, b) => a.seq - b.seq);
}

/** Merge by sequence number. Live frames and refetches can overlap or arrive out of order. */
export function mergeEvents(current: readonly GameEvent[], incoming: readonly GameEvent[]): GameEvent[] {
  const bySeq = new Map(current.map((event) => [event.seq, event]));

  for (const event of incoming) bySeq.set(event.seq, event);

  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

/** Count members in the current scene, independently of which seats the viewer may inspect. */
export function presentSeatCount(seats: readonly Pick<SeatPublic, "role" | "on_scene">[]): number {
  return seats.filter(seat => seat.role === "gm" || seat.on_scene).length;
}

export interface SceneHeadingParts {
  title: string;
  meta: string;
}

/** Split a legacy scene transition line into its title and optional trailing time/meta segment. */
export function splitSceneText(text: string): SceneHeadingParts {
  const separator = text.lastIndexOf(", ");

  if (separator > 0) {
    return {
      title: text.slice(0, separator).trim(),
      meta: text.slice(separator + 2).trim(),
    };
  }

  return { title: text.trim(), meta: "" };
}

/** Resolve structured scene heading fields from a scene event, falling back to legacy text splitting. */
export function sceneHeadingOf(event: Pick<GameEvent, "text" | "detail">): SceneHeadingParts {
  const title = event.detail.scene_title?.trim() ?? "";
  const meta = event.detail.scene_time?.trim() ?? "";

  if (title || meta) {
    return { title, meta };
  }

  return splitSceneText(event.text);
}

/** Use a generic speaker label for NPCs who have not been introduced. */
export function seatNameOf(seats: readonly Pick<SeatPublic, "id" | "name">[], seatId: string | null | undefined): string {
  return seats.find((seat) => seat.id === seatId)?.name ?? "有人";
}

/** Resolve the owner's self-facing display name, falling back to a localized default when unset. */
export function ownerDisplayNameOf(displayName: string | null | undefined): string {
  const trimmed = displayName?.trim();

  if (trimmed) return trimmed;

  return "我";
}

/** Resolve the badge text for a human-occupied seat held by someone other than the viewer. */
export function humanOccupantLabel(occupantName: string | null | undefined, viewerIsGuest = false): string {
  const trimmed = occupantName?.trim();

  if (trimmed) return trimmed;

  return viewerIsGuest ? "房主" : "朋友";
}

/** Use the first character of the name when no portrait is available. */
export function seatInitial(name: string): string {
  return Array.from(name.trim())[0] ?? "?";
}

/** Credit an NPC portrayal to the character and other contributions to the seat. */
export function speakerOf(seats: readonly Pick<SeatPublic, "id" | "name">[], event: Pick<GameEvent, "author_seat_id" | "detail">): string {
  return event.detail.voice || seatNameOf(seats, event.author_seat_id);
}

/** A character that stays silent on its turn leaves a beat in the scene, which the story shows as a stage cue. */
export function silenceCueOf(
  seats: readonly Pick<SeatPublic, "id" | "name">[],
  event: Pick<GameEvent, "kind" | "author_seat_id" | "detail">,
): string | undefined {
  if (event.kind !== "system" || event.detail.mechanics?.silence !== true) return undefined;

  return `${seatNameOf(seats, event.author_seat_id)}沉默不语。`;
}

type StateChange = NonNullable<GameEvent["detail"]["state"]>;

/** The document whose runtime value changed, else the seat holding it; shared table state has no owner. */
export function stateOwnerOf(change: Pick<StateChange, "doc_name" | "seat_name">): string | undefined {
  return change.doc_name || change.seat_name || undefined;
}

/** Who may see a private state change; the GM side reads it beside the change in the story feed. */
export function stateAudienceHint(
  event: Pick<GameEvent, "visibility" | "detail">,
  seats: readonly Pick<SeatPublic, "id" | "name" | "role">[],
): string | undefined {
  if (event.visibility.kind === "gm_only") return "仅 GM 可见";

  if (event.visibility.kind !== "seats") return undefined;

  const holder = event.detail.state?.seat_name;

  if (holder) return `仅 ${holder} 与 GM 可见`;

  const names = event.visibility.seat_ids.flatMap((id) => {
    const seat = seats.find((item) => item.id === id);

    return seat && seat.role !== "gm" ? [seat.name] : [];
  });

  return names.length > 0 ? `仅 ${names.join("、")} 与 GM 可见` : "仅 GM 可见";
}

/** Group consecutive lines by speaker. NPC changes and out-of-character remarks start new groups. */
export function continuesAuthor(previous: GameEvent | undefined, event: GameEvent): boolean {
  if (previous === undefined || previous.author_seat_id !== event.author_seat_id) return false;

  if (previous.detail.voice !== event.detail.voice) return false;

  return ["speech", "action"].includes(previous.kind) && ["speech", "action"].includes(event.kind);
}

export interface SeatChoice {
  /** An empty value represents the GM seat. */
  entity_id: string | null;
  occupant: SeatOccupant;
}

/** Default to World Interpreter hosting and a human in the first player seat. With no player seats, the human runs the game. */
export function defaultSeatChoices(seats: readonly Pick<LobbySeat, "entity_id" | "role">[]): SeatChoice[] {
  const mine = seats.find((seat) => seat.role === "player")?.entity_id ?? null;

  return [
    { entity_id: null, occupant: mine === null ? "me" : "ai" },
    ...seats.map((seat): SeatChoice => ({ entity_id: seat.entity_id, occupant: seat.entity_id === mine ? "me" : "ai" })),
  ];
}

/** Moving a player to another seat returns their previous seat to AI control. */
export function chooseOccupant(choices: readonly SeatChoice[], entityId: string | null, occupant: SeatOccupant): SeatChoice[] {
  return choices.map((choice) => {
    if (choice.entity_id === entityId) return { ...choice, occupant };

    return occupant === "me" && choice.occupant === "me" ? { ...choice, occupant: "ai" } : choice;
  });
}

export function seatPlans(choices: readonly SeatChoice[]): SeatPlan[] {
  return choices.map(({ entity_id, occupant }) => ({ entity_id, occupant }));
}
