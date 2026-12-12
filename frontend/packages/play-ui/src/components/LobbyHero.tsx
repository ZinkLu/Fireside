import type { ReactNode } from "react";
import { Icon, type IconName } from "@fireside/ui";
import { ProceduralCover } from "./ProceduralCover";

export interface HeroBlockProps {
  title: ReactNode;
  meta?: ReactNode;
  children: ReactNode;
}

/** Structured sidebar section inside LobbyHero's aside rail. */
export function HeroBlock({ title, meta, children }: HeroBlockProps) {
  return (
    <div className="fs-hero-block">
      <div className="fs-hero-block__head">
        <span>{title}</span>
        {meta !== undefined ? <span>{meta}</span> : null}
      </div>
      {children}
    </div>
  );
}

/** Compact cast avatar strip inside HeroBlock. */
export function HeroCastList({ children }: { children: ReactNode }) {
  return <div className="fs-hero-cast">{children}</div>;
}

export function HeroCastItem({ avatar, name }: { avatar: ReactNode; name: string }) {
  return (
    <div className="fs-hero-cast__item">
      {avatar}
      <small title={name}>{name}</small>
    </div>
  );
}

export interface HeroChecklistItem {
  text: ReactNode;
  done?: boolean;
}

/** Compact goal or checklist list inside HeroBlock. */
export function HeroChecklist({ items }: { items: readonly HeroChecklistItem[] }) {
  return (
    <ul className="fs-hero-goals">
      {items.map((item, index) => (
        <li key={index} className={item.done ? "is-done" : undefined}>
          <span className="fs-hero-goals__box" aria-hidden="true">
            {item.done ? <Icon name="check" size={10} /> : null}
          </span>
          <span>{item.text}</span>
        </li>
      ))}
    </ul>
  );
}

export interface HeroCalloutProps {
  icon: IconName;
  label?: ReactNode;
  title: ReactNode;
  urgent?: boolean;
  trailing?: ReactNode;
  className?: string;
}

/** Bottom status / roll callout card inside LobbyHero's aside rail. */
export function HeroCallout({ icon, label, title, urgent = false, trailing, className }: HeroCalloutProps) {
  const classes = ["fs-hero-callout", urgent ? "is-urgent" : undefined, className].filter(Boolean).join(" ");

  return (
    <span className={classes}>
      <span className="fs-hero-callout__icon">
        <Icon name={icon} size={18} />
      </span>
      <span className="fs-hero-callout__copy">
        {label ? <small>{label}</small> : null}
        <strong>{title}</strong>
      </span>
      {trailing ?? <Icon name="chevron" size={15} />}
    </span>
  );
}

export interface LobbyHeroProps {
  /** Status pill at the upper left (for example an active or new game). */
  status?: ReactNode;
  /** Highlight the status pill with a live indicator dot. */
  live?: boolean;
  /** Upper-right context metadata such as timestamp or ruleset. */
  meta?: ReactNode;
  /** Optional series eyebrow above the headline. */
  eyebrow?: ReactNode;
  /** Main scene or adventure title. */
  title: ReactNode;
  /** Plain title for the fallback cover seal when title contains markup. */
  coverTitle: string;
  /** Secondary subtitle line under the title. */
  subtitle?: ReactNode;
  /** Latest line of dialogue, narration or opening blurb. */
  excerpt?: ReactNode;
  /** Speaker label above the excerpt. */
  excerptSpeaker?: ReactNode;
  /** Primary call-to-action button/link. */
  action?: ReactNode;
  /** Optional backdrop artwork URL. When absent, theme atmosphere provides depth. */
  backdropSrc?: string | null;
  /** Optional integrated right-hand summary panel (cast strip, goals, pending roll). */
  aside?: ReactNode;
  /** Small, stacked summary for a hover preview or narrow card. */
  compact?: boolean;
  className?: string;
}

/** Atmospheric game-lobby hero that stays composed both with and without backdrop artwork. */
export function LobbyHero({
  status,
  live = false,
  meta,
  eyebrow,
  title,
  coverTitle,
  subtitle,
  excerpt,
  excerptSpeaker,
  action,
  backdropSrc,
  aside,
  compact = false,
  className,
}: LobbyHeroProps) {
  const classes = [
    "fs-lobby-hero",
    aside ? "has-aside" : undefined,
    compact ? "fs-lobby-hero--compact" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return (
    <article data-testid="lobby-hero" className={classes}>
      {backdropSrc ? (
        <div className="fs-lobby-hero__art" aria-hidden="true">
          <img src={backdropSrc} alt="" />
        </div>
      ) : (
        <ProceduralCover
          className="fs-lobby-hero__procedural"
          title={coverTitle}
          seed={coverTitle}
          variant="hero"
          showSeal={false}
          showSpine={false}
        />
      )}

      <div className="fs-lobby-hero__main">
        {status || meta ? (
          <header className="fs-lobby-hero__top">
            {status ? (
              <span className={live ? "fs-lobby-hero__status is-live" : "fs-lobby-hero__status"}>
                {status}
              </span>
            ) : eyebrow ? (
              <span className="fs-lobby-hero__eyebrow">{eyebrow}</span>
            ) : <span />}
            {meta ? <span className="fs-lobby-hero__meta">{meta}</span> : null}
          </header>
        ) : null}

        <div className="fs-lobby-hero__body">
          {status && eyebrow ? <span className="fs-lobby-hero__eyebrow">{eyebrow}</span> : null}
          <h2 className="fs-lobby-hero__title">{title}</h2>
          {subtitle ? <div className="fs-lobby-hero__sub">{subtitle}</div> : null}
        </div>

        <footer className="fs-lobby-hero__foot">
          <div className="fs-lobby-hero__excerpt">
            {excerptSpeaker ? <strong>{excerptSpeaker}</strong> : null}
            {excerpt ? <p>{excerpt}</p> : null}
          </div>
          {action ? <div className="fs-lobby-hero__action">{action}</div> : null}
        </footer>
      </div>

      {aside ? <div className="fs-lobby-hero__aside">{aside}</div> : null}
    </article>
  );
}
