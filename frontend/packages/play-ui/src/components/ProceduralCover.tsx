import { useContext, type HTMLAttributes } from "react";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import { proceduralCoverVariables } from "./proceduralCover";
import { ProceduralSeal } from "./ProceduralSeal";
import { ProceduralTexture } from "./ProceduralTexture";

export type ProceduralCoverVariant = "card" | "hero" | "studio";

export interface ProceduralCoverProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  title: string;
  seed?: string;
  variant?: ProceduralCoverVariant;
  /** Whether to render the decorative circular initial seal. Defaults to true. */
  showSeal?: boolean;
  /** Whether to render the decorative left-edge highlight spine. Defaults to true. */
  showSpine?: boolean;
}

/** Build a cover from the theme and an initial. */
export function ProceduralCover({
  title,
  seed,
  variant = "card",
  showSeal = true,
  showSpine = true,
  className,
  style,
  children,
  ...rest
}: ProceduralCoverProps) {
  const theme = useContext(ThemeStyleContext);
  const classes = ["fs-procedural-cover", `fs-procedural-cover--${variant}`, className].filter(Boolean).join(" ");

  return (
    <div
      {...rest}
      data-testid="procedural-cover" className={classes}
      style={{ ...proceduralCoverVariables(seed ?? title, theme), ...style }}
      data-cover-variant={variant}
      data-cover-title={title}
    >
      {showSpine ? <span data-testid="procedural-cover-spine" className="fs-procedural-cover__spine" aria-hidden="true" /> : null}
      <ProceduralTexture />
      <span className="fs-procedural-cover__hover" aria-hidden="true" />
      {variant === "hero" ? <span data-testid="procedural-cover-hearth" className="fs-procedural-cover__hearth" aria-hidden="true" /> : null}
      {showSeal ? <ProceduralSeal title={title} /> : null}
      {children}
    </div>
  );
}
