/** Shared dice tray, check result card, and pending roll prompt used by both web and design. */
import { useCallback, useEffect, useRef, type PointerEvent, type ReactNode } from "react";
import { useReducedMotion, D20ActionButton, D20Emblem } from "@fireside/ui";
import { isDieSides } from "@fireside/dice-stage/types";
import { DieCanvas } from "./DieCanvas";
import {
  parseDiceFaces,
  rollBasisText,
  rollConditionText,
  rollVerdictOf,
  type RollComparator,
  type RollData,
} from "./rollCheckModel";

const nonEmpty = (value?: string): string | undefined => {
  const trimmed = value?.trim();

  return trimmed && trimmed.length > 0 ? trimmed : undefined;
};

export interface DiceTrayProps {
  roll: Pick<RollData, "formula" | "dice" | "value">;
  moving: boolean;
  inspectable?: boolean;
  captionFaces?: boolean;
  size?: number;
}

/** Render 3D polyhedral dice for d4/d6/d8/d10/d12/d20/d100 and obsidian numeric tokens for exotic die sizes or mixed pools. */
export function DiceTray({
  roll,
  moving,
  inspectable = false,
  captionFaces = false,
  size,
}: DiceTrayProps) {
  const { sides, faces } = parseDiceFaces(roll.formula, roll.dice);
  const compactToken = (size ?? 50) <= 32;

  return (
    <span className="fs-performance__dice" data-count={sides === 100 ? faces.length * 2 : faces.length}>
      {faces.length > 0 ? faces.map((value, index) => {
        if (sides === 100 && Number.isInteger(value) && value >= 1 && value <= 100) {
          const tens = Math.floor((value % 100) / 10);
          const ones = value % 10;
          const pairSize = Math.max(24, Math.round((size ?? 50) * 0.68));

          return (
            <span key={index} className="fs-roll__d100" role="img" aria-label={`D100，${String(value)} 点`}>
              <DieCanvas sides={10} modelKey="D10T" value={tens} rolling={moving} inspectable={inspectable} size={pairSize} decorative />
              <DieCanvas sides={10} modelKey="D10U" value={ones} rolling={moving} inspectable={inspectable} size={pairSize} decorative />
            </span>
          );
        }

        if (!isDieSides(sides) || !Number.isInteger(value) || value < 1 || value > sides) {
          return (
            <span
              key={index}
              className={`fs-performance__number${compactToken ? " is-compact" : ""}`}
              role="img"
              aria-label={sides ? `D${String(sides)}，${String(value)} 点` : `骰面 ${String(value)} 点`}
            >
              {sides ? <small className="fs-performance__sides" aria-hidden="true">D{sides}</small> : null}
              <span className="fs-performance__val">{value}</span>
            </span>
          );
        }

        const die = <DieCanvas key={index} sides={sides} value={value} rolling={moving} inspectable={inspectable} size={size} />;

        return captionFaces
          ? <span key={index} className="fs-roll__die-term">{die}<small aria-hidden="true">{value}</small></span>
          : die;
      }) : (
        <span className="fs-performance__number" role="img" aria-label={`检定结果 ${String(roll.value)}`}>
          <span className="fs-performance__val">{roll.value}</span>
        </span>
      )}
    </span>
  );
}

/** The check's recorded derivation: a quiet labelled line, clamped in place with the full text on hover. */
function RollBasis({ className, text }: { className: string; text: string }) {
  return (
    <p data-testid="roll-basis" className={className} title={text}>
      <span className="fs-roll-basis__label">依据</span>
      <span className="fs-roll-basis__text">{text}</span>
    </p>
  );
}

export interface RollCardProps {
  roll: RollData;
  actor?: string;
  /** Optional face avatar rendered before the dice (Story Table roll avatars). */
  avatar?: ReactNode;
  live?: boolean;
  /** Reserve final settled geometry in the feed while the full-screen roll stage performs above it. */
  staging?: boolean;
  /** Briefly emphasize the card right as the full-screen roll stage collapses into place. */
  landed?: boolean;
  className?: string;
}

/** Quiet obsidian dice-check card with clear subject-to-outcome hierarchy. */
export function RollCard({ roll, actor, avatar, live, staging = false, landed = false, className }: RollCardProps) {
  const reduced = useReducedMotion();
  const compact = !live || reduced;

  const dieSize = roll.dice.length >= 3
    ? (compact ? 28 : 40)
    : roll.dice.length === 2
      ? (compact ? 34 : 48)
      : (compact ? 50 : 84);

  const verdict = rollVerdictOf(roll);
  const needText = rollConditionText(roll.target, roll.comparator);
  const name = nonEmpty(actor) ?? nonEmpty(roll.actor) ?? "有人";
  const reason = nonEmpty(roll.reason);
  const basis = rollBasisText(roll.basis);
  const secret = Boolean(roll.secret);
  const isSuccess = verdict.outcome === "success" || verdict.outcome === "crit-success";
  const isFail = verdict.outcome === "fail" || verdict.outcome === "crit-fail";

  const classes = [
    "fs-roll",
    "fs-roll--card",
    compact ? "is-settled" : "is-live",
    staging ? "is-staging" : undefined,
    landed && !reduced ? "is-landed" : undefined,
    isSuccess ? "is-success" : undefined,
    isFail ? "is-fail" : undefined,
    verdict.outcome === "crit-success" ? "is-crit-success" : undefined,
    verdict.outcome === "crit-fail" ? "is-crit-fail" : undefined,
    secret ? "is-hidden" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const accessibleLabel = [
    name,
    reason ?? "",
    `结果 ${String(roll.value)}`,
    verdict.label ?? "",
    secret ? "暗骰" : "",
  ].filter(Boolean).join(" · ");

  const formulaLine = roll.dice.length > 0
    ? `${roll.formula} (${roll.dice.join(" + ")})`
    : roll.formula;

  const valueTitle = [verdict.label, secret ? "暗骰" : null].filter(Boolean).join(" · ") || undefined;

  return (
    <article data-roll-result="" data-testid="roll-result" data-settled={compact || undefined} data-verdict={verdict.outcome} className={classes} aria-label={accessibleLabel} aria-hidden={staging || undefined}>
      {avatar}
      <div className="fs-roll__dice">
        <DiceTray roll={roll} moving={Boolean(live) && !reduced && !staging} size={dieSize} />
      </div>

      <div className="fs-roll__main">
        <div className="fs-roll__head">
          <span className={`fs-roll__who${reason ? "" : " is-solo"}`}>{name}</span>
          {reason ? <span className="fs-roll__sep" aria-hidden="true">·</span> : null}
          {reason ? <span className="fs-roll__reason">{reason}</span> : null}
          {secret ? <span className="fs-roll__secret">暗骰</span> : null}
        </div>
        <p className="fs-roll__meta">
          <span className="fs-roll__math">{formulaLine}</span>
          {needText ? <span className="fs-roll__need">{needText}</span> : null}
        </p>
        {basis ? <RollBasis className="fs-roll__basis" text={basis} /> : null}
      </div>

      <div className="fs-roll__outcome">
        <strong className="fs-roll__value" title={valueTitle}>{roll.value}</strong>
      </div>
    </article>
  );
}

export interface RollPromptCardProps {
  who: string;
  formula: string;
  reason?: string;
  /** How the formula and threshold were derived; shown beneath the threshold when recorded. */
  basis?: string;
  target?: number | null;
  comparator?: RollComparator;
  mode: "mine" | "gm" | "waiting";
  primary?: boolean;
  loading?: boolean;
  error?: ReactNode;
  onRoll?: () => void;
  /** Optional press-and-hold / drag handler that picks up the 3D dice under the pointer for a manual wrist-fling throw. */
  onGrabRoll?: (origin: { readonly startX: number; readonly startY: number }) => void;
}

const GRAB_HOLD_MS = 180;
const GRAB_DRAG_PX = 10;

/** Pending dice-check prompt docked above the composer when a roll is due. */
export function RollPromptCard({
  who,
  formula,
  reason,
  basis,
  target,
  comparator,
  mode,
  primary = mode !== "waiting",
  loading = false,
  error,
  onRoll,
  onGrabRoll,
}: RollPromptCardProps) {
  const reduced = useReducedMotion();
  const waiting = mode === "waiting";
  const mine = mode === "mine";
  const need = rollConditionText(target, comparator);
  const reasonText = nonEmpty(reason);
  const basisText = rollBasisText(basis);
  const label = waiting ? `等${who}掷骰` : mine ? "轮到你掷骰" : `${who}的检定`;
  const whoBadge = mine ? undefined : who;
  const fallbackTitle = mine ? "检定" : `${who}的检定`;
  const suppressClickRef = useRef(false);
  const suppressTimerRef = useRef<number | undefined>(undefined);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => () => {
    cleanupRef.current?.();
    window.clearTimeout(suppressTimerRef.current);
  }, []);

  const handlePointerDown = useCallback((event: PointerEvent<HTMLButtonElement>) => {
    if (!onGrabRoll || loading || reduced || event.button !== 0) return;
    cleanupRef.current?.();

    const startX = event.clientX;
    const startY = event.clientY;
    const pointerId = event.pointerId;
    let latestX = startX;
    let latestY = startY;
    let activated = false;

    const detach = () => {
      window.clearTimeout(timer);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      cleanupRef.current = null;
    };

    const activateGrab = () => {
      if (activated) return;
      activated = true;
      detach();
      suppressClickRef.current = true;
      window.clearTimeout(suppressTimerRef.current);
      suppressTimerRef.current = window.setTimeout(() => { suppressClickRef.current = false; }, 450);
      onGrabRoll({ startX: latestX, startY: latestY });
    };

    const onMove = (moveEvent: globalThis.PointerEvent) => {
      if (moveEvent.pointerId !== pointerId) return;
      latestX = moveEvent.clientX;
      latestY = moveEvent.clientY;

      if (Math.hypot(latestX - startX, latestY - startY) >= GRAB_DRAG_PX) {
        activateGrab();
      }
    };

    const onUp = (upEvent: globalThis.PointerEvent) => {
      if (upEvent.pointerId !== pointerId) return;
      detach();
    };

    const timer = window.setTimeout(activateGrab, GRAB_HOLD_MS);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    cleanupRef.current = detach;
  }, [loading, onGrabRoll, reduced]);

  const handleClick = useCallback(() => {
    if (suppressClickRef.current) {
      suppressClickRef.current = false;

      return;
    }

    onRoll?.();
  }, [onRoll]);

  const mathLine = waiting
    ? [formula, need].filter(Boolean).join(" · ")
    : need;

  return (
    <section
      data-testid="roll-prompt" data-mode={mode} className={`fs-roll-prompt${waiting ? " fs-roll-prompt--waiting" : mine ? " is-mine" : " fs-roll-prompt--gm"}`}
      aria-label={label}
    >
      {waiting ? (
        <div data-testid="roll-prompt-die" className="fs-roll-prompt__die" aria-hidden="true">
          <D20Emblem framed breathing size={20} />
        </div>
      ) : null}
      <div className="fs-roll-prompt__main">
        <div className="fs-roll-prompt__head">
          <h3 className="fs-roll-prompt__title">{reasonText ?? fallbackTitle}</h3>
          {reasonText && whoBadge ? (
            <span className="fs-roll-prompt__who" title={mode === "gm" ? `代${who}掷骰` : undefined}>
              {whoBadge}
            </span>
          ) : null}
        </div>
        {mathLine ? <p className="fs-roll-prompt__math">{mathLine}</p> : null}
        {basisText ? <RollBasis className="fs-roll-prompt__basis" text={basisText} /> : null}
      </div>
      {waiting ? (
        <span className="fs-thinking" role="status" title={`等${who}掷骰`} aria-label={`等${who}掷骰`}>
          <span data-testid="thinking-dots" className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span>
        </span>
      ) : (
        <div className="fs-roll-prompt__act">
          <D20ActionButton
            variant={primary ? "primary" : "secondary"}
            size="md"
            breathing={!loading}
            loading={loading}
            title={onGrabRoll ? "点击直接掷骰，长按拖出可手甩掷骰" : undefined}
            className={`fs-roll-prompt__btn${onGrabRoll ? " has-grab" : ""}`}
            onPointerDown={onGrabRoll ? handlePointerDown : undefined}
            onClick={handleClick}
          >
            掷 {formula}
          </D20ActionButton>
          {error}
        </div>
      )}
    </section>
  );
}
