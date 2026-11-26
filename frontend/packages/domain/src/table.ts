/** Table event merging, seat labels, and session setup. */
import type { GameEvent, GamePace, KnowledgeEntry, LobbySeat, SeatOccupant, SeatPlan, SeatPublic, SeatRole } from "@fireside/api-client";

export const seatRoleLabels: Readonly<Record<SeatRole, string>> = { gm: "GM", player: "玩家", npc: "NPC" };
export const paceLabels: Readonly<Record<GamePace, string>> = { free: "自由发言", turns: "轮流发言", paused: "已暂停" };
export const knowledgeSourceLabels: Readonly<Record<KnowledgeEntry["source"], string>> = { self: "本人所知", revealed: "GM 透露" };
export const occupantLabels: Readonly<Record<SeatOccupant, string>> = { ai: "AI", me: "我", open: "留给朋友" };

/** Events displayed in private threads. */
export function isPrivateEvent(event: Pick<GameEvent, "kind">): boolean {
  return event.kind === "whisper" || event.kind === "reveal";
}

/** Merge by sequence number. Live frames and refetches can overlap or arrive out of order. */
export function mergeEvents(current: readonly GameEvent[], incoming: readonly GameEvent[]): GameEvent[] {
  const bySeq = new Map(current.map((event) => [event.seq, event]));

  for (const event of incoming) bySeq.set(event.seq, event);

  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

/** Count members in the current scene, independently of which seats the viewer may inspect. */
export function presentSeatCount(seats: readonly Pick<SeatPublic, "role" | "scene_group">[], sceneGroup: string | null): number {
  return seats.filter(seat => seat.role === "gm" || seat.scene_group === sceneGroup).length;
}

/** Use a generic speaker label for NPCs who have not been introduced. */
export function seatNameOf(seats: readonly Pick<SeatPublic, "id" | "name">[], seatId: string | null | undefined): string {
  return seats.find((seat) => seat.id === seatId)?.name ?? "有人";
}

/** Use the first character of the name when no portrait is available. */
export function seatInitial(name: string): string {
  return Array.from(name.trim())[0] ?? "?";
}

/** Credit an NPC portrayal to the character and other contributions to the seat. */
export function speakerOf(seats: readonly Pick<SeatPublic, "id" | "name">[], event: Pick<GameEvent, "author_seat_id" | "detail">): string {
  return event.detail.voice || seatNameOf(seats, event.author_seat_id);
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

/** Default to an AI GM and a human in the first player seat. With no player seats, the human runs the game. */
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
