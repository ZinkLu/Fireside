import { useEffect, useRef, type CSSProperties } from "react";
import { drawDie } from "./diceMesh";

export type DieSides = 6 | 10 | 20;

export interface DieCanvasProps {
  sides: DieSides;
  value: number;
  rolling?: boolean;
  replayKey?: string | number;
  size?: number;
  className?: string;
  style?: CSSProperties;
  decorative?: boolean;
  inspectable?: boolean;
}

export function DieCanvas({ sides, value, rolling = false, replayKey, size, className, style, decorative, inspectable = false }: DieCanvasProps) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (ref.current) return drawDie(ref.current, sides, value, rolling, undefined, inspectable);
  }, [sides, value, rolling, replayKey, inspectable]);

  if (!Number.isInteger(value) || value < 1 || value > sides) return <span className={className}>{value}</span>;

  return (
    <canvas
      ref={ref}
      width={132}
      height={132}
      style={{ width: size, ...style }}
      className={["fs-die-canvas", className].filter(Boolean).join(" ")}
      role={decorative ? undefined : "img"}
      aria-hidden={decorative ? true : undefined}
      aria-label={decorative ? undefined : `D${String(sides)}，${String(value)} 点`}
    >
      {value}
    </canvas>
  );
}

export function DieIcon({ sides, size = 20, className = "fs-icon", style }: Pick<DieCanvasProps, "sides" | "size" | "className" | "style">) {
  return <DieCanvas sides={sides} value={sides} decorative className={className} style={{ width: size, height: size, ...style }} />;
}
