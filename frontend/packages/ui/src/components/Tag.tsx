import type { ReactNode } from "react";

export interface TagProps {
  children?: ReactNode;
  className?: string;
  /** Supported variants include you, neutral, danger, success, warning, private, new, and outline. */
  tone?: "you" | "accent" | "muted" | "info" | "danger" | "success" | "warning" | "private" | "new" | "outline";
}

type Tone = NonNullable<TagProps["tone"]>;

const TONE_CLASS: Record<Tone, string> = {
  you: "fs-tag--you", accent: "fs-tag--you", muted: "", info: "",
  danger: "fs-tag--danger", success: "fs-tag--success", warning: "fs-tag--warning",
  private: "fs-tag--private", new: "fs-tag--new", outline: "fs-tag--outline",
};

export function Tag({ children, className, tone = "muted" }: TagProps) {
  const extra = TONE_CLASS[tone];

  return <span className={["fs-tag", extra, className].filter(Boolean).join(" ")}>{children}</span>;
}
