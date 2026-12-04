/** Shared dark obsidian notebook shell with collapsible GM-revealed clues drawer. */
import { useId, useState, type ReactNode } from "react";
import { Button } from "./Button";
import { Icon } from "./Icon";
import { Tag } from "./Tag";

export interface NotebookRevealItem {
  readonly id: string;
  readonly title: string;
  readonly content: ReactNode;
  readonly isNew?: boolean;
}

export interface TableNotebookShellProps {
  title: string;
  hint?: string;
  statusLabel?: string;
  statusTone?: "idle" | "busy" | "error";
  error?: ReactNode;
  reveals?: readonly NotebookRevealItem[];
  revealsDefaultOpen?: boolean;
  children: ReactNode;
}

/** Full-height sidebar notebook container hosting an optional GM-reveals foldout and editor body. */
export function TableNotebookShell({
  title,
  hint,
  statusLabel,
  statusTone = "idle",
  error,
  reveals = [],
  revealsDefaultOpen = true,
  children,
}: TableNotebookShellProps) {
  const [revealsOpen, setRevealsOpen] = useState(revealsDefaultOpen);
  const cluesId = useId();
  const hasNew = reveals.some((item) => Boolean(item.isNew));
  const showHead = Boolean(hint);

  return (
    <section className="fs-notebook" aria-label={title}>
      {showHead ? (
        <header className="fs-notebook__head">
          <span className="fs-notebook__hint">{hint}</span>
          {statusLabel ? (
            <span
              className={`fs-notebook__status${statusTone === "error" ? " is-error" : statusTone === "busy" ? " is-busy" : ""}`}
            >
              {statusLabel}
            </span>
          ) : null}
        </header>
      ) : null}

      {error ? <div className="fs-notebook__error">{error}</div> : null}

      {reveals.length > 0 ? (
        <section className="fs-notebook__reveals" aria-label="GM 透露">
          <Button
            variant="ghost"
            className="fs-notebook__reveals-toggle"
            aria-expanded={revealsOpen}
            aria-controls={cluesId}
            onClick={() => { setRevealsOpen((open) => !open); }}
          >
            <span className="fs-notebook__reveals-lead">
              <Icon name="eye" size={13} />
              <span>GM 透露</span>
              <span className="fs-notebook__reveals-count">{reveals.length}</span>
              {!revealsOpen && hasNew ? <Tag tone="private">新</Tag> : null}
            </span>
            <span className={`fs-notebook__reveals-chevron${revealsOpen ? " is-open" : ""}`} aria-hidden="true">
              <Icon name="chevron" size={13} />
            </span>
          </Button>
          {revealsOpen ? (
            <ul id={cluesId} className="fs-notebook__clues">
              {reveals.map((item) => (
                <li key={item.id} className="fs-notebook__clue">
                  <div className="fs-notebook__clue-head">
                    <h4>{item.title}</h4>
                    {item.isNew ? <Tag tone="private">新</Tag> : null}
                  </div>
                  {item.content}
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      <div className="fs-notebook__body">
        {!showHead && statusLabel ? (
          <span
            className={`fs-notebook__save-badge${statusTone === "error" ? " is-error" : statusTone === "busy" ? " is-busy" : ""}`}
            role="status"
            title={statusLabel}
            aria-label={statusLabel}
          >
            {statusTone === "error" ? (
              <Icon name="alert" size={12} />
            ) : statusTone === "busy" ? (
              <span className="fs-notebook__save-dot" aria-hidden="true" />
            ) : (
              <Icon name="check" size={12} />
            )}
          </span>
        ) : null}
        {children}
      </div>
    </section>
  );
}
