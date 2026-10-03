import type { Event, ScreenBlock, ScreenView } from "@fireside/api-client";

export interface EventFilters {
  search: string;
  kind: string;
  author: string;
  actId: string;
}

export interface ChronicleEntry {
  event: Event;
  block: ScreenBlock;
}

export function eventAuthorKey(event: Event): string {
  return "seat_id" in event.author ? event.author.seat_id : `role:${event.author.role}`;
}

/** Only derive entries from the server-filtered screen, never the author timeline. */
export function chronicleEntries(screen: ScreenView): ChronicleEntry[] {
  return screen.acts.flatMap((block) => [...block.events]
    .sort((a, b) => a.seq - b.seq)
    .map((event) => ({ event, block })));
}

export function filterChronicle(
  entries: ChronicleEntry[],
  filters: EventFilters,
  authorName: (event: Event) => string,
): ChronicleEntry[] {
  const query = filters.search.trim().toLocaleLowerCase();
  return entries.filter(({ event, block }) => {
    if (filters.kind && event.kind !== filters.kind) return false;
    if (filters.author && eventAuthorKey(event) !== filters.author) return false;
    if (filters.actId && block.act.id !== filters.actId) return false;
    if (!query) return true;
    return [event.content.text, authorName(event), block.act.title, block.act.scene?.time, block.act.scene?.place]
      .some((value) => value?.toLocaleLowerCase().includes(query));
  });
}

/** A stale selection must never retain an event from a previous view or branch. */
export function selectedChronicleEntry(entries: ChronicleEntry[], eventId: string | null | undefined): ChronicleEntry | undefined {
  return entries.find(({ event }) => event.id === eventId) ?? entries[0];
}

export function sceneLabel(block: ScreenBlock): string {
  const scene = block.act.scene;
  return [scene?.time, scene?.place, scene?.setting === "int" ? "室内" : scene?.setting === "ext" ? "室外" : scene?.setting]
    .filter(Boolean).join(" · ");
}
