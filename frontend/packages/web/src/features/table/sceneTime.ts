export type SceneTimePhase = "dawn" | "day" | "dusk" | "night";

export interface SceneTimeView {
  phase: SceneTimePhase;
  position: number;
}

const PHASE_POSITIONS: Record<SceneTimePhase, number> = {
  dawn: 22,
  day: 50,
  dusk: 76,
  night: 94,
};

function phaseOf(value: string): SceneTimePhase {
  if (/黎明|拂晓|破晓|清晨|日出|卯时|辰时/u.test(value)) return "dawn";

  if (/黄昏|傍晚|日落|夕阳|酉时/u.test(value)) return "dusk";

  if (/子夜|午夜|深夜|夜晚|夜里|夜间|入夜|半夜|[一二三四五]更|[亥子丑寅]时/u.test(value)) return "night";

  if (/正午|中午|白昼|上午|下午|午后|[巳午未申]时/u.test(value)) return "day";

  return "night";
}

function clockMinutes(value: string): number | null {
  const match = /(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*([01]?\d|2[0-3])\s*(?:[:：]\s*([0-5]\d)|点|时)/u.exec(value);

  if (!match) return null;

  let hour = Number(match[2]);
  const minute = match[3] ? Number(match[3]) : 0;

  if (match[1] === "下午" && hour < 12) hour += 12;

  if ((match[1] === "傍晚" || match[1] === "晚上") && hour < 12) hour += 12;

  if (match[1] === "中午" && hour < 11) hour += 12;

  return hour * 60 + minute;
}

export function sceneTimeView(sceneTime: string): SceneTimeView {
  const value = sceneTime.trim();
  const phase = phaseOf(value);
  const minutes = clockMinutes(value);

  if (minutes === null) return { phase, position: PHASE_POSITIONS[phase] };

  const hour = minutes / 60;

  const clockPhase: SceneTimePhase = hour >= 5 && hour < 8
    ? "dawn"
    : hour >= 8 && hour < 17
      ? "day"
      : hour >= 17 && hour < 20
        ? "dusk"
        : "night";

  return { phase: clockPhase, position: Math.round((minutes / 1440) * 100) };
}
