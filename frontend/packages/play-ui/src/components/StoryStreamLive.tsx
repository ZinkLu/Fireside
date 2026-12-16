/** Live Story Table stream indicators: streaming draft line and quill waiting cue. */
import type { ReactNode } from "react";
import { Icon } from "@fireside/ui";
import { StoryProseLine, type StoryProseKind } from "./Script";

export type DraftField = StoryProseKind;

export interface DraftLineProps {
  field: DraftField;
  text: string;
  speaker: ReactNode;
  seatColor?: string;
  /** Keep the streaming cursor active after catching up while the model writes. */
  live?: boolean;
  onProgress?: (shown: number) => void;
}

/** Live streaming draft block rendered seamlessly in final script typography before an event commits. */
export function DraftLine({
  field,
  text,
  speaker,
  seatColor,
  live = true,
  onProgress,
}: DraftLineProps) {
  return (
    <div className="fs-draft-line" data-drafting="true" aria-live="polite">
      <StoryProseLine
        kind={field}
        text={text}
        speaker={field === "narration" ? undefined : speaker}
        seat={seatColor}
        reveal
        live={live}
        streaming={live}
        onProgress={onProgress}
      />
    </div>
  );
}

export interface ThinkingCueProps {
  /** Character name currently generating; ignored when gm is true (the Narrator is generating). */
  name?: string;
  /** Whether the World Interpreter's Narrator is generating on the host seat. */
  gm?: boolean;
  /** Optional explicit status text override. */
  label?: string;
  /** Feed variant renders the quill writing cue in the story stream; inline fits compact cast rows. */
  variant?: "feed" | "inline";
}

/** Unified writing/waiting cue shown while an AI seat or the Narrator prepares its next beat. */
export function ThinkingCue({
  name = "",
  gm = false,
  label,
  variant = "feed",
}: ThinkingCueProps) {
  if (variant === "inline") {
    const text = label ?? (gm ? "正在铺陈" : "正在落笔");

    return (
      <span className="fs-thinking fs-thinking--compact" role="status" title={text} aria-label={text}>
        <Icon name="quill" size={12} className="fs-thinking__quill" />
        <span data-testid="thinking-dots" className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span>
      </span>
    );
  }

  const text = label ?? (gm ? "旁白正在铺陈" : `${name}正在落笔`);

  return (
    <p className="fs-thinking fs-thinking--line" role="status">
      <span className="fs-thinking__pen" aria-hidden="true">
        <Icon name="quill" size={18} className="fs-thinking__quill" />
        <span data-testid="thinking-rule" className="fs-thinking__rule" />
      </span>
      <span>{text}</span>
      <span data-testid="thinking-dots" className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span>
    </p>
  );
}
