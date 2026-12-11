import { launchTransitionVars, type LaunchOrigin, type LaunchTransitionPhase } from "./launchTransition";

export interface LaunchTransitionOverlayProps {
  phase: LaunchTransitionPhase;
  origin: LaunchOrigin;
  /** Optional subtle caption shown if the transition holds while waiting for the server. */
  holdLabel?: string;
}

/** Pure-CSS concentric circular curtain and theme-fire ring expanding from the clicked launch origin. */
export function LaunchTransitionOverlay({
  phase,
  origin,
  holdLabel = "正在落座开局…",
}: LaunchTransitionOverlayProps) {
  const style = launchTransitionVars(origin);

  return (
    <div
      data-testid="launch-curtain" className={`fs-launch-curtain is-${phase}`}
      style={style}
      aria-hidden={phase === "revealing" ? true : undefined}
    >
      <div className="fs-launch-curtain__disk" aria-hidden="true" />
      {/* A single expanding ring accompanies entry. */}
      <div data-testid="launch-curtain-fire" className="fs-launch-curtain__fire" aria-hidden="true" />
      {phase === "holding" ? (
        <div className="fs-launch-curtain__hold" role="status">
          <span>{holdLabel}</span>
        </div>
      ) : null}
    </div>
  );
}
