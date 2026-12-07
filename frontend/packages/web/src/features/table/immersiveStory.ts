import type { GameEvent } from "@fireside/api-client";

interface ReleasedBeat {
  readonly beatId: string;
  readonly event: { readonly raw: GameEvent };
}

/** Pick from released content only; queued events must never move the visual view ahead. */
export function immersiveFocus(history: readonly GameEvent[], released: readonly ReleasedBeat[]) {
  const isStory = (event: GameEvent) => ["narration", "speech", "action", "roll", "scene"].includes(event.kind);
  const beat = [...released].reverse().find((item) => isStory(item.event.raw));
  const event = beat?.event.raw ?? [...history].reverse().find(isStory);

  return { event, beatId: beat?.beatId, cursorSeq: released.at(-1)?.event.raw.seq ?? history.at(-1)?.seq ?? 0 };
}
