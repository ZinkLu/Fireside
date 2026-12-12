import type { ReactNode } from "react";

export interface PageHeaderProps {
  title: ReactNode;
  /** Short status or count beside the title. */
  meta?: ReactNode;
  /** Optional subtitle below the title row. */
  subtitle?: ReactNode;
  /** Primary or secondary actions aligned to the right. */
  actions?: ReactNode;
  className?: string;
}

/** Consistent top-of-page heading with optional metadata and right-aligned actions. */
export function PageHeader({ title, meta, subtitle, actions, className }: PageHeaderProps) {
  return (
    <header data-testid="page-header" className={className ? `fs-page-head ${className}` : "fs-page-head"}>
      <div className="fs-page-head__copy">
        <div className="fs-page-head__row">
          <h1>{title}</h1>
          {meta ? <span data-testid="page-head-meta" className="fs-page-head__meta">{meta}</span> : null}
        </div>
        {subtitle ? <p className="fs-page-head__sub">{subtitle}</p> : null}
      </div>
      {actions ? <div className="fs-page-head__actions">{actions}</div> : null}
    </header>
  );
}

export interface SectionHeaderProps {
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  level?: 2 | 3;
  className?: string;
}

/** Section heading with optional count/hint and right-aligned link or button. */
export function SectionHeader({ title, meta, actions, level = 2, className }: SectionHeaderProps) {
  const Heading = level === 3 ? "h3" : "h2";

  return (
    <div className={className ? `fs-section-head ${className}` : "fs-section-head"}>
      <div className="fs-section-head__title">
        <Heading>{title}</Heading>
        {meta ? <small>{meta}</small> : null}
      </div>
      {actions ? <div className="fs-section-head__actions">{actions}</div> : null}
    </div>
  );
}
