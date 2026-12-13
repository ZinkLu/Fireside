/** Shared Story Table single-focus bottom dock shell, playback card, status strip, and player/GM composers. */
import type { CSSProperties, FocusEvent, KeyboardEvent, ReactNode } from "react";
import { Button, Icon, TextArea, TextInput } from "@fireside/ui";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

interface ProgressStyle extends CSSProperties {
  "--dock-progress": string;
}

const seatStyle = (seat?: string): SeatStyle | undefined => seat ? { "--seat": seat } : undefined;

function progressStyle(progress?: number): ProgressStyle | undefined {
  if (progress === undefined) return undefined;
  const clamped = Math.min(1, Math.max(0, progress));

  return { "--dock-progress": clamped.toFixed(4) };
}

function submitOnEnter(send: () => void) {
  return (event: KeyboardEvent) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;

    if (typeof window !== "undefined" && window.matchMedia("(pointer: coarse)").matches) return;
    event.preventDefault();
    send();
  };
}

function isTextControl(target: EventTarget | null): boolean {
  return target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement;
}

function handleComposerFocus(onFocusChange?: (focused: boolean) => void) {
  return (event: FocusEvent<HTMLFormElement>) => {
    if (!onFocusChange) return;

    if (isTextControl(event.target)) {
      onFocusChange(true);
    }
  };
}

function handleComposerBlur(onFocusChange?: (focused: boolean) => void) {
  return (event: FocusEvent<HTMLFormElement>) => {
    if (!onFocusChange) return;

    // Defer focus-exit until focus leaves the form so clicking Send/Skip never triggers a mid-click re-render.
    if (!event.currentTarget.contains(event.relatedTarget)) {
      onFocusChange(false);
    }
  };
}

export interface TableDockCardProps {
  /** Emphasize the dock card and hearth underglow when it is the viewer's turn to speak. */
  myTurn?: boolean;
  /** Emphasize the dock card and hearth underglow when a roll prompt is addressed to the viewer. */
  rollMine?: boolean;
  /** Render the ended-session strip instead of live controls and composers. */
  ended?: boolean;
  /** Highlight single-focus playback advance mode. */
  playbackMode?: boolean;
  /** Optional error alert strip anchored at the top of the dock card. */
  errorStrip?: ReactNode;
  /** Optional compact top notice strip (e.g. unread beats while typing, paused/waiting status). */
  notice?: ReactNode;
  /** Full-card clickable advance surface for unread playback or spectator idle continuation. */
  playbackCard?: ReactNode;
  rollPrompt?: ReactNode;
  composer?: ReactNode;
  /** Quiet standalone status strip when no composer, roll prompt, or advance card is active. */
  statusCard?: ReactNode;
  endedStrip?: ReactNode;
}

/** Story Table bottom dock hosting the seamless script-aligned composer or framed playback/status surfaces. */
export function TableDockCard({
  myTurn = false,
  rollMine = false,
  ended = false,
  playbackMode = false,
  errorStrip,
  notice,
  playbackCard,
  rollPrompt,
  composer,
  statusCard,
  endedStrip,
}: TableDockCardProps) {
  const hasBody = !ended && !playbackCard && Boolean(rollPrompt ?? composer);
  const seamless = !ended && !playbackCard && Boolean(composer);

  const classes = [
    "fs-dock-card",
    seamless ? "is-seamless" : undefined,
    !ended && !playbackCard && myTurn ? "is-turn" : undefined,
    !ended && !playbackCard && rollMine ? "is-roll-mine" : undefined,
    !ended && (playbackMode || Boolean(playbackCard)) ? "is-playback" : undefined,
    ended ? "is-ended" : undefined,
    hasBody ? "has-body" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <div data-testid="dock-card" className={classes}>
      {ended ? endedStrip : (
        <>
          {errorStrip}
          {playbackCard ?? (
            <>
              {notice}
              {rollPrompt ? <div className="fs-dock-card__roll">{rollPrompt}</div> : null}
              {composer ? <div className="fs-dock-card__composer">{composer}</div> : null}
              {!hasBody ? statusCard : null}
            </>
          )}
        </>
      )}
    </div>
  );
}

export interface TablePlaybackCardProps {
  /** Primary short subject label, e.g. next speaker name. */
  title?: string;
  /** Optional batch step counter like "2/5". */
  stepText?: string;
  /** Optional secondary preview text. */
  nextText?: string;
  /** Action copy on the right, defaults to the continue action. */
  actionLabel?: string;
  /** Show Space keycap hint on desktop. */
  showShortcut?: boolean;
  /** Normalized 0..1 progress rendered as a 2px top progress hairline. */
  progress?: number;
  /** Subtle warm emphasis when settled and awaiting the reader's next tap/Space. */
  ready?: boolean;
  loading?: boolean;
  disabled?: boolean;
  ariaLabel?: string;
  onAdvance: () => void;
}

/** Full-card clickable advance surface used while reading queued beats or advancing an idle spectator table. */
export function TablePlaybackCard({
  title,
  stepText,
  nextText,
  actionLabel = "继续",
  showShortcut = true,
  progress,
  ready = false,
  loading = false,
  disabled = false,
  ariaLabel,
  onAdvance,
}: TablePlaybackCardProps) {
  const classes = [
    "fs-dock-advance",
    ready ? "is-ready" : undefined,
    loading ? "is-loading" : undefined,
  ].filter(Boolean).join(" ");

  const accessibleLabel = ariaLabel ?? [actionLabel, title, stepText, nextText].filter(Boolean).join("，");

  return (
    <button
      type="button"
      data-testid="story-advance" className={classes}
      style={progressStyle(progress)}
      disabled={disabled || loading}
      aria-label={accessibleLabel}
      onClick={onAdvance}
    >
      {progress !== undefined ? (
        <span className="fs-dock-progress" aria-hidden="true">
          <span className="fs-dock-progress__fill" />
        </span>
      ) : null}
      <span className="fs-dock-advance__info">
        {title ? <span className="fs-dock-advance__title">{title}</span> : null}
        {stepText ? <span className="fs-dock-advance__step">{stepText}</span> : null}
        {nextText ? <span className="fs-dock-advance__next">{nextText}</span> : null}
      </span>
      <span className="fs-dock-advance__cta" aria-hidden="true">
        <span className="fs-dock-advance__action">{loading ? "推进中…" : actionLabel}</span>
        <Icon name="chevron" size={14} className="fs-dock-advance__arrow" />
        {showShortcut ? <kbd className="fs-kbd fs-dock-advance__kbd">Space</kbd> : null}
      </span>
    </button>
  );
}

export interface TablePlaybackNoticeProps {
  title?: string;
  stepText?: string;
  nextText?: string;
  actionLabel?: string;
  progress?: number;
  onAdvance: () => void;
}

/** Compact top-edge unread bar shown above the composer during typing protection. */
export function TablePlaybackNotice({
  title,
  stepText,
  nextText,
  actionLabel = "继续",
  progress,
  onAdvance,
}: TablePlaybackNoticeProps) {
  const accessibleLabel = [actionLabel, title, stepText, nextText].filter(Boolean).join("，");

  return (
    <button
      type="button"
      data-testid="dock-notice" className="fs-dock-notice"
      style={progressStyle(progress)}
      aria-label={accessibleLabel}
      onClick={onAdvance}
    >
      {progress !== undefined ? (
        <span className="fs-dock-progress" aria-hidden="true">
          <span className="fs-dock-progress__fill" />
        </span>
      ) : null}
      <span className="fs-dock-notice__info">
        {title ? <span className="fs-dock-notice__title">{title}</span> : null}
        {stepText ? <span className="fs-dock-notice__step">{stepText}</span> : null}
        {nextText ? <span className="fs-dock-notice__next">{nextText}</span> : null}
      </span>
      <span className="fs-dock-notice__cta" aria-hidden="true">
        <span>{actionLabel}</span>
        <Icon name="chevron" size={13} />
      </span>
    </button>
  );
}

export interface TableDockStatusProps {
  tone?: "muted" | "danger";
  message: ReactNode;
  action?: ReactNode;
  /** Render as a slim strip docked above the composer/roll card instead of a standalone card row. */
  compact?: boolean;
}

/** Quiet single-line status or error-retry strip inside the Story Table dock. */
export function TableDockStatus({
  tone = "muted",
  message,
  action,
  compact = false,
}: TableDockStatusProps) {
  const classes = [
    "fs-dock-status",
    tone === "danger" ? "fs-dock-status--danger" : undefined,
    compact ? "fs-dock-status--compact" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <div className={classes} role={tone === "danger" ? "alert" : "status"}>
      <span className="fs-dock-status__msg">{message}</span>
      {action ? <span className="fs-dock-status__action">{action}</span> : null}
    </div>
  );
}

export interface PlayerComposerBoxProps {
  speakerName: string;
  seatColor?: string;
  myTurn?: boolean;
  primary?: boolean;
  speech: string;
  action: string;
  onSpeechChange: (value: string) => void;
  onActionChange: (value: string) => void;
  onSubmit: () => void;
  /** Keep drafting available but hold Send until the seat has the floor. */
  sendDisabled?: boolean;
  /** Explains why Send is held. */
  sendTitle?: string;
  /** Optional explicit silence on the seat's turn, placed beside Send as a restrained ghost button. */
  onSkip?: () => void;
  skipLabel?: string;
  skipDisabled?: boolean;
  skipLoading?: boolean;
  skipTitle?: string;
  /** Notify parent when focus enters or leaves the composer (typing protection). */
  onFocusChange?: (focused: boolean) => void;
  loading?: boolean;
  maxLength?: number;
  error?: ReactNode;
}

/** Borderless player speech + subordinate action composer aligned with the script speaker axis. */
export function PlayerComposerBox({
  speakerName,
  seatColor,
  myTurn = false,
  primary = false,
  speech,
  action,
  onSpeechChange,
  onActionChange,
  onSubmit,
  sendDisabled = false,
  sendTitle = "发送（Enter）",
  onSkip,
  skipLabel = "沉默",
  skipDisabled = false,
  skipLoading = false,
  skipTitle = "这一轮不开口，在场的人会看到你的沉默",
  onFocusChange,
  loading = false,
  maxLength = 2000,
  error,
}: PlayerComposerBoxProps) {
  const empty = !speech.trim() && !action.trim();
  const triggerSubmit = () => { if (!empty && !loading && !sendDisabled) onSubmit(); };
  const onKeyDown = submitOnEnter(triggerSubmit);

  const handleSkipClick = () => {
    onFocusChange?.(false);
    onSkip?.();
  };

  return (
    <form
      className={`fs-composer${myTurn ? " is-turn" : ""}`}
      aria-label="发言"
      style={seatStyle(seatColor)}
      onFocus={handleComposerFocus(onFocusChange)}
      onBlur={handleComposerBlur(onFocusChange)}
      onSubmit={(event) => {
        event.preventDefault();
        triggerSubmit();

        if (typeof document !== "undefined" && !isTextControl(document.activeElement)) {
          onFocusChange?.(false);
        }
      }}
    >
      {error}
      <div className="fs-composer__box">
        <div className="fs-composer__who" aria-hidden="true">
          <span data-testid="composer-name" className="fs-composer__name">{speakerName}</span>
        </div>
        <TextArea
          data-testid="composer-speech" className="fs-composer__speech"
          aria-label={`${speakerName}说`}
          rows={1}
          value={speech}
          onChange={onSpeechChange}
          onKeyDown={onKeyDown}
          maxLength={maxLength}
          placeholder="说点什么"
        />
        <div className="fs-composer__row">
          <TextInput
            data-testid="composer-action" className="fs-composer__action"
            aria-label={`${speakerName}做`}
            value={action}
            onChange={onActionChange}
            onKeyDown={onKeyDown}
            maxLength={maxLength}
            placeholder="做点什么"
          />
          <div className="fs-composer__acts">
            {onSkip ? (
              <Button
                className="fs-composer__skip"
                variant="ghost"
                size="sm"
                disabled={skipDisabled || loading}
                loading={skipLoading}
                title={skipTitle}
                onClick={handleSkipClick}
              >
                {skipLabel}
              </Button>
            ) : null}
            <Button
              className={`fs-composer__send${empty ? " is-empty" : !primary ? " is-ready" : ""}`}
              variant={primary ? "primary" : "ghost"}
              icon
              size="sm"
              type="submit"
              aria-label="发送"
              title={sendTitle}
              disabled={empty || sendDisabled}
              loading={loading}
            >
              <Icon name="send" size={15} />
            </Button>
          </div>
        </div>
      </div>
    </form>
  );
}

export interface GmComposerBoxProps {
  text: string;
  onTextChange: (value: string) => void;
  onSubmit: () => void;
  onFocusChange?: (focused: boolean) => void;
  primary?: boolean;
  loading?: boolean;
  maxLength?: number;
  error?: ReactNode;
}

/** Borderless human GM narration composer aligned directly with the script prose column. */
export function GmComposerBox({
  text,
  onTextChange,
  onSubmit,
  onFocusChange,
  primary = false,
  loading = false,
  maxLength = 2000,
  error,
}: GmComposerBoxProps) {
  const empty = !text.trim();
  const triggerSubmit = () => { if (!empty && !loading) onSubmit(); };

  return (
    <form
      className="fs-composer fs-composer--gm"
      aria-label="GM 发言"
      onFocus={handleComposerFocus(onFocusChange)}
      onBlur={handleComposerBlur(onFocusChange)}
      onSubmit={(event) => {
        event.preventDefault();
        triggerSubmit();

        if (typeof document !== "undefined" && !isTextControl(document.activeElement)) {
          onFocusChange?.(false);
        }
      }}
    >
      {error}
      <div className="fs-composer__box">
        <div className="fs-composer__who fs-composer__who--gm" aria-hidden="true">
          <span data-testid="composer-name" className="fs-composer__name">GM</span>
        </div>
        <TextArea
          data-testid="composer-speech" className="fs-composer__speech"
          aria-label="GM 说"
          rows={1}
          value={text}
          onChange={onTextChange}
          onKeyDown={submitOnEnter(triggerSubmit)}
          maxLength={maxLength}
          placeholder="描述发生了什么，或回应玩家的行动…"
        />
        <div className="fs-composer__row fs-composer__row--end">
          <div className="fs-composer__acts">
            <Button
              className={`fs-composer__send${empty ? " is-empty" : !primary ? " is-ready" : ""}`}
              variant={primary ? "primary" : "ghost"}
              icon
              size="sm"
              type="submit"
              aria-label="发送"
              title="发送（Enter）"
              disabled={empty}
              loading={loading}
            >
              <Icon name="send" size={15} />
            </Button>
          </div>
        </div>
      </div>
    </form>
  );
}
