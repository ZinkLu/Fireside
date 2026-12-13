import { useRef, useState, type CSSProperties, type ReactNode, type TouchEvent } from "react";
import { D20ActionButton, Icon, type IconName } from "@fireside/ui";
import type { LaunchOrigin } from "./launchTransition";

interface SpotlightStyle extends CSSProperties {
  "--spotlight-color": string;
}

interface PipStyle extends CSSProperties {
  "--pip-color": string;
}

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
  children: ReactNode;
  className?: string;
}

/** Pairs CharacterSpotlight and LaunchBar so the launch dock can dock over the portrait on small screens. */
export function CharacterSelectStage({
  seatColor,
  picked = false,
  children,
  className,
}: CharacterSelectStageProps) {
  const classes = [
    "fs-pick-stage",
    picked ? "is-picked" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const stageStyle: SpotlightStyle | undefined = seatColor ? { "--spotlight-color": seatColor } : undefined;

  return (
    <div
      className={classes}
      style={stageStyle}
    >
      {children}
    </div>
  );
}

export type CrestVariant = "ring" | "diamond" | "hex" | "compass";

export interface CharacterSpotlightProps {
  /** Key identifying the focused character; changing it replays the entrance motion. */
  characterKey: string;
  /** Optional full-resolution character illustration or portrait URL. */
  portraitSrc?: string | null;
  /** Fallback emblem character (for example surname initial or "GM") when no portrait is present. */
  emblem?: string;
  /** Optional icon rendered inside the central crest medallion when no portrait is present. */
  emblemIcon?: IconName;
  /** Subtle geometric frame style for the no-portrait crest showcase. */
  crestVariant?: CrestVariant;
  /** Signature seat color driving the ambient spotlight aura. */
  seatColor?: string;
  /** Optional role badge shown in the spotlight eyebrow. */
  roleLabel?: ReactNode;
  /** Optional position indicator (for example "1 / 3") shown in the top stepper. */
  counter?: ReactNode;
  /** Optional previous/next navigation handlers for stepping through seats directly from the spotlight. */
  onPrev?: () => void;
  onNext?: () => void;
  prevLabel?: string;
  nextLabel?: string;
  /** Whether the focused seat is currently locked in by the player. */
  picked?: boolean;
  name: ReactNode;
  /** Optional public subtitle or epithets (for example character aliases) shown beneath the name. */
  subtitle?: ReactNode;
  /** Primary character summary shown with reading typography. */
  description?: ReactNode;
  /** Optional icon shown beside the contextual note. */
  noteIcon?: IconName;
  /** Quiet contextual note below the assignment control. */
  note?: ReactNode;
  /** Assignment control anchored inside the dossier block. */
  control?: ReactNode;
  className?: string;
}

function isSwipeIgnoredTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;

  return Boolean(target.closest('button, a, input, textarea, select, [role="radiogroup"]'));
}

/** True when a ReactNode is bare text, so its first character can serve as the watermark. */
function isPlainString(node: ReactNode): node is string {
  return typeof node === "string";
}

function CrestGeometry({ variant }: { variant: CrestVariant }) {
  if (variant === "diamond") {
    return (
      <span data-testid="spotlight-orbit" data-variant="diamond" className="fs-spotlight__orbit fs-spotlight__orbit--diamond">
        <span data-testid="spotlight-orbit-frame" className="fs-spotlight__orbit-frame" />
      </span>
    );
  }

  if (variant === "hex") {
    return (
      <span data-testid="spotlight-orbit" data-variant="hex" className="fs-spotlight__orbit fs-spotlight__orbit--hex">
        <svg data-testid="spotlight-orbit-svg" className="fs-spotlight__orbit-svg" viewBox="0 0 260 260" fill="none">
          <polygon points="130,10 234,70 234,190 130,250 26,190 26,70" className="fs-spotlight__orbit-outer" />
          <polygon points="130,36 211,83 211,177 130,224 49,177 49,83" className="fs-spotlight__orbit-inner" />
        </svg>
      </span>
    );
  }

  if (variant === "compass") {
    return (
      <span data-testid="spotlight-orbit" data-variant="compass" className="fs-spotlight__orbit fs-spotlight__orbit--compass">
        <svg data-testid="spotlight-orbit-svg" className="fs-spotlight__orbit-svg" viewBox="0 0 260 260" fill="none">
          <circle cx="130" cy="130" r="118" className="fs-spotlight__orbit-dash" />
          <circle cx="130" cy="130" r="96" className="fs-spotlight__orbit-outer" />
          <path d="M130 6V24M130 236V254M6 130H24M236 130H254" className="fs-spotlight__orbit-ticks" />
          <polygon points="130,24 134,34 130,38 126,34" className="fs-spotlight__orbit-cardinal" />
        </svg>
      </span>
    );
  }

  return <span data-testid="spotlight-orbit" data-variant="ring" className="fs-spotlight__orbit fs-spotlight__orbit--ring" />;
}

/** Fixed-geometry full-width hero with seamless portrait/crest showcase, swipe switching, and centered dossier. */
export function CharacterSpotlight({
  characterKey,
  portraitSrc,
  emblem,
  emblemIcon,
  crestVariant = "ring",
  seatColor,
  roleLabel,
  counter,
  onPrev,
  onNext,
  prevLabel = "上一位",
  nextLabel = "下一位",
  picked = false,
  name,
  subtitle,
  description,
  noteIcon = "spark",
  note,
  control,
  className,
}: CharacterSpotlightProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const swipeRef = useRef<{ x: number; y: number; time: number } | null>(null);
  const showPortrait = Boolean(portraitSrc) && failedSrc !== portraitSrc;
  const watermark = emblem ?? (isPlainString(name) ? name.trim().slice(0, 1) || "?" : "?");
  const showPager = Boolean(counter) || Boolean(onPrev) || Boolean(onNext);
  const canSwipe = Boolean(onPrev ?? onNext);

  const onTouchStart = (event: TouchEvent<HTMLElement>) => {
    if (!canSwipe || event.touches.length !== 1 || isSwipeIgnoredTarget(event.target)) {
      swipeRef.current = null;

      return;
    }

    const touch = event.touches[0];
    swipeRef.current = { x: touch.clientX, y: touch.clientY, time: Date.now() };
  };

  const onTouchEnd = (event: TouchEvent<HTMLElement>) => {
    const start = swipeRef.current;
    swipeRef.current = null;

    if (!start || event.changedTouches.length !== 1) return;
    const touch = event.changedTouches[0];
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    const dt = Date.now() - start.time;

    if (dt > 700 || Math.abs(dx) < 44 || Math.abs(dx) < Math.abs(dy) * 1.4) return;

    if (dx < 0) onNext?.();
    else onPrev?.();
  };

  const onTouchCancel = () => {
    swipeRef.current = null;
  };

  const classes = [
    "fs-spotlight",
    picked ? "is-picked" : undefined,
    showPortrait ? "has-portrait" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const spotlightStyle: SpotlightStyle | undefined = seatColor ? { "--spotlight-color": seatColor } : undefined;

  return (
    <section
      className={classes}
      style={spotlightStyle}
      aria-live="polite"
      onTouchStart={canSwipe ? onTouchStart : undefined}
      onTouchEnd={canSwipe ? onTouchEnd : undefined}
      onTouchCancel={canSwipe ? onTouchCancel : undefined}
    >
      <div data-testid="spotlight-visual" className="fs-spotlight__visual" key={`art-${characterKey}`}>
        {showPortrait && portraitSrc ? (
          <img
            data-testid="character-portrait" className="fs-spotlight__portrait"
            src={portraitSrc}
            alt=""
            onError={() => { setFailedSrc(portraitSrc); }}
          />
        ) : (
          <div className="fs-spotlight__crest" aria-hidden="true">
            <CrestGeometry variant={crestVariant} />
            <span data-testid="spotlight-watermark" className="fs-spotlight__watermark">{watermark}</span>
            <span data-testid="spotlight-medallion" className="fs-spotlight__medallion">
              <span data-testid="spotlight-medallion-ring" className="fs-spotlight__medallion-ring" />
              {emblemIcon ? (
                <Icon name={emblemIcon} size={40} className="fs-spotlight__medallion-icon" />
              ) : (
                <span className="fs-spotlight__medallion-char">{watermark}</span>
              )}
            </span>
          </div>
        )}
        <div className="fs-spotlight__scrim" aria-hidden="true" />
      </div>

      <div className="fs-spotlight__body">
        {roleLabel || showPager ? (
          <div className="fs-spotlight__bar-top">
            {roleLabel ? (
              <div className="fs-spotlight__eyebrow">
                <span className="fs-spotlight__eyebrow-role">{roleLabel}</span>
              </div>
            ) : null}
            {showPager ? (
              <div className="fs-spotlight__pager">
                {onPrev ? (
                  <button
                    type="button"
                    className="fs-spotlight__nav"
                    aria-label={prevLabel}
                    title={prevLabel}
                    onClick={onPrev}
                  >
                    <Icon name="back" size={14} />
                  </button>
                ) : null}
                {counter ? <span className="fs-spotlight__counter">{counter}</span> : null}
                {onNext ? (
                  <button
                    type="button"
                    className="fs-spotlight__nav"
                    aria-label={nextLabel}
                    title={nextLabel}
                    onClick={onNext}
                  >
                    <Icon name="chevron" size={14} />
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="fs-spotlight__dossier">
          <div className="fs-spotlight__copy" key={`copy-${characterKey}`}>
            <div className="fs-spotlight__title-group">
              <div className="fs-spotlight__head">
                <span className="fs-spotlight__bar" aria-hidden="true" />
                <h2 className="fs-spotlight__name">{name}</h2>
              </div>
              {subtitle ? <p className="fs-spotlight__subtitle">{subtitle}</p> : null}
            </div>
            <p className={description ? "fs-spotlight__desc" : "fs-spotlight__desc is-empty"}>
              {description ?? "\u00a0"}
            </p>
          </div>

          {control ? (
            <div className="fs-spotlight__foot">
              {control}
              {note ? (
                <div className="fs-spotlight__note">
                  <Icon name={noteIcon} size={14} />
                  <span>{note}</span>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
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

  const pipStyle: PipStyle | undefined = seatColor ? { "--pip-color": seatColor } : undefined;

  return (
    <button
      type="button"
      data-testid="launch-bar-pip" className={classes}
      style={pipStyle}
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
    >
      <span data-testid="launch-bar-pip-ring" className="fs-launch-bar__pip-ring">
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
  onStart: (origin?: LaunchOrigin) => void;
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
  const crestRef = useRef<HTMLSpanElement>(null);

  const handleStart = () => {
    const rect = crestRef.current?.getBoundingClientRect();

    const origin: LaunchOrigin | undefined = rect && rect.width > 0
      ? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, size: rect.width }
      : undefined;

    onStart(origin);
  };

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
            <strong data-testid="launch-bar-headline" className="fs-launch-bar__headline">{headline}</strong>
            {meta ? <span className="fs-launch-bar__meta">{meta}</span> : null}
          </div>
          <D20ActionButton
            variant="primary"
            size="lg"
            breathing
            showArrow
            crestRef={crestRef}
            className="fs-launch-btn"
            disabled={startDisabled}
            loading={startLoading}
            onClick={handleStart}
          >
            {startLabel}
          </D20ActionButton>
        </div>
      </div>
    </div>
  );
}
