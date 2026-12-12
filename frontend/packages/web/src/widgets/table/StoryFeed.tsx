import type { GameDraft, GameEvent, ImageView, SeatPublic } from "@fireside/api-client";
import { continuesAuthor, isJsonValue, isString, seatNameOf, silenceCueOf, speakerOf, stateAudienceHint, stateOwnerOf } from "@fireside/domain";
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
} from "@fireside/play-ui";
import { memo, useState, type ReactNode } from "react";
import { bodyImageSrcSet, mediaImageUrl, tableImageOf } from "@/entities/media";
import { SeatAvatar, seatColorOf } from "@/features/cast";
import { sceneHeadingOf, storyEventAnchorId } from "./tableIndex";
import { clueImageAlt, clueImageOf, draftDocId, eventDocId } from "./tableVisuals";

interface LineProps {
  event: GameEvent;
  hidden?: boolean;
  /** The focused line of the immersive view. */
  current?: boolean;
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

/** Only the GM side reads who else can see a private change; seats see only their own. */
function privateStateHint(event: GameEvent, seats: readonly SeatPublic[], canInspectPrivate: boolean): string | undefined {
  return canInspectPrivate ? stateAudienceHint(event, seats) : undefined;
}

const NO_IMAGES: Readonly<Record<string, ImageView>> = {};

function SpeakerCue({ name, image, role, seat }: { name: string; image: ImageView | null; role: SeatPublic["role"]; seat?: string }) {
  return (
    <span data-testid="speaker-cue" className="fs-speaker-cue">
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
    <figure data-testid="story-attachment" className="fs-story-attachment">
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

function renderCalcOrSystem(event: GameEvent, seats: readonly SeatPublic[]): ReactNode {
  const mechanics = event.detail.mechanics;

  if (isString(mechanics?.controller_changed) || mechanics?.requested_roll) return null;

  if (mechanics?.screen_roll) return <StageCue>GM 在帷幕后掷了骰。</StageCue>;

  // A silence is the character's own restrained beat: a stage cue, never a line of dialogue.
  const silence = silenceCueOf(seats, event);

  if (silence) return <StageCue>{silence}</StageCue>;

  if (event.kind === "system") return null;

  if (!isString(mechanics?.code)) return <StageCue>{event.text}</StageCue>;

  return (
    <CalcCue
      reason={isString(mechanics.reason) ? mechanics.reason : undefined}
      code={mechanics.code}
      result={isJsonValue(mechanics.result) ? mechanics.result : undefined}
      committedEdits={isJsonValue(mechanics.committed_edits) && Array.isArray(mechanics.committed_edits) ? mechanics.committed_edits : undefined}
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
        <div data-testid="narration-illustrated" className="fs-narration-illustrated">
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
      const clueImage = clueImageOf(images, event.detail);

      return (
        <ClueCue
          title={event.detail.knowledge_title ?? undefined}
          text={text}
          media={clueImage ? <StoryAttachment image={clueImage} alt={clueImageAlt(event.detail)} /> : undefined}
        />
      );
    }

    case "state": {
      const change = event.detail.state;

      if (!change) return <StageCue>{event.text}</StageCue>;

      return (
        <StateChangeChip
          owner={stateOwnerOf(change)}
          label={change.key}
          previous={isJsonValue(change.previous) ? change.previous : null}
          value={isJsonValue(change.value) ? change.value : null}
          privateHint={privateStateHint(event, seats, canInspectPrivate)}
        />
      );
    }

    default:
      return renderCalcOrSystem(event, seats);
  }
}

export const EventLine = memo(function EventLine({
  event,
  hidden,
  current,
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
    <StoryFeedItem id={resolvedAnchor} seq={event.seq} hidden={hidden} continuation={continuation} highlighted={highlighted} current={current}>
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
              owner={stateOwnerOf(change)}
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
  // A figure the GM voices speaks under its own name and portrait, as its committed line will.
  const name = draft.voice ?? seatNameOf(seats, draft.seat_id);
  const role: SeatPublic["role"] = draft.voice ? "npc" : (seatEntry?.role ?? "player");
  const seatColor = seatColorOf(seats, draft.seat_id);
  const image = tableImageOf(images, draftDocId(draft, seats));
  const speaker = <SpeakerCue name={name} image={image} role={role} seat={seatColor} />;

  return (
    <DraftLine
      field={draft.field}
      text={draft.text}
      speaker={speaker}
      seatColor={seatColor}
      live
      onProgress={onProgress}
    />
  );
}
