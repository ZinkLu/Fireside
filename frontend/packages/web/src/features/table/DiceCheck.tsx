import type { GameEvent } from "@fireside/api-client";
import { DieCanvas, isDieSides } from "@fireside/ui";

export type Roll = NonNullable<GameEvent["detail"]["roll"]>;

function facesOf(roll: Roll) {
  const matches = Array.from(roll.formula.matchAll(/\d*d(\d+)/gi), m => Number(m[1]));
  const sides = matches.length && matches.every(n => n === matches[0]) ? matches[0] : 0;

  return { sides, faces: roll.dice };
}

export function DiceCheck({ roll, moving, inspectable = false, captionFaces = false, size }: { roll: Roll; moving: boolean; inspectable?: boolean; captionFaces?: boolean; size?: number }) {
  const { sides, faces } = facesOf(roll);

  return <span className="fs-performance__dice" data-count={faces.length}>
    {faces.length ? faces.map((value, i) => {
      if (!isDieSides(sides) || !Number.isInteger(value) || value < 1 || value > sides) {
        return <span key={i} className="fs-performance__number" role="img" aria-label={sides ? `D${String(sides)}，${String(value)} 点` : `骰面 ${String(value)} 点`}>{value}</span>;
      }

      const die = <DieCanvas key={i} sides={sides} value={value} rolling={moving} inspectable={inspectable} size={size} />;

      return captionFaces ? <span key={i} className="fs-roll__die-term">{die}<small aria-hidden="true">{value}</small></span> : die;
    })
      : <span className="fs-performance__number" aria-label="检定结果">{roll.value}</span>}
  </span>;
}
