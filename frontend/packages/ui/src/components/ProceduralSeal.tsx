import { useContext, type CSSProperties, type HTMLAttributes } from "react";
import { ThemeStyleContext } from "../motion/themeContext";
import { sealInitial } from "./proceduralCover";

interface SealStyle extends CSSProperties {
  "--gap-t-seal-color": string;
  "--gap-t-seal-ink": string;
}

export interface ProceduralSealProps extends HTMLAttributes<HTMLSpanElement> {
  title: string;
  tone?: "accent" | "fire";
}

/** 过渡期方案，美术资源到位后替换：首字符与当前主题色组成轻量圆章。 */
export function ProceduralSeal({ title, tone = "accent", className, style, ...rest }: ProceduralSealProps) {
  const theme = useContext(ThemeStyleContext);

  const sealStyle: SealStyle = {
    "--gap-t-seal-color": tone === "fire" ? theme["--fire"] ?? "var(--fire)" : theme["--accent"] ?? "var(--accent)",
    "--gap-t-seal-ink": theme["--on-accent"] ?? "var(--on-accent)",
    ...style,
  };

  return (
    <span
      {...rest}
      className={className ? `fs-procedural-seal ${className}` : "fs-procedural-seal"}
      style={sealStyle}
      aria-hidden="true"
      data-seal-initial={sealInitial(title)}
    >
      {sealInitial(title)}
    </span>
  );
}
