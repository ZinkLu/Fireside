import type { GameEvent, SeatPublic } from "@fireside/api-client";
import { sceneHeadingOf, splitSceneText, type SceneHeadingParts } from "@fireside/domain/table";
import { rollVerdictOf, type RollVerdict, type RollVerdictOutcome } from "@fireside/play-ui/roll-model";

export type RollVerdictKind = RollVerdictOutcome;

export { rollVerdictOf, sceneHeadingOf, splitSceneText, type RollVerdict, type SceneHeadingParts };

export interface SceneChapter {
  id: string;
  eventId: string;
  seq: number;
  index: number;
  title: string;
  meta: string;
  current: boolean;
}

export interface KeyRollItem {
  id: string;
  eventId: string;
  seq: number;
  actor: string;
  reason: string;
  formula: string;
  value: number;
  outcome: RollVerdictKind;
  verdictLabel: string | null;
  secret: boolean;
}

/** Extract navigable scene chapters from the visible story stream. */
export function extractSceneChapters(events: readonly GameEvent[], fallbackTitle: string): SceneChapter[] {
  const chapters: SceneChapter[] = [];
  let firstStory: GameEvent | null = null;
  let seenScene = false;

  for (const event of events) {
    if (event.kind === "scene") {
      const { title, meta } = sceneHeadingOf(event);

      if (!title && !meta) continue;

      if (!seenScene && firstStory) {
        chapters.push({
          id: `open:${firstStory.id}`,
          eventId: firstStory.id,
          seq: firstStory.seq,
          index: chapters.length + 1,
          title: "开场",
          meta: "",
          current: false,
        });
      }

      seenScene = true;

      chapters.push({
        id: event.id,
        eventId: event.id,
        seq: event.seq,
        index: chapters.length + 1,
        title: title || `第 ${String(chapters.length + 1)} 幕`,
        meta,
        current: false,
      });
    } else if (!seenScene && !firstStory && (event.kind === "narration" || event.kind === "speech" || event.kind === "action" || event.kind === "roll")) {
      firstStory = event;
    }
  }

  if (chapters.length === 0 && firstStory) {
    chapters.push({
      id: `open:${firstStory.id}`,
      eventId: firstStory.id,
      seq: firstStory.seq,
      index: 1,
      title: fallbackTitle.trim() || "开场",
      meta: "",
      current: true,
    });

    return chapters;
  }

  const last = chapters.at(-1);

  if (last) last.current = true;

  return chapters;
}

/** Extract all visible rolls for quick jump navigation in the ended-game index. */
export function extractKeyRolls(
  events: readonly GameEvent[],
  seats: readonly Pick<SeatPublic, "id" | "name">[],
): KeyRollItem[] {
  const seatNames = new Map(seats.map((seat) => [seat.id, seat.name]));
  const items: KeyRollItem[] = [];

  for (const event of events) {
    if (event.kind !== "roll" || !event.detail.roll) continue;

    const roll = event.detail.roll;
    const verdict = rollVerdictOf(roll);
    const seatName = event.author_seat_id ? seatNames.get(event.author_seat_id) : undefined;
    const actor = roll.actor.trim() || (seatName ?? "有人");

    items.push({
      id: event.id,
      eventId: event.id,
      seq: event.seq,
      actor,
      reason: roll.reason.trim(),
      formula: roll.formula,
      value: roll.value,
      outcome: verdict.outcome,
      verdictLabel: verdict.label,
      secret: roll.secret,
    });
  }

  return items;
}

/** Return the stable DOM anchor id for an entry inside the story stream. */
export function storyEventAnchorId(eventId: string): string {
  return `story-evt-${eventId}`;
}
