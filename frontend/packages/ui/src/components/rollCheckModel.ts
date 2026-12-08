/** Pure dice-check parsing, threshold copy, and verdict helpers shared across web and design. */

export type RollComparator = ">=" | "<=" | ">" | "<";

export type RollVerdictOutcome = "crit-success" | "crit-fail" | "success" | "fail" | "neutral";

export interface RollVerdict {
  readonly outcome: RollVerdictOutcome;
  readonly label: string | null;
}

export interface RollData {
  readonly actor?: string;
  readonly reason?: string;
  readonly formula: string;
  readonly dice: readonly number[];
  readonly value: number;
  readonly target?: number | null;
  readonly comparator?: RollComparator;
  readonly success?: boolean | null;
  readonly secret?: boolean;
  /** How the formula and threshold were derived from the roller's attributes and the rules. */
  readonly basis?: string;
}

/** The recorded derivation of a check as one quiet line, or nothing when none was recorded. */
export function rollBasisText(basis?: string | null): string | undefined {
  const text = basis?.replace(/\s+/g, " ").trim() ?? "";

  return text.length > 0 ? text : undefined;
}

export interface ParsedDiceFaces {
  readonly sides: number;
  readonly faces: readonly number[];
}

export type TrayDieKind = "D4" | "D6" | "D8" | "D10" | "D10T" | "D10U" | "D12" | "D20" | "TOKEN";

export interface TrayDieSpec {
  readonly kind: TrayDieKind;
  readonly sides: number;
  /** Authoritative target value once resolved (1..sides for standard/token, 0..9 for D10T/D10U), or null while awaiting server roll. */
  readonly value: number | null;
  /** Subtle warm gold accent on the tens die of a D100 percentile pair. */
  readonly secondaryTint?: boolean;
}

const STANDARD_DIE_KINDS = new Map<number, TrayDieKind>([
  [4, "D4"],
  [6, "D6"],
  [8, "D8"],
  [10, "D10"],
  [12, "D12"],
  [20, "D20"],
]);

/** Extract uniform die sides from a dice formula when every die term shares the same face count. */
export function parseDiceFaces(formula: string, dice: readonly number[]): ParsedDiceFaces {
  const matches = Array.from(formula.matchAll(/\d*d(\d+)/gi), (match) => Number(match[1]));
  const sides = matches.length > 0 && matches.every((n) => n === matches[0]) ? matches[0] : 0;

  return { sides, faces: dice };
}

/** Expand any dice formula (including mixed pools, d100 percentile pairs, and exotic dN) into 3D tray die specs. */
export function expandTrayDice(formula: string, resolvedDice?: readonly number[]): readonly TrayDieSpec[] {
  const termSides: number[] = [];

  for (const match of formula.matchAll(/(\d*)d(\d+)/gi)) {
    const count = Math.min(8, Math.max(1, match[1] ? Number(match[1]) : 1));
    const sides = Number(match[2]);

    for (let i = 0; i < count; i += 1) {
      termSides.push(sides);
    }
  }

  const slotCount = resolvedDice && resolvedDice.length > 0
    ? resolvedDice.length
    : Math.max(1, termSides.length);

  const specs: TrayDieSpec[] = [];

  for (let i = 0; i < slotCount; i += 1) {
    const sides = termSides[i] ?? (termSides.length === 1 ? termSides[0] : 0);
    const rawValue = resolvedDice && i < resolvedDice.length ? resolvedDice[i] : null;

    if (sides === 100) {
      const valid = rawValue !== null && Number.isInteger(rawValue) && rawValue >= 1 && rawValue <= 100;
      const tens = valid ? Math.floor((rawValue % 100) / 10) : null;
      const ones = valid ? rawValue % 10 : null;
      specs.push({ kind: "D10T", sides: 100, value: tens, secondaryTint: true });
      specs.push({ kind: "D10U", sides: 100, value: ones });
      continue;
    }

    const standardKind = STANDARD_DIE_KINDS.get(sides);

    const validStandard = standardKind !== undefined
      && (rawValue === null || (Number.isInteger(rawValue) && rawValue >= 1 && rawValue <= sides));

    if (validStandard) {
      specs.push({ kind: standardKind, sides, value: rawValue });
    } else {
      specs.push({ kind: "TOKEN", sides, value: rawValue });
    }
  }

  return specs;
}

/** Classify a roll outcome into a semantic visual verdict. */
export function rollVerdictOf(roll: Pick<RollData, "formula" | "dice" | "success">): RollVerdict {
  if (roll.success === undefined || roll.success === null) {
    return { outcome: "neutral", label: null };
  }

  if (roll.dice.length > 0) {
    const dieMatch = /\b\d*d(\d+)/i.exec(roll.formula);
    const sides = dieMatch ? Number(dieMatch[1]) : 0;

    if (sides === 20) {
      if (roll.dice.includes(20) && roll.success) return { outcome: "crit-success", label: "大成功" };

      if (roll.dice.includes(1) && !roll.success) return { outcome: "crit-fail", label: "大失败" };
    } else if (sides >= 6 && roll.dice.length === 1) {
      if (roll.dice[0] === sides && roll.success) return { outcome: "crit-success", label: "大成功" };

      if (roll.dice[0] === 1 && !roll.success) return { outcome: "crit-fail", label: "大失败" };
    }
  }

  return roll.success ? { outcome: "success", label: "成功" } : { outcome: "fail", label: "失败" };
}

/** Format the human-readable threshold condition for a target check. */
export function rollConditionText(target: number | null | undefined, comparator: RollComparator = ">="): string | null {
  if (target === null || target === undefined || !Number.isFinite(target)) return null;

  if (comparator === ">=") return `掷出 ${String(target)} 或以上即成功`;

  if (comparator === "<=") return `掷出 ${String(target)} 或以下即成功`;

  if (comparator === ">") return `掷出大于 ${String(target)} 即成功`;

  return `掷出小于 ${String(target)} 即成功`;
}
