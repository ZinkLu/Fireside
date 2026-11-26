import "../styles/seal.css";

export interface SealProps {
  char: string;
  tone?: "success" | "danger" | "brass" | "private" | "seat";
  size?: "sm" | "md" | "lg";
  label?: string;
  className?: string;
}

export function Seal({ char, tone = "brass", size = "md", label, className = "" }: SealProps) {
  return <span className={`fs-seal fs-seal--${tone} fs-seal--${size} ${className}`.trim()} role={label ? "img" : undefined} aria-label={label}><span aria-hidden={label ? true : undefined}>{char}</span></span>;
}
