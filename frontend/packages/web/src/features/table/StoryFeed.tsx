import type { GameDraft, GameEvent, ImageView, SeatPublic } from "@fireside/api-client";
import { continuesAuthor, isJsonValue, isString, seatNameOf, speakerOf } from "@fireside/domain";
import {
  CalcCue,
  ClueCue,
  DraftLine,
  RollCard,
  SceneCue,
  StageCue,
  StateChangeChip,
  StateChangeCluster,
  StoryFeedItem,
  StoryProseLine,
  type DraftField,
} from "@fireside/ui";
import { memo, useState, type ReactNode } from "react";
import { bodyImageSrcSet, mediaImageUrl, tableImageOf } from "../../shared/api/mediaImage";
import { SeatAvatar } from "./CastList";
import { seatColorOf } from "./seatColor";
import { sceneHeadingOf, storyEventAnchorId } from "./tableIndex";
import { eventDocId } from "./tableVisuals";

interface LineProps {
  event: GameEvent;
  hidden?: boolean;
  previous?: GameEvent;
  seats: readonly SeatPublic[];
  /** Whether this beat is the last paragraph of its event (story attachments render after it). */
  lastPart?: boolean;
  /** Projected table images keyed by document ID (speaker faces, roll avatars, story attachments). */
  images?: Readonly<Record<string, ImageView>>;
  /** Override rendered text for a single paragraph beat of a multi-paragraph event. */
  textOverride?: string;
  /** Explicit DOM anchor id; pass null on continuation beats to avoid duplicate IDs. */
  anchorId?: string | null;
  /** Continuation beat within the same event (suppresses repeated speaker margin label). */
  continuation?: boolean;
  /** Stream this line progressively using STORY_PACE. */
  reveal?: boolean;
  /** Initial visible character count when resuming from a streamed DraftLine. */
  from?: number;
  onRevealComplete?: () => void;
  stagingRoll?: boolean;
  landedRoll?: boolean;
  canInspectPrivate?: boolean;
  highlighted?: boolean;
}

function privateStateHint(event: GameEvent, seats: readonly SeatPublic[], canInspectPrivate: boolean): string | undefined {
  if (!canInspectPrivate || event.visibility.kind !== "seats") return undefined;

  const ownerName = event.detail.state?.seat_name;

  if (ownerName) return `仅 ${ownerName} 与 GM 可见`;

  const names = event.visibility.seat_ids
    .map((id) => seats.find((seat) => seat.id === id))
    .filter((seat): seat is SeatPublic => Boolean(seat && seat.role !== "gm"))
    .map((seat) => seat.name);

  return names.length > 0 ? `仅 ${names.join("、")} 与 GM 可见` : "仅 GM 可见";
}

const NO_IMAGES: Readonly<Record<string, ImageView>> = {};

function SpeakerCue({ name, image, role, seat }: { name: string; image: ImageView | null; role: SeatPublic["role"]; seat?: string }) {
  return (
    <span className="fs-speaker-cue">
      <SeatAvatar
        seat={{ name, role }}
        image={image}
        color={seat}
        size="sm"
        circle
        loading="lazy"
        className="fs-speaker-cue__face"
      />
      <span className="fs-speaker-cue__name">{name}</span>
    </span>
  );
}

function StoryAttachment({ image, alt }: { image: ImageView; alt: string }) {
  const [failedKey, setFailedKey] = useState<string | null>(null);

  if (failedKey === image.key) return null;

  return (
    <figure className="fs-story-attachment">
      <img
        src={mediaImageUrl(image.key, "medium")}
        srcSet={bodyImageSrcSet(image)}
        sizes="(max-width: 760px) 100vw, 680px"
        alt={alt}
        width={image.width}
        height={image.height}
        loading="lazy"
        decoding="async"
        onError={() => { setFailedKey(image.key); }}
      />
    </figure>
  );
}

function renderCalcOrSystem(event: GameEvent): ReactNode {
  const mechanics = event.detail.mechanics;

  if (isString(mechanics?.controller_changed) || mechanics?.requested_roll) return null;

  if (mechanics?.screen_roll) return <StageCue>GM 在帷幕后掷了骰。</StageCue>;

  if (event.kind === "system") return null;

  if (!isString(mechanics?.code)) return <StageCue>{event.text}</StageCue>;

  return (
    <CalcCue
      reason={isString(mechanics.reason) ? mechanics.reason : undefined}
      code={mechanics.code}
      result={isJsonValue(mechanics.result) ? mechanics.result : undefined}
      gmOnly={event.visibility.kind === "gm_only"}
    />
  );
}

function renderEventBody(
  event: GameEvent,
  previous: GameEvent | undefined,
  seats: readonly SeatPublic[],
  text: string,
  continuation: boolean,
  reveal: boolean,
  from: number | undefined,
  onRevealComplete: (() => void) | undefined,
  stagingRoll: boolean | undefined,
  landedRoll: boolean | undefined,
  canInspectPrivate: boolean,
  images: Readonly<Record<string, ImageView>>,
  lastPart: boolean,
): ReactNode {
  const seat = seatColorOf(seats, event.author_seat_id);
  const authorSeat = seats.find((item) => item.id === event.author_seat_id);
  const image = tableImageOf(images, eventDocId(event, seats));
  const role: SeatPublic["role"] = event.detail.voice ? "npc" : (authorSeat?.role ?? "player");
  const speakerName = continuation || continuesAuthor(previous, event) ? undefined : speakerOf(seats, event);
  const speaker = speakerName ? <SpeakerCue name={speakerName} image={image} role={role} seat={seat} /> : undefined;
  const storyImage = event.kind === "narration" && lastPart ? tableImageOf(images, event.detail.image) : null;

  switch (event.kind) {
    case "narration":
      return storyImage ? (
        <div className="fs-narration-illustrated">
          <StoryProseLine kind="narration" text={text} seat={seat} reveal={reveal} from={from} onComplete={onRevealComplete} />
          <StoryAttachment image={storyImage} alt={event.text} />
        </div>
      ) : (
        <StoryProseLine kind="narration" text={text} seat={seat} reveal={reveal} from={from} onComplete={onRevealComplete} />
      );
    case "speech":
    case "action":
      return (
        <StoryProseLine
          kind={event.kind}
          text={text}
          speaker={speaker}
          seat={seat}
          reveal={reveal}
          from={from}
          onComplete={onRevealComplete}
        />
      );
    case "roll":
      return event.detail.roll
        ? (
          <RollCard
            roll={event.detail.roll}
            actor={event.detail.roll.actor || seatNameOf(seats, event.author_seat_id)}
            avatar={(
              <SeatAvatar
                seat={{ name: event.detail.roll.actor || seatNameOf(seats, event.author_seat_id), role: "player" }}
                image={image}
                color={seat}
                size="lg"
                circle
                loading="lazy"
                className="fs-roll__avatar"
              />
            )}
            staging={stagingRoll}
            landed={landedRoll}
          />
        )
        : <StageCue>{event.text}</StageCue>;
    case "scene": {
      const { title, meta } = sceneHeadingOf(event);

      if (!title && !meta) return null;

      return <SceneCue title={title || undefined} meta={meta || undefined} />;
    }

    case "reveal": {
      // Only clues laid on the table reach the story channel; private ones stay in the recipients' notebooks.
      const clueImage = tableImageOf(images, event.detail.image) ?? tableImageOf(images, event.detail.doc);

      return (
        <ClueCue
          title={event.detail.knowledge_title ?? undefined}
          text={text}
          media={clueImage ? <StoryAttachment image={clueImage} alt={event.detail.knowledge_title ?? event.text} /> : undefined}
        />
      );
    }

    case "state": {
      const change = event.detail.state;

      if (!change) return <StageCue>{event.text}</StageCue>;

      return (
        <StateChangeChip
          owner={change.seat_name || undefined}
          label={change.key}
          previous={isJsonValue(change.previous) ? change.previous : null}
          value={isJsonValue(change.value) ? change.value : null}
          privateHint={privateStateHint(event, seats, canInspectPrivate)}
        />
      );
    }

    default:
      return renderCalcOrSystem(event);
  }
}

export const EventLine = memo(function EventLine({
  event,
  hidden,
  previous,
  seats,
  textOverride,
  anchorId,
  continuation = false,
  reveal = false,
  from,
  onRevealComplete,
  stagingRoll,
  landedRoll,
  canInspectPrivate = false,
  highlighted,
  images = NO_IMAGES,
  lastPart = true,
}: LineProps) {
  const text = textOverride ?? event.text;

  const body = renderEventBody(
    event,
    previous,
    seats,
    text,
    continuation,
    reveal,
    from,
    onRevealComplete,
    stagingRoll,
    landedRoll,
    canInspectPrivate,
    images,
    lastPart,
  );

  if (body === null || body === undefined) return null;

  const resolvedAnchor = anchorId === undefined ? storyEventAnchorId(event.id) : (anchorId ?? undefined);

  return (
    <StoryFeedItem id={resolvedAnchor} seq={event.seq} hidden={hidden} continuation={continuation} highlighted={highlighted}>
      {body}
    </StoryFeedItem>
  );
});

export const StateRunLine = memo(function StateRunLine({
  events,
  seats,
  canInspectPrivate,
  highlightedEventId,
  hidden,
}: {
  events: readonly GameEvent[];
  seats: readonly SeatPublic[];
  canInspectPrivate: boolean;
  highlightedEventId: string | null;
  hidden?: boolean;
}) {
  return (
    <div hidden={hidden} data-story-seq={events.at(-1)?.seq}>
      <StateChangeCluster>
        {events.map((event) => {
          const change = event.detail.state;

          if (!change) return null;

          return (
            <StateChangeChip
              key={event.id}
              id={storyEventAnchorId(event.id)}
              owner={change.seat_name || undefined}
              label={change.key}
              previous={isJsonValue(change.previous) ? change.previous : null}
              value={isJsonValue(change.value) ? change.value : null}
              privateHint={privateStateHint(event, seats, canInspectPrivate)}
              highlighted={highlightedEventId === event.id}
            />
          );
        })}
      </StateChangeCluster>
    </div>
  );
});

function draftFieldOf(raw: string): DraftField {
  if (raw === "narration" || raw === "action") return raw;

  return "speech";
}

export function GameDraftLine({
  draft,
  seats,
  images = NO_IMAGES,
  onProgress,
}: {
  draft: GameDraft;
  seats: readonly SeatPublic[];
  images?: Readonly<Record<string, ImageView>>;
  onProgress?: (shown: number) => void;
}) {
  const seatEntry = seats.find((item) => item.id === draft.seat_id);
  const name = seatNameOf(seats, draft.seat_id);
  const seatColor = seatColorOf(seats, draft.seat_id);
  const image = tableImageOf(images, seatEntry?.entity_id);
  const speaker = <SpeakerCue name={name} image={image} role={seatEntry?.role ?? "player"} seat={seatColor} />;

  return (
    <DraftLine
      field={draftFieldOf(draft.field)}
      text={draft.text}
      speaker={speaker}
      seatColor={seatColor}
      live
      onProgress={onProgress}
    />
  );
}
