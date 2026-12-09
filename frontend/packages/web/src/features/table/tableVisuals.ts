import type { GameDetail, GameDraft, GameEvent, ImageView, ModuleBook, ModuleBookEntry, SeatPublic, TreeNode } from "@fireside/api-client";
import { extractBodyImages } from "@fireside/domain/bodyImages";

export interface ActiveSpeaker {
  docId: string;
  name: string;
  image: ImageView;
  color?: string;
}

export interface BookDocOption {
  value: string;
  label: string;
  hasImage: boolean;
}

export interface DocImageChoice {
  /** Selector sent to the server: "" (doc avatar), "1", "2", etc. Never an asset ID. */
  value: string;
  label: string;
  /** Asset ID used locally by the GM UI to look up the preview thumbnail in `book.images`. */
  assetId: string | null;
}

function lookupImage(
  images: Readonly<Record<string, ImageView>> | undefined,
  docId: string | null | undefined,
): ImageView | null {
  if (!images || !docId) return null;

  return images[docId] ?? null;
}

function seatLabel(seats: readonly Pick<SeatPublic, "id" | "name">[], seatId: string | null | undefined): string {
  return seats.find((seat) => seat.id === seatId)?.name ?? "有人";
}

function seatColor(seats: readonly Pick<SeatPublic, "id" | "role">[], seatId: string | null | undefined): string | undefined {
  if (!seatId) return undefined;
  const idx = seats.filter((seat) => seat.role !== "gm").findIndex((seat) => seat.id === seatId);

  return idx >= 0 ? `var(--seat-${String((idx % 8) + 1)})` : undefined;
}

function folderPath(nodes: ReadonlyMap<string, TreeNode>, id: string): string {
  const parts: string[] = [];
  let parent = nodes.get(id)?.parent_id ?? null;

  while (parent) {
    const folder = nodes.get(parent);

    if (folder?.kind !== "folder") break;
    parts.unshift(folder.name);
    parent = folder.parent_id ?? null;
  }

  return parts.join(" / ");
}

/** Resolve the frozen module document ID associated with a story event. */
export function eventDocId(
  event: Pick<GameEvent, "author_seat_id" | "detail">,
  seats: readonly Pick<SeatPublic, "id" | "entity_id">[],
): string | null {
  if (event.detail.doc) return event.detail.doc;

  if (!event.author_seat_id) return null;

  return seats.find((seat) => seat.id === event.author_seat_id)?.entity_id ?? null;
}

/** The document behind a live draft's speaker: the module character a voiced figure is, else the seat's own. */
export function draftDocId(
  draft: Pick<GameDraft, "seat_id" | "voice" | "doc">,
  seats: readonly Pick<SeatPublic, "id" | "entity_id">[],
): string | null {
  if (draft.voice) return draft.doc ?? null;

  return seats.find((seat) => seat.id === draft.seat_id)?.entity_id ?? null;
}

/** A clue's picture wherever it is read: the image chosen from its document, else that document's own art. */
export function clueImageOf(
  images: Readonly<Record<string, ImageView>> | undefined,
  detail: Pick<GameEvent["detail"], "image" | "doc">,
): ImageView | null {
  return lookupImage(images, detail.image) ?? lookupImage(images, detail.doc);
}

/** Alternative text for a clue's picture. */
export function clueImageAlt(detail: Pick<GameEvent["detail"], "knowledge_title">): string {
  const title = detail.knowledge_title?.trim() ?? "";

  return title || "线索附图";
}

/**
 * Resolve the scene background image for the current view or a playback cursor sequence.
 *
 * When cursorSeq is omitted (live table), follows game.scene_place (which the server zeroes for away viewers).
 * When cursorSeq is supplied (playback cursor, #68), follows the latest visible scene event at or before cursorSeq.
 */
export function sceneImageAt(
  game: Pick<GameDetail, "scene_place" | "scene_image" | "images">,
  events: readonly GameEvent[],
  cursorSeq?: number,
): ImageView | null {
  if (cursorSeq === undefined) {
    return lookupImage(game.images, game.scene_image) ?? lookupImage(game.images, game.scene_place);
  }

  for (let i = events.length - 1; i >= 0; i -= 1) {
    const event = events[i];

    if (event.seq <= cursorSeq && event.kind === "scene") {
      return lookupImage(game.images, event.detail.image) ?? lookupImage(game.images, event.detail.doc);
    }
  }

  return null;
}

/**
 * Resolve the active speaker's standing portrait for the live table or a playback cursor sequence.
 *
 * Resets on scene changes and clears whenever the latest speaker has no projected image so stale portraits never linger.
 */
export function activeSpeakerAt(
  game: Pick<GameDetail, "seats" | "images">,
  events: readonly GameEvent[],
  drafts: readonly GameDraft[] = [],
  cursorSeq?: number,
): ActiveSpeaker | null {
  if (cursorSeq === undefined) {
    const liveDraft = drafts.find((draft) => draft.field !== "narration");

    if (liveDraft) {
      const docId = draftDocId(liveDraft, game.seats);
      const image = lookupImage(game.images, docId);

      if (docId && image) {
        return {
          docId,
          name: liveDraft.voice ?? seatLabel(game.seats, liveDraft.seat_id),
          image,
          color: seatColor(game.seats, liveDraft.seat_id),
        };
      }

      return null;
    }
  }

  for (let i = events.length - 1; i >= 0; i -= 1) {
    const event = events[i];

    if (cursorSeq !== undefined && event.seq > cursorSeq) continue;

    if (event.kind === "scene") return null;

    if (event.kind === "speech" || event.kind === "action" || event.kind === "roll") {
      const docId = eventDocId(event, game.seats);
      const image = lookupImage(game.images, docId);

      if (!docId || !image) return null;
      const actor = event.detail.roll?.actor.trim() ?? "";

      const name = event.kind === "roll"
        ? (actor.length > 0 ? actor : seatLabel(game.seats, event.author_seat_id))
        : (event.detail.voice || seatLabel(game.seats, event.author_seat_id));

      return {
        docId,
        name,
        image,
        color: seatColor(game.seats, event.author_seat_id),
      };
    }
  }

  return null;
}

/** Build ordered GM picker options from the frozen module book, marking documents that have artwork. */
export function bookDocumentOptions(book: ModuleBook | undefined): BookDocOption[] {
  if (!book) return [];
  const entries = new Map(book.entries.map((entry) => [entry.id, entry]));
  const nodes = new Map(book.file_tree.map((node) => [node.id, node]));

  const ordered = new Set([
    ...book.file_tree.filter((node) => node.kind === "file").map((node) => node.id),
    ...entries.keys(),
  ]);

  return Array.from(ordered).flatMap((id) => {
    const entry = entries.get(id);

    if (!entry) return [];
    const path = [folderPath(nodes, id), entry.name].filter(Boolean).join(" / ");
    const hasImage = entry.has_image;

    return [{ value: entry.id, label: hasImage ? `${path} · 附图` : path, hasImage }];
  });
}

/** Build ordered GM image selector choices for one frozen document (avatar + numbered body images). */
export function documentImageChoices(
  entry: Pick<ModuleBookEntry, "body_markdown" | "has_avatar"> | undefined,
): DocImageChoice[] {
  if (!entry) return [];
  const choices: DocImageChoice[] = [];

  if (entry.has_avatar) {
    choices.push({ value: "", label: "文档主图（默认）", assetId: null });
  }

  for (const [index, img] of extractBodyImages(entry.body_markdown).entries()) {
    const num = String(index + 1);
    const caption = img.alt.trim();

    choices.push({
      value: num,
      label: caption ? `#${num} ${caption}` : `#${num} 正文附图`,
      assetId: img.assetId,
    });
  }

  return choices;
}

/** Map a currently active `scene_image` asset ID back to its 1-based selector inside `entry`. */
export function activeBodyImageSelector(
  entry: Pick<ModuleBookEntry, "body_markdown"> | undefined,
  assetId: string | null | undefined,
): string {
  if (!entry || !assetId) return "";
  const idx = extractBodyImages(entry.body_markdown).findIndex((img) => img.assetId === assetId);

  return idx >= 0 ? String(idx + 1) : "";
}
