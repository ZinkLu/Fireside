import { useContext, type HTMLAttributes } from "react";
import { ThemeStyleContext } from "../motion/themeContext";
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

/** 过渡期方案，美术资源到位后替换：主题派生暗调渐变、局部噪点与首字章封面。 */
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
      className={classes}
      style={{ ...proceduralCoverVariables(seed ?? title, theme), ...style }}
      data-cover-variant={variant}
      data-cover-title={title}
    >
      {showSpine ? <span className="fs-procedural-cover__spine" aria-hidden="true" /> : null}
      <ProceduralTexture />
      <span className="fs-procedural-cover__hover" aria-hidden="true" />
      {variant === "hero" ? <span className="fs-procedural-cover__hearth" aria-hidden="true" /> : null}
      {showSeal ? <ProceduralSeal title={title} /> : null}
      {children}
    </div>
  );
}
