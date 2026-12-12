import { useLayoutEffect, useContext, useSyncExternalStore, useMemo, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useReducedMotion } from "@fireside/ui";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import { RollCard } from "./RollCheck";
import {
  expandTrayDice,
  rollConditionText,
  rollVerdictOf,
  type RollData,
} from "./rollCheckModel";

import { RollStageController, type RollStageOverlayProps } from "./rollStageController";

export type { RollStagePhase, RollStageOverlayProps } from "./rollStageController";

export type { RollGrabPreview, RollStageEntry } from "../hooks/rollStageState";

interface FlightStyle extends CSSProperties {
  "--flight-from-x"?: string;
  "--flight-from-y"?: string;
  "--flight-from-scale"?: string;
}

interface RevealStyle extends CSSProperties {
  "--reveal-x": string;
  "--reveal-y": string;
}

interface AuraStyle extends CSSProperties {
  "--aura-x": string;
  "--aura-y": string;
}

function nonEmpty(value?: string): string | undefined {
  const trimmed = value?.trim();

  return trimmed && trimmed.length > 0 ? trimmed : undefined;
}

function buildBreakdownText(roll: RollData): string | null {
  if (roll.dice.length === 0) return null;
  const diceSum = roll.dice.reduce((sum, n) => sum + n, 0);
  const diff = roll.value - diceSum;

  if (roll.dice.length === 1 && diff === 0) return null;
  const left = roll.dice.join(" + ");

  if (diff > 0) return `${left} + ${String(diff)}`;

  if (diff < 0) return `${left} - ${String(Math.abs(diff))}`;

  return left;
}

/** Full-viewport ceremonial dice tray supporting auto-throws and press-and-hold wrist-flung 3D dice. */
export function RollStageOverlay(props: RollStageOverlayProps) {
  const sessionKey = props.grab ? props.grab.id : (props.entry?.id ?? "idle");

  if (!props.grab && !props.entry) return null;

  return <RollStageOverlayView key={sessionKey} {...props} />;
}

function RollStageOverlayView(props: RollStageOverlayProps) {
  const { entry, grab } = props;
  const reduced = useReducedMotion();
  const themeStyle = useContext(ThemeStyleContext);

  const [controller] = useState(() => new RollStageController(props, reduced, {
    width: typeof window === "undefined" ? 1280 : window.innerWidth,
    height: typeof window === "undefined" ? 800 : window.innerHeight,
  }));

  const stageRef = useRef<HTMLDivElement>(null);
  const canvasHostRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { controller.update(props, reduced); }, [controller, props, reduced]);
  useLayoutEffect(() => {
    if (stageRef.current && canvasHostRef.current) return controller.mount(stageRef.current, canvasHostRef.current);
  }, [controller]);
  const { phase, webglReady, poses, flightPlan, flightActive } = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);
  const { viewport: initialViewport, dieSize, initialSpecs, revealAnchor } = controller;
  const formula = entry?.roll.formula ?? grab?.formula ?? "1d20";
  const specs = useMemo(() => expandTrayDice(formula, entry?.roll.dice), [formula, entry?.roll.dice]);
  const verdict = entry ? rollVerdictOf(entry.roll) : { outcome: "neutral", label: null };
  const needText = rollConditionText(entry?.roll.target ?? grab?.target, entry?.roll.comparator ?? grab?.comparator);
  const breakdown = entry ? buildBreakdownText(entry.roll) : null;
  const secret = Boolean(entry?.roll.secret);
  const name = nonEmpty(entry?.actor) ?? nonEmpty(entry?.roll.actor) ?? nonEmpty(grab?.actor) ?? "有人";
  const reason = nonEmpty(entry?.roll.reason) ?? nonEmpty(grab?.reason);
  const roll = entry?.roll;

  const outcomeRevealed = phase === "revealed" || phase === "settling";

  const stageClasses = [
    "fs-roll-stage",
    `is-${phase}`,
    `is-${outcomeRevealed ? verdict.outcome : "neutral"}`,
    secret ? "is-hidden" : undefined,
  ].filter(Boolean).join(" ");

  const flightStyle: FlightStyle | undefined = flightPlan
    ? flightPlan.targetRect
      ? {
          left: `${String(flightPlan.targetRect.left)}px`,
          top: `${String(flightPlan.targetRect.top)}px`,
          width: `${String(flightPlan.targetRect.width)}px`,
          minHeight: `${String(flightPlan.targetRect.height)}px`,
          "--flight-from-x": `${String(flightPlan.fromX)}px`,
          "--flight-from-y": `${String(flightPlan.fromY)}px`,
          "--flight-from-scale": flightPlan.fromScale.toFixed(4),
        }
      : {
          "--flight-from-scale": flightPlan.fromScale.toFixed(4),
        }
    : undefined;

  const revealStyle: RevealStyle = {
    "--reveal-x": `${String(revealAnchor.x)}px`,
    "--reveal-y": `${String(revealAnchor.y)}px`,
  };

  const auraStyle: AuraStyle = {
    "--aura-x": `${String(revealAnchor.x)}px`,
    "--aura-y": `${String(revealAnchor.y)}px`,
  };

  const accessibleLabel = roll && outcomeRevealed
    ? `${name}${reason ? ` · ${reason}` : ""}，掷出 ${String(roll.value)}${verdict.label ? `，${verdict.label}` : ""}`
    : `${name}${reason ? ` · ${reason}` : ""}，${phase === "grabbed" ? "准备掷出" : "正在掷出"} ${formula}`;

  const hintText = phase === "grabbed"
    ? "甩动松手掷出 · Esc 取消"
    : phase === "rolling"
      ? (entry ? "点击跳过滚动" : "正在掷出…")
      : "点击屏幕收成卡片";

  const overlay = (
    <div
      ref={stageRef}
      data-testid="roll-stage" data-verdict={outcomeRevealed ? verdict.outcome : "neutral"} className={stageClasses}
      style={themeStyle}
      data-phase={phase}
      role="dialog"
      aria-modal="true"
      aria-label={accessibleLabel}
      tabIndex={-1}
      onClick={() => { controller.advance(); }}
    >
      <span className="fs-sr" role="status" aria-live="polite">{accessibleLabel}</span>
      <div className="fs-roll-stage__backdrop" aria-hidden="true">
        <div className="fs-roll-stage__frame" />
        <div className="fs-roll-stage__aura" style={auraStyle} />
      </div>

      {/* Top quiet check header */}
      <header className="fs-roll-stage__header" aria-hidden="true">
        <div className="fs-roll-stage__title-row">
          <span className="fs-roll-stage__actor">{name}</span>
          {reason ? <span className="fs-roll-stage__sep">·</span> : null}
          {reason ? <strong className="fs-roll-stage__reason">{reason}</strong> : null}
          {secret ? <span className="fs-roll-stage__secret">暗骰</span> : null}
        </div>
        <div className="fs-roll-stage__sub">
          <span className="fs-roll-stage__formula">{formula}</span>
          {needText ? <span className="fs-roll-stage__need">{needText}</span> : null}
        </div>
      </header>

      {/* Full-viewport persistent 3D WebGL dice canvas host */}
      <div
        ref={canvasHostRef}
        className={`fs-roll-stage__canvas${webglReady ? " is-ready" : ""}`}
        aria-hidden="true"
      />

      {/* Faceted DOM 3D fallback used only when WebGL2 is unavailable */}
      {!webglReady ? (
        <div className="fs-roll-stage__dom-layer" aria-hidden="true">
          {poses.map((pose) => {
            const spec = specs.at(pose.index) ?? initialSpecs.at(pose.index);
            const left = initialViewport.width / 2 + pose.x;
            const top = initialViewport.height / 2 + pose.y;
            const scale = 1 + pose.z / 520;
            const shadowScale = 1 + pose.z / 260;
            const shadowOpacity = 0.45 / (1 + pose.z / 170);
            const resolvedVal = spec?.value;

            const displayValue = spec && resolvedVal !== null && resolvedVal !== undefined && (pose.settled || pose.lockBlend > 0.65)
              ? (spec.kind === "D10T" ? String(resolvedVal * 10).padStart(2, "0") : String(resolvedVal))
              : phase === "grabbed"
                ? "?"
                : spec && spec.sides > 1
                  ? String(((Math.abs(Math.round((pose.rx + pose.ry) * 3)) + pose.index) % spec.sides) + 1)
                  : "?";

            return (
              <div
                key={pose.index}
                className="fs-roll-stage__dom-anchor"
                style={{ left: `${String(left)}px`, top: `${String(top)}px` }}
              >
                <span
                  className="fs-roll-stage__dom-shadow"
                  style={{
                    width: `${String(Math.round(dieSize * 1.05))}px`,
                    height: `${String(Math.round(dieSize * 1.05))}px`,
                    opacity: shadowOpacity,
                    transform: `translate(-50%, -50%) translate3d(${String(Math.round(pose.z * 0.16))}px, ${String(Math.round(pose.z * 0.22))}px, 0) scale(${shadowScale.toFixed(3)})`,
                  }}
                />
                <span
                  className="fs-roll-stage__dom-die"
                  style={{
                    width: `${String(dieSize)}px`,
                    height: `${String(dieSize)}px`,
                    transform: `translate(-50%, -50%) scale(${scale.toFixed(3)}) rotateX(${(pose.rx * 0.55).toFixed(2)}rad) rotateY(${(pose.ry * 0.55).toFixed(2)}rad) rotateZ(${(pose.rz * 0.45).toFixed(2)}rad)`,
                  }}
                >
                  {spec && spec.sides > 0 ? <small className="fs-roll-stage__dom-sides">D{spec.sides}</small> : null}
                  <strong className="fs-roll-stage__dom-val">{displayValue}</strong>
                </span>
              </div>
            );
          })}
        </div>
      ) : null}

      {/* Hero score & verdict reveal anchored away from settled dice */}
      {roll ? (
        <div
          className={`fs-roll-stage__reveal${phase === "revealed" ? " is-shown" : ""}`}
          style={revealStyle}
          aria-hidden="true"
        >
          {breakdown ? <div className="fs-roll-stage__breakdown">{breakdown}</div> : null}
          <div className="fs-roll-stage__total">{roll.value}</div>
          {verdict.label ? (
            <div className="fs-roll-stage__verdict">
              <span className="fs-roll-stage__verdict-label">{verdict.label}</span>
              {needText ? <span className="fs-roll-stage__verdict-need">{needText}</span> : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Phase 3 FLIP morphing card contracting straight into the target feed RollCard */}
      {phase === "settling" && flightPlan && roll ? (
        <div
          className={`fs-roll-stage__flight${flightPlan.targetRect ? " has-target" : " is-fallback"}${flightActive ? " is-flying" : ""}`}
          style={flightStyle}
          aria-hidden="true"
        >
          <RollCard roll={roll} actor={entry.actor} className="fs-roll-stage__card-inner" />
        </div>
      ) : null}

      <p className={`fs-roll-stage__hint${phase === "revealed" || phase === "grabbed" ? " is-ready" : ""}`} aria-hidden="true">
        {hintText}
      </p>
    </div>
  );

  if (typeof document === "undefined") return null;

  return createPortal(overlay, document.body);
}
