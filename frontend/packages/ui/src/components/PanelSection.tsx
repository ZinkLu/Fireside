import type { ReactNode } from "react";

export interface PanelSectionProps {
  title?: ReactNode;
  /** Optional count or subtle status badge on the right of the title. */
  meta?: ReactNode;
  /** Optional action buttons aligned to the right of the header. */
  actions?: ReactNode;
  tone?: "default" | "private";
  /** Fill the available height and scroll the body beneath its fixed header. */
  scroll?: boolean;
  /** Accessible label for the `<section>` landmark. */
  "aria-label"?: string;
  className?: string;
  children: ReactNode;
}

/** Structured sidebar section with consistent heading scale and vertical rhythm. */
export function PanelSection({
  title,
  meta,
  actions,
  tone = "default",
  scroll = false,
  "aria-label": ariaLabel,
  className,
  children,
}: PanelSectionProps) {
  const classes = [
    "fs-panel-section",
    tone === "private" ? "fs-panel-section--private" : undefined,
    scroll ? "fs-panel-section--scroll" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return (
    <section data-testid="panel-section" className={classes} aria-label={ariaLabel}>
      {title || meta || actions ? (
        <header className="fs-panel-section__head">
          <div className="fs-panel-section__title">
            {title ? <h3>{title}</h3> : null}
            {meta ? <span data-testid="panel-section-meta" className="fs-panel-section__meta">{meta}</span> : null}
          </div>
          {actions ? <div className="fs-panel-section__actions">{actions}</div> : null}
        </header>
      ) : null}
      <div data-testid="panel-section-body" className={`fs-panel-section__body${scroll ? " fs-scroll-reveal" : ""}`}>{children}</div>
    </section>
  );
}

export interface ActionRowProps {
  align?: "start" | "end" | "between";
  wrap?: boolean;
  className?: string;
  children: ReactNode;
}

/** Compact horizontal action bar that prevents buttons from stretching inside grid sections. */
export function ActionRow({ align = "start", wrap = true, className, children }: ActionRowProps) {
  const classes = [
    "fs-action-row",
    `fs-action-row--${align}`,
    wrap ? "is-wrap" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return <div className={classes}>{children}</div>;
}
