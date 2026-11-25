import { useState, type CSSProperties, type ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export interface CharacterSelectProps {
  /** Compact room header rendered above the stage. */
  header?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** Single-viewport container for the pre-game champion-select room. */
export function CharacterSelect({ header, children, className }: CharacterSelectProps) {
  return (
    <main className={className ? `fs-pick-page ${className}` : "fs-pick-page"}>
      {header ? <div className="fs-pick-page__head fs-motion-fade">{header}</div> : null}
      <div className="fs-pick-page__stage fs-motion-dramatic">{children}</div>
    </main>
  );
}

export interface CharacterSelectHeaderProps {
  /** Back navigation link or button on the far left. */
  back?: ReactNode;
  title: ReactNode;
  /** Optional subtle badge beside the title (for example a custom room name). */
  badge?: ReactNode;
  /** Uniform-size utility actions aligned to the right. */
  actions?: ReactNode;
  className?: string;
}

/** Minimal single-row room header above the character hero. */
export function CharacterSelectHeader({ back, title, badge, actions, className }: CharacterSelectHeaderProps) {
  return (
    <header className={className ? `fs-pick-head ${className}` : "fs-pick-head"}>
      <div className="fs-pick-head__lead">
        {back ? <span className="fs-pick-head__back-slot">{back}</span> : null}
        {back ? <span className="fs-pick-head__sep" aria-hidden="true" /> : null}
        <h1>{title}</h1>
        {badge}
      </div>
      {actions ? <div className="fs-pick-head__actions">{actions}</div> : null}
    </header>
  );
}

export interface CharacterSelectStageProps {
  /** Signature seat color forwarded for mobile full-bleed framing. */
  seatColor?: string;
  /** Highlight border when the showcased seat is claimed by the player. */
  picked?: boolean;
  /** Play a one-shot lock-in bloom pulse on the stage frame. */
  bloom?: boolean;
  children: ReactNode;
  className?: string;
}

/** Pairs CharacterSpotlight and LaunchBar so the launch dock can float over the portrait on small screens. */
export function CharacterSelectStage({
  seatColor,
  picked = false,
  bloom = false,
  children,
  className,
}: CharacterSelectStageProps) {
  const classes = [
    "fs-pick-stage",
    picked ? "is-picked" : undefined,
    bloom ? "is-bloom" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return (
    <div
      className={classes}
      style={seatColor ? ({ "--spotlight-color": seatColor } as CSSProperties) : undefined}
    >
      {children}
    </div>
  );
}

export interface CharacterSpotlightProps {
  /** Key identifying the focused character; changing it replays the entrance motion. */
  characterKey: string;
  /** Optional full-resolution character illustration or portrait URL. */
  portraitSrc?: string | null;
  /** Fallback emblem character (for example surname initial or "GM") when no portrait is present. */
  emblem?: string;
  /** Signature seat color driving the ambient spotlight aura. */
  seatColor?: string;
  /** Role badge shown over the visual showcase. */
  roleLabel: ReactNode;
  /** Optional position indicator (for example "2 / 4") shown opposite the character name. */
  counter?: ReactNode;
  /** Whether the focused seat is currently locked in by the player. */
  picked?: boolean;
  /** Play a celebratory lock-in bloom pulse when newly claimed. */
  bloom?: boolean;
  name: ReactNode;
  /** Primary character summary shown with reading typography. */
  description?: ReactNode;
  /** Optional icon shown beside the contextual note. */
  noteIcon?: IconName;
  /** Quiet contextual note below the bio. */
  note?: ReactNode;
  /** Fixed-position assignment control pinned at the bottom of the hero body. */
  control?: ReactNode;
  className?: string;
}

/** Fixed-geometry full-width hero with portrait/emblem showcase and stable bottom pick control. */
export function CharacterSpotlight({
  characterKey,
  portraitSrc,
  emblem,
  seatColor,
  roleLabel,
  counter,
  picked = false,
  bloom = false,
  name,
  description,
  noteIcon = "spark",
  note,
  control,
  className,
}: CharacterSpotlightProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showPortrait = Boolean(portraitSrc) && failedSrc !== portraitSrc;
  const watermark = emblem ?? (typeof name === "string" ? name.trim().slice(0, 1) || "?" : "?");

  const classes = [
    "fs-spotlight",
    picked ? "is-picked" : undefined,
    bloom ? "is-bloom" : undefined,
    showPortrait ? "has-portrait" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return (
    <section
      className={classes}
      style={seatColor ? ({ "--spotlight-color": seatColor } as CSSProperties) : undefined}
      aria-live="polite"
    >
      <div className="fs-spotlight__visual" key={`art-${characterKey}`}>
        {showPortrait && portraitSrc ? (
          <img
            className="fs-spotlight__portrait"
            src={portraitSrc}
            alt=""
            onError={() => { setFailedSrc(portraitSrc); }}
          />
        ) : (
          <div className="fs-spotlight__crest" aria-hidden="true">
            <span className="fs-spotlight__watermark">{watermark}</span>
            <span className="fs-spotlight__medallion">
              <span className="fs-spotlight__medallion-ring" />
              <span className="fs-spotlight__medallion-char">{watermark}</span>
            </span>
          </div>
        )}
        <div className="fs-spotlight__scrim" aria-hidden="true" />
        <div className="fs-spotlight__top">
          <span className="fs-spotlight__role">{roleLabel}</span>
        </div>
      </div>

      <div className="fs-spotlight__body">
        <div className="fs-spotlight__copy" key={`copy-${characterKey}`}>
          <div className="fs-spotlight__head">
            <span className="fs-spotlight__bar" aria-hidden="true" />
            <h2 className="fs-spotlight__name">{name}</h2>
            {counter ? <span className="fs-spotlight__counter">{counter}</span> : null}
          </div>
          {description ? <p className="fs-spotlight__desc">{description}</p> : null}
          {note ? (
            <div className="fs-spotlight__note">
              <Icon name={noteIcon} size={15} />
              <span>{note}</span>
            </div>
          ) : null}
        </div>
        {control ? <div className="fs-spotlight__foot">{control}</div> : null}
      </div>
    </section>
  );
}

export interface LineupPipProps {
  /** Accessible name for focusing this item from the bottom selector. */
  label: string;
  /** Short visible name displayed below the circular avatar. */
  name: string;
  /** Optional signature seat color for the active focus halo. */
  seatColor?: string;
  /** Currently showcased in the hero. */
  active?: boolean;
  /** Visual ring accent for claimed or vacant states. */
  ringTone?: "default" | "accent" | "dashed";
  /** Optional short corner badge rendered over the avatar ring (caller supplies copy). */
  badge?: ReactNode;
  badgeTone?: "accent" | "muted";
  onClick: () => void;
  children: ReactNode;
}

/** Fixed-width circular selector token inside LaunchBar. */
export function LineupPip({
  label,
  name,
  seatColor,
  active = false,
  ringTone = "default",
  badge,
  badgeTone = "accent",
  onClick,
  children,
}: LineupPipProps) {
  const classes = [
    "fs-launch-bar__pip",
    active ? "is-active" : undefined,
    ringTone === "accent" ? "is-picked" : ringTone === "dashed" ? "is-open" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <button
      type="button"
      className={classes}
      style={seatColor ? ({ "--pip-color": seatColor } as CSSProperties) : undefined}
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
    >
      <span className="fs-launch-bar__pip-ring">
        {children}
        {badge ? (
          <span className={badgeTone === "muted" ? "fs-launch-bar__pip-badge is-open" : "fs-launch-bar__pip-badge"} aria-hidden="true">
            {badge}
          </span>
        ) : null}
      </span>
      <span className="fs-launch-bar__pip-name" title={name}>{name}</span>
    </button>
  );
}

/** Vertical hairline separating groups inside the circular selector. */
export function LineupDivider() {
  return <span className="fs-launch-bar__divider" aria-hidden="true" />;
}

export interface LaunchBarProps {
  /** Circular selector strip. */
  lineup?: ReactNode;
  /** Accessible label for the selector strip. */
  lineupLabel?: string;
  /** Primary status headline. */
  headline: ReactNode;
  /** Supporting metadata line. */
  meta?: ReactNode;
  /** Tone for the status headline when attention is needed. */
  tone?: "ready" | "warn" | "block";
  /** Optional inline error banner rendered above the bar controls. */
  error?: ReactNode;
  /** Ceremonial primary CTA label. */
  startLabel: string;
  startDisabled?: boolean;
  startLoading?: boolean;
  onStart: () => void;
  className?: string;
}

/** Anchored bottom launch dock combining the circular selector and ceremonial CTA. */
export function LaunchBar({
  lineup,
  lineupLabel,
  headline,
  meta,
  tone = "ready",
  error,
  startLabel,
  startDisabled = false,
  startLoading = false,
  onStart,
  className,
}: LaunchBarProps) {
  const classes = ["fs-launch-bar", tone !== "ready" ? `is-${tone}` : undefined, className].filter(Boolean).join(" ");
  return (
    <div className={classes}>
      {error ? <div className="fs-launch-bar__error">{error}</div> : null}
      <div className="fs-launch-bar__inner">
        {lineup ? (
          <div className="fs-launch-bar__lineup" role="group" aria-label={lineupLabel}>
            {lineup}
          </div>
        ) : null}
        <div className="fs-launch-bar__launch">
          <div className="fs-launch-bar__copy">
            <strong className="fs-launch-bar__headline">{headline}</strong>
            {meta ? <span className="fs-launch-bar__meta">{meta}</span> : null}
          </div>
          <button
            type="button"
            className="fs-launch-btn"
            disabled={startDisabled || startLoading}
            aria-busy={startLoading || undefined}
            onClick={onStart}
          >
            <span className={startLoading ? "fs-btn__pending-label" : "fs-launch-btn__label"}>
              <Icon name="dices" size={18} weight="fill" />
              <span>{startLabel}</span>
            </span>
            {startLoading ? <span className="fs-spinner" aria-hidden="true" /> : null}
          </button>
        </div>
      </div>
    </div>
  );
}
