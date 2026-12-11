import { useState, type CSSProperties, type ReactNode } from "react";
import { ProceduralCover } from "./ProceduralCover";
import { shouldShowCoverImage } from "./proceduralCover";

interface StaggerStyle extends CSSProperties {
  "--fs-stagger-i": number;
}

/** List container for GameRow items. */
export function GameList({ children, className, ...attributes }: React.ComponentPropsWithoutRef<"ul">) {
  return <ul {...attributes} className={className ? `fs-game-list ${className}` : "fs-game-list"}>{children}</ul>;
}

/** Responsive card grid for ModuleCard items. */
export function ModuleGrid({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={className ? `fs-module-grid ${className}` : "fs-module-grid"}>{children}</div>;
}

export interface GameRowProps {
  /** Clickable title or link element. */
  title: ReactNode;
  /** Compact metadata line (seats, GM mode, event count, updated time). */
  meta?: ReactNode;
  status?: "active" | "ended";
  /** Optional leading icon or avatar. */
  leading?: ReactNode;
  /** Primary action link/button on the right. */
  action?: ReactNode;
  /** Optional overflow menu beside the action. */
  menu?: ReactNode;
  /** Wrap the title and metadata in a single link for a compact navigation row. */
  renderMenuLink?: (body: ReactNode) => ReactNode;
  /** Optional stagger index for list reveal. */
  index?: number;
  className?: string;
}

/** Unified session row for active and ended games inside a SurfaceTray or list. */
export function GameRow({
  title,
  meta,
  status = "active",
  leading,
  action,
  menu,
  renderMenuLink,
  index,
  className,
}: GameRowProps) {
  const ended = status === "ended";

  const classes = [
    "fs-game-row",
    renderMenuLink ? "fs-game-row--menu" : "fs-motion-card is-interactive",
    index !== undefined ? "fs-motion-rise" : undefined,
    ended ? "is-ended" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const style: StaggerStyle | undefined = index !== undefined
    ? { "--fs-stagger-i": Math.max(0, Math.min(8, index)) }
    : undefined;

  const body = (
    <div className="fs-game-row__body">
      <div className="fs-game-row__title">{title}</div>
      {meta ? (
        <div className="fs-game-row__meta">
          {renderMenuLink ? (
            <>
              <span className={ended ? "fs-game-row__dot is-ended" : "fs-game-row__dot"} aria-hidden="true" />
              <span className="fs-sr">{ended ? "已结束" : "进行中"}</span>
            </>
          ) : null}
          <span>{meta}</span>
        </div>
      ) : null}
    </div>
  );

  return (
    <li className={classes} style={style}>
      {leading ? (
        <div className="fs-game-row__leading">{leading}</div>
      ) : !renderMenuLink && (
        <span className={ended ? "fs-game-row__dot is-ended" : "fs-game-row__dot"} aria-hidden="true" />
      )}
      {renderMenuLink ? renderMenuLink(body) : body}
      {action || menu ? (
        <div className="fs-game-row__actions">
          {action}
          {menu}
        </div>
      ) : null}
    </li>
  );
}

export interface ModuleCardCoverImage {
  src: string;
  srcSet?: string;
  sizes?: string;
  alt?: string;
}

export interface ModuleCardProps {
  /** Subtle top eyebrow text (for example version or a sample module). */
  kicker?: ReactNode;
  /** Optional warning or status tag in the header. */
  badge?: ReactNode;
  title: ReactNode;
  /** Plain title used by the procedural cover when the displayed title is a React node. */
  coverTitle: string;
  /** Stable module or sample identifier for deterministic cover variation. */
  coverSeed?: string;
  /** Optional formal cover artwork; falls back to ProceduralCover when absent or on load failure. */
  coverImage?: ModuleCardCoverImage | null;
  description?: ReactNode;
  /** Muted secondary note (for example license notice or requirements). */
  note?: ReactNode;
  /** Left-side footer metadata. */
  footerMeta?: ReactNode;
  /** Right-side footer actions. */
  actions?: ReactNode;
  className?: string;
}

/** Unified adventure card with formal artwork and a theme-derived procedural cover fallback. */
export function ModuleCard({
  kicker,
  badge,
  title,
  coverTitle,
  coverSeed,
  coverImage,
  description,
  note,
  footerMeta,
  actions,
  className,
}: ModuleCardProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showCoverImage = shouldShowCoverImage(coverImage, failedSrc);

  return (
    <article data-testid="module-card" className={className ? `fs-module-card ${className}` : "fs-module-card"}>
      {showCoverImage && coverImage ? (
        <div className="fs-module-card__cover fs-module-card__cover--image" data-cover-kind="image">
          <img
            className="fs-module-card__cover-img"
            src={coverImage.src}
            srcSet={coverImage.srcSet}
            sizes={coverImage.sizes}
            alt={coverImage.alt ?? `${coverTitle} 封面`}
            loading="lazy"
            decoding="async"
            onError={() => { setFailedSrc(coverImage.src); }}
          />
          <span className="fs-module-card__cover-scrim" aria-hidden="true" />
        </div>
      ) : (
        <ProceduralCover
          className="fs-module-card__cover"
          title={coverTitle}
          seed={coverSeed}
          showSeal={false}
          showSpine={false}
        />
      )}
      <div className="fs-module-card__body">
        {kicker || badge ? (
          <div className="fs-module-card__kicker">
            {kicker ? <span className="fs-module-card__kicker-text">{kicker}</span> : null}
            {badge}
          </div>
        ) : null}
        <h3 className="fs-module-card__title">{title}</h3>
        {description ? <p className="fs-module-card__blurb">{description}</p> : null}
        {note ? <p className="fs-module-card__note">{note}</p> : null}
        {footerMeta || actions ? (
          <footer className="fs-module-card__foot">
            {footerMeta ? <small className="fs-module-card__meta">{footerMeta}</small> : null}
            {actions ? <div className="fs-module-card__actions">{actions}</div> : null}
          </footer>
        ) : null}
      </div>
    </article>
  );
}
