import { moduleThemeVariables, type ModuleThemeSpec } from "@fireside/theme";
import { useContext, useMemo, type CSSProperties, type HTMLAttributes, type ReactNode } from "react";
import { ThemeStyleContext } from "./themeContext";

interface StaggerStyle extends CSSProperties {
  "--fs-stagger-i": number;
}

export type MotionRevealVariant = "blur" | "rise" | "fade" | "settle" | "dramatic";

export interface MotionRevealProps extends HTMLAttributes<HTMLDivElement> {
  variant?: MotionRevealVariant;
  /** Multiply the entry index by --stagger-step, capped at eight steps. */
  delayIndex?: number;
  children?: ReactNode;
}

/** Animate entry with a slight focus, translation, and scale change. */
export function MotionReveal({
  variant = "rise",
  delayIndex = 0,
  className,
  style,
  children,
  ...rest
}: MotionRevealProps) {
  const clamped = Math.max(0, Math.min(8, delayIndex));

  const mergedStyle: StaggerStyle = {
    ...style,
    "--fs-stagger-i": clamped,
  };

  const classes = ["fs-motion-reveal", `fs-motion-${variant}`, className].filter(Boolean).join(" ");

  return (
    <div className={classes} style={mergedStyle} {...rest}>
      {children}
    </div>
  );
}

export interface SurfaceTrayProps extends HTMLAttributes<HTMLDivElement> {
  /** Tray density controls padding. Its outer radius follows the card radius and padding. */
  density?: "compact" | "default" | "spacious";
  children?: ReactNode;
}

/** Group related cards in a dark tray with concentric corners and a subtle border. */
export function SurfaceTray({
  density = "default",
  className,
  children,
  ...rest
}: SurfaceTrayProps) {
  const classes = [
    "fs-surface-tray",
    density !== "default" ? `is-${density}` : undefined,
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} {...rest}>
      {children}
    </div>
  );
}

export interface MotionCardProps extends HTMLAttributes<HTMLDivElement> {
  /** Enable lift and top-edge highlights on hover. */
  interactive?: boolean;
  /** Warm glow on the primary focus target. */
  ember?: boolean;
  /** Briefly highlight newly settled content. */
  bloom?: boolean;
  children?: ReactNode;
}

/** Inner card with a fine top highlight and shallow shadow, nested inside SurfaceTray. */
export function MotionCard({
  interactive = true,
  ember = false,
  bloom = false,
  className,
  children,
  ...rest
}: MotionCardProps) {
  const classes = [
    "fs-motion-card",
    interactive ? "is-interactive" : undefined,
    ember ? "is-ember" : undefined,
    bloom ? "is-bloom" : undefined,
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} {...rest}>
      {children}
    </div>
  );
}

export interface ThemeScopeProps extends HTMLAttributes<HTMLDivElement> {
  /** Scope this module theme to the container. Omit to inherit the outer theme. */
  theme: ModuleThemeSpec | null | undefined;
  /** Animate theme color changes. */
  smooth?: boolean;
  /** Stretch as a flex column to fill a fixed-viewport parent. */
  fill?: boolean;
  children?: ReactNode;
}

/** Override color variables within the module or table container and restore them on unmount. */
export function ThemeScope({
  theme,
  smooth = true,
  fill = false,
  className,
  style,
  children,
  ...rest
}: ThemeScopeProps) {
  const inherited = useContext(ThemeStyleContext);
  const variables = useMemo(() => theme ? { ...inherited, ...moduleThemeVariables(theme) } : inherited, [inherited, theme]);

  const classes = ["fs-theme-scope", smooth ? "is-smooth" : undefined, fill ? "is-fill" : undefined, className].filter(Boolean).join(" ");

  return (
    <ThemeStyleContext.Provider value={variables}>
      <div data-module-theme={theme?.id} className={classes} style={{ ...style, ...variables }} {...rest}>
        {children}
      </div>
    </ThemeStyleContext.Provider>
  );
}
