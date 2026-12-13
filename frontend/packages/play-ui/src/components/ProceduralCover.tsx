import { useContext, type HTMLAttributes } from "react";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import { proceduralCoverVariables } from "./proceduralCover";

export type ProceduralCoverVariant = "card" | "hero" | "studio";

export interface ProceduralCoverProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  title: string;
  seed?: string;
  variant?: ProceduralCoverVariant;
}

/** Clean tonal header derived from the active theme when cover artwork is absent. */
export function ProceduralCover({
  title,
  seed,
  variant = "card",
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
      data-testid="procedural-cover"
      className={classes}
      style={{ ...proceduralCoverVariables(seed ?? title, theme), ...style }}
      data-cover-variant={variant}
      data-cover-title={title}
    >
      {children}
    </div>
  );
}
