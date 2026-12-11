import { useEffect, useRef, type CSSProperties } from "react";
import type { DieSides, DieModelKey } from "@fireside/dice-stage/types";

export type { DieSides, DieModelKey } from "@fireside/dice-stage/types";

export interface DieCanvasProps {
  sides: DieSides;
  value: number;
  /** Optional explicit mesh key (e.g. "D10T" / "D10U" for D100 percentile pairs, where value is 0..9). */
  modelKey?: DieModelKey;
  /** Custom accessible label override (e.g. a percentile result). */
  ariaLabel?: string;
  rolling?: boolean;
  replayKey?: string | number;
  size?: number;
  className?: string;
  style?: CSSProperties;
  decorative?: boolean;
  inspectable?: boolean;
}

export function DieCanvas({
  sides,
  value,
  modelKey,
  ariaLabel,
  rolling = false,
  replayKey,
  size,
  className,
  style,
  decorative,
  inspectable = false,
}: DieCanvasProps) {
  const ref = useRef<HTMLCanvasElement>(null);
  const zeroIndexed = modelKey === "D10T" || modelKey === "D10U";

  const valid = zeroIndexed
    ? Number.isInteger(value) && value >= 0 && value <= 9
    : Number.isInteger(value) && value >= 1 && value <= sides;

  useEffect(() => {
    const canvas = ref.current;

    if (!canvas || !valid) return;
    let active = true;
    let dispose: (() => void) | undefined;
    void import("@fireside/dice-stage/die").then(({ drawDie }) => {
      if (active) dispose = drawDie(canvas, sides, value, rolling, undefined, inspectable, modelKey, ariaLabel);
    });

    return () => { active = false; dispose?.(); };
  }, [ariaLabel, inspectable, modelKey, replayKey, rolling, sides, valid, value]);

  if (!valid) return <span className={className}>{value}</span>;

  const fallbackLabel = modelKey === "D10T"
    ? String(value * 10).padStart(2, "0")
    : String(value);

  return (
    <canvas
      ref={ref}
      width={132}
      height={132}
      style={{ width: size, ...style }}
      className={["fs-die-canvas", className].filter(Boolean).join(" ")}
      role={decorative ? undefined : "img"}
      aria-hidden={decorative ? true : undefined}
      aria-label={decorative ? undefined : (ariaLabel ?? `D${String(sides)}，${String(value)} 点`)}
    >
      {fallbackLabel}
    </canvas>
  );
}

export function DieIcon({ sides, size = 20, className = "fs-icon", style }: Pick<DieCanvasProps, "sides" | "size" | "className" | "style">) {
  return <DieCanvas sides={sides} value={sides} decorative className={className} style={{ width: size, height: size, ...style }} />;
}
