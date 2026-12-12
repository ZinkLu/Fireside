// Narration, dialogue, action, and scene cues. CSS supplies quotation marks and parentheses.
// The caller supplies the speaker color through --seat.
import { isString } from "@fireside/domain";
import type { CSSProperties, ReactNode } from "react";
import { hasScriptWrapper } from "./scriptText";
import { StoryMarkdown } from "./StoryMarkdown";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

const seatStyle = (seat?: string): SeatStyle | undefined => seat ? { "--seat": seat } : undefined;

export function Narration({
  children,
  who,
  rich = false,
}: {
  children?: ReactNode;
  who?: ReactNode;
  /** Render block-level children directly (e.g. StoryMarkdown mode="block") without an extra paragraph wrapper. */
  rich?: boolean;
}) {
  const body = isString(children)
    ? <StoryMarkdown text={children} mode="block" />
    : rich
      ? children
      : <p>{children}</p>;

  if (who) {
    return (
      <div data-testid="narration" className="fs-narration fs-narration--block">
        <span className="fs-narration__by">{who}</span>
        {body}
      </div>
    );
  }

  return <div data-testid="narration" className="fs-narration">{body}</div>;
}

export function Speech({
  speaker,
  children,
  note,
  seat,
  quoted,
  streaming = false,
}: {
  speaker?: ReactNode;
  children?: ReactNode;
  note?: ReactNode;
  seat?: string;
  quoted?: boolean;
  /** Keep the auto-inserted closing quotation mark hidden until streaming settles. */
  streaming?: boolean;
}) {
  const wrapped = quoted ?? (isString(children) && hasScriptWrapper(children, "speech"));
  const body = isString(children) ? <StoryMarkdown text={children} mode="inline" /> : children;

  return (
    <p data-testid="story-line" data-kind="speech" data-quoted={wrapped || undefined} className={`fs-line fs-line--speech${wrapped ? " is-quoted" : ""}${streaming ? " is-streaming" : ""}`} style={seatStyle(seat)}>
      {speaker ? <span data-testid="line-who" className="fs-line__who" title={isString(speaker) ? speaker : undefined}>{speaker}</span> : null}
      <span data-testid="line-text" className="fs-line__text">{body}</span>
      {note ? <span className="fs-line__note">{note}</span> : null}
    </p>
  );
}

export function Action({
  actor,
  children,
  seat,
  quoted,
  streaming = false,
}: {
  actor?: ReactNode;
  children?: ReactNode;
  seat?: string;
  quoted?: boolean;
  /** Keep the auto-inserted closing parenthesis hidden until streaming settles. */
  streaming?: boolean;
}) {
  const wrapped = quoted ?? (isString(children) && hasScriptWrapper(children, "action"));
  const body = isString(children) ? <StoryMarkdown text={children} mode="inline" /> : children;

  return (
    <p data-testid="story-line" data-kind="action" data-quoted={wrapped || undefined} className={`fs-line fs-line--action${wrapped ? " is-quoted" : ""}${streaming ? " is-streaming" : ""}`} style={seatStyle(seat)}>
      {actor ? <span data-testid="line-who" className="fs-line__who" title={isString(actor) ? actor : undefined}>{actor}</span> : null}
      <span data-testid="line-text" className="fs-line__text">{body}</span>
    </p>
  );
}

export function StageCue({ children }: { children?: ReactNode }) {
  return <p className="fs-cue">{children}</p>;
}

export type StoryProseKind = "narration" | "speech" | "action";

export interface StoryProseLineProps {
  kind: StoryProseKind;
  text: string;
  speaker?: ReactNode;
  seat?: string;
  /** Progressively reveal visible characters using STORY_PACE. */
  reveal?: boolean;
  /** Initial visible character count when resuming from a streamed draft. */
  from?: number;
  /** Keep the streaming cursor active while live chunks still arrive. */
  live?: boolean;
  /** Override whether auto-inserted closing wrappers stay hidden (defaults to reveal). */
  streaming?: boolean;
  onProgress?: (shown: number, total: number) => void;
  onComplete?: () => void;
}

/** Unified narration, speech, and action renderer shared by live drafts, Story Feed, and Design previews. */
export function StoryProseLine({
  kind,
  text,
  speaker,
  seat,
  reveal = false,
  from,
  live = false,
  streaming = reveal,
  onProgress,
  onComplete,
}: StoryProseLineProps) {
  if (kind === "narration") {
    return reveal ? (
      <Narration rich>
        <StoryMarkdown text={text} mode="block" reveal from={from} live={live} onProgress={onProgress} onComplete={onComplete} />
      </Narration>
    ) : (
      <Narration>{text}</Narration>
    );
  }

  const wrapped = hasScriptWrapper(text, kind);

  const content = reveal
    ? <StoryMarkdown text={text} mode="inline" reveal from={from} live={live} onProgress={onProgress} onComplete={onComplete} />
    : text;

  if (kind === "action") {
    return (
      <Action actor={speaker} seat={seat} quoted={wrapped} streaming={streaming}>
        {content}
      </Action>
    );
  }

  return (
    <Speech speaker={speaker} seat={seat} quoted={wrapped} streaming={streaming}>
      {content}
    </Speech>
  );
}
