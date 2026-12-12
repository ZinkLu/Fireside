import { useContext, type CSSProperties, type HTMLAttributes } from "react";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import { sealInitial } from "./proceduralCover";

interface SealStyle extends CSSProperties {
  "--seal-color": string;
  "--seal-ink": string;
}

export interface ProceduralSealProps extends HTMLAttributes<HTMLSpanElement> {
  title: string;
  tone?: "accent" | "fire";
}

/** Render the initial in the current theme. */
export function ProceduralSeal({ title, tone = "accent", className, style, ...rest }: ProceduralSealProps) {
  const theme = useContext(ThemeStyleContext);

  const sealStyle: SealStyle = {
    "--seal-color": tone === "fire" ? theme["--fire"] ?? "var(--fire)" : theme["--accent"] ?? "var(--accent)",
    "--seal-ink": theme["--on-accent"] ?? "var(--on-accent)",
    ...style,
  };

  return (
    <span
      {...rest}
      data-testid="procedural-seal" className={className ? `fs-procedural-seal ${className}` : "fs-procedural-seal"}
      style={sealStyle}
      aria-hidden="true"
      data-seal-initial={sealInitial(title)}
    >
      {sealInitial(title)}
    </span>
  );
}
