import tokensData from "@fireside/theme/tokens.json" with { type: "json" };
import {
  MODULE_THEME_PRESETS,
  contrastRatio,
  moduleThemeVariables,
  type ModuleThemeSpec,
} from "@fireside/theme";
import { DieCanvas, type DieSides } from "@fireside/play-ui";
import {
  Banner,
  Button,
  Disclosure,
  Icon,
  MotionCard,
  MotionReveal,
  Segmented,
  SurfaceTray,
  Tag,
  ThemeScope,
  useReducedMotion,
} from "@fireside/ui";
import { useEffect, useState, type CSSProperties } from "react";

function randomFace(sides: DieSides): number {
  return Math.floor(Math.random() * sides) + 1;
}

type MotionSpeed = "real" | "compare";

const MOTION_DURATION_MS: Record<MotionSpeed, number> = {
  real: 620,
  compare: 1150,
};

type MotionLabStyle = CSSProperties & {
  "--wb-motion-dur"?: string;
};

function parseCubicBezier(value: string): readonly [number, number, number, number] | null {
  const match = /cubic-bezier\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)/.exec(value);

  if (!match) return null;
  const nums = [Number(match[1]), Number(match[2]), Number(match[3]), Number(match[4])] as const;

  if (nums.some((n) => Number.isNaN(n))) return null;

  return nums;
}

function EasingSparkline({ value }: { readonly value: string }) {
  const pts = parseCubicBezier(value);

  if (!pts) return null;
  const [x1, y1, x2, y2] = pts;
  const x0 = 4;
  const w = 36;
  const y0 = 28;
  const h = 20;
  const cx1 = (x0 + x1 * w).toFixed(1);
  const cy1 = (y0 - y1 * h).toFixed(1);
  const cx2 = (x0 + x2 * w).toFixed(1);
  const cy2 = (y0 - y2 * h).toFixed(1);
  const path = `M ${String(x0)} ${String(y0)} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${String(x0 + w)} ${String(y0 - h)}`;

  return (
    <svg className="wb-motion-spark" viewBox="0 0 44 32" width={44} height={32} aria-hidden="true">
      <line x1={x0} y1={y0 - h} x2={x0 + w} y2={y0 - h} className="wb-motion-spark-guide" />
      <line x1={x0} y1={y0} x2={x0 + w} y2={y0} className="wb-motion-spark-guide" />
      <line x1={x0} y1={y0} x2={x0 + w} y2={y0 - h} className="wb-motion-spark-linear" />
      <path d={path} className="wb-motion-spark-curve" />
      <circle cx={x0} cy={y0} r={1.8} className="wb-motion-spark-dot" />
      <circle cx={x0 + w} cy={y0 - h} r={1.8} className="wb-motion-spark-dot" />
    </svg>
  );
}

interface ColorTokenEntry {
  readonly name: string;
  readonly value: { readonly night: string };
  readonly usage: string;
}

// SAFETY: tokens.json is the theme package's build-time contract; every color token entry carries name, value.night and usage.
const COLOR_TOKENS = tokensData.color.tokens as readonly ColorTokenEntry[];

const COLOR_SECTIONS: readonly { readonly title: string; readonly match: (name: string) => boolean }[] = [
  {
    title: "表面与景深层（Surfaces）",
    match: (n) => n.startsWith("bg-") || n === "on-inverse" || n === "scrim" || n === "selection" || n.startsWith("art-") || n.startsWith("on-art"),
  },
  {
    title: "炉火强调与线框（Hearth Accent & Lines）",
    match: (n) => n.startsWith("accent") || n === "on-accent" || n === "focus" || n === "fire" || n === "brass" || n.startsWith("line") || n.startsWith("text"),
  },
  {
    title: "状态与私密层（Semantic & Private）",
    match: (n) => n.startsWith("success") || n.startsWith("danger") || n.startsWith("warning") || n.startsWith("crit-") || n.startsWith("private"),
  },
  {
    title: "座位色、牌桌幕布与纸面审阅（Seats, Stage & Paper Review）",
    match: (n) => n.startsWith("seat-") || n === "on-seat" || n.startsWith("stage-") || n.startsWith("paper") || n.startsWith("review-"),
  },
];

const SURFACE_NAMES = {
  "bg-base": "画布", "bg-panel": "托盘", "bg-raised": "卡片", "bg-overlay": "浮层",
} satisfies Readonly<Record<string, string>>;

const THEME_ACCENT_NAMES = {
  accent: "主操作", fire: "氛围光", brass: "细节色",
} satisfies Readonly<Record<string, string>>;

const PRESET_BAR_TOKENS = ["bg-base", "bg-panel", "bg-raised", "bg-overlay", "accent", "fire", "brass"] as const;

// The background token each foreground token is contrasted against.
const CONTRAST_BACKGROUNDS = new Map(Object.entries({
  text: "bg-raised", "text-2": "bg-raised", "text-3": "bg-raised", "accent-ink": "bg-raised", brass: "bg-raised",
  "on-accent": "accent", "on-inverse": "bg-inverse", "line-control": "bg-raised",
  success: "success-soft", warning: "warning-soft", danger: "danger-soft",
  "crit-success": "crit-success-soft", "crit-fail": "crit-fail-soft", private: "private-soft",
  "paper-ink": "paper", "paper-dim": "paper", "paper-muted": "paper",
  "review-vermilion": "paper", "review-conflict-green": "paper", "review-edit": "paper",
} satisfies Record<string, string>));

// Role labels for the spacing and corner tokens shown in the scales below.
const SPACING_ROLES = new Map(Object.entries({
  "space-1": "图文", "space-2": "同行", "space-3": "字段", "space-4": "卡片", "space-6": "分组", "space-8": "章节",
} satisfies Record<string, string>));

const CORNER_ROLES = new Map(Object.entries({
  "radius-xs": "小标记", "radius-sm": "控件", "radius-md": "卡片", "radius-lg": "弹层",
} satisfies Record<string, string>));

export function TokensView({
  theme,
  onSelectTheme,
}: {
  readonly theme: ModuleThemeSpec;
  readonly onSelectTheme?: (themeId: string) => void;
}) {
  const overrides = moduleThemeVariables(theme);
  const colors = Object.fromEntries(COLOR_TOKENS.map((token) => [token.name, overrides[`--${token.name}`] ?? token.value.night]));
  const reducedMotion = useReducedMotion();
  const [motionRunKey, setMotionRunKey] = useState(1);
  const [motionLoop, setMotionLoop] = useState(false);
  const [motionSpeed, setMotionSpeed] = useState<MotionSpeed>("compare");
  const [forceMotion, setForceMotion] = useState(false);
  const [staggerKey, setStaggerKey] = useState(1);
  const [dieSides, setDieSides] = useState<DieSides>(10);
  const [dieValue, setDieValue] = useState(10);
  const [dieRun, setDieRun] = useState(1);

  const durationMs = MOTION_DURATION_MS[motionSpeed];
  const canAnimate = !reducedMotion || forceMotion;

  useEffect(() => {
    if (!motionLoop || !canAnimate) return;

    const id = window.setInterval(() => {
      setMotionRunKey((k) => k + 1);
    }, durationMs + 950);

    return () => {
      window.clearInterval(id);
    };
  }, [motionLoop, canAnimate, durationMs]);

  const replayMotion = () => {
    if (reducedMotion && !forceMotion) {
      setForceMotion(true);
    }

    setMotionRunKey((k) => k + 1);
  };

  const replayStagger = () => {
    if (reducedMotion && !forceMotion) {
      setForceMotion(true);
    }

    setStaggerKey((k) => k + 1);
  };

  const rollDemoDie = (sides: DieSides) => {
    setDieSides(sides);
    setDieValue(randomFace(sides));
    setDieRun((n) => n + 1);
  };

  const labStyle: MotionLabStyle = {
    "--wb-motion-dur": `${String(durationMs)}ms`,
  };

  return (
    <div>
      <div className="wb-section-head">
        <div>
          <h1>设计令牌</h1>
        </div>
      </div>

      <section className="wb-token-group">
        <div className="wb-everyday-head">
          <div>
            <h2>日常用色</h2>
            <p className="wb-lead">{tokensData.color.note}</p>
          </div>
          <span className="wb-everyday-active">
            <span className="wb-preset-dots" aria-hidden="true">
              <i style={{ background: "var(--accent)" }} />
              <i style={{ background: "var(--fire)" }} />
              <i style={{ background: "var(--brass)" }} />
            </span>
            <strong>{theme.name}</strong>
            <small>{theme.tagline}</small>
          </span>
        </div>

        <div className="wb-everyday-palette">
          <div className="wb-palette-group">
            <small className="wb-palette-caption">微染表面（4 层）</small>
            <div className="wb-surface-scale wb-surface-scale--4">
              {Object.entries(SURFACE_NAMES).map(([name, label]) => (
                <div key={name}>
                  <i aria-hidden="true" style={{ backgroundColor: `var(--${name})` }} />
                  <strong>{label}</strong><code>{colors[name]}</code>
                </div>
              ))}
            </div>
          </div>

          <div className="wb-palette-group">
            <small className="wb-palette-caption">主题主辅色（3 色）</small>
            <div className="wb-surface-scale wb-surface-scale--3">
              {Object.entries(THEME_ACCENT_NAMES).map(([name, label]) => (
                <div key={name}>
                  <i aria-hidden="true" style={{ backgroundColor: `var(--${name})` }} />
                  <strong>{label}</strong><code>{colors[name]}</code>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="wb-preset-switcher" role="group" aria-label="切换预设主题预览">
          {MODULE_THEME_PRESETS.map((preset) => {
            const active = preset.id === theme.id;

            return (
              <ThemeScope key={preset.id} theme={preset}>
                <Button
                  variant="ghost"
                  className="wb-preset-card"
                  aria-pressed={active}
                  onClick={() => {
                    onSelectTheme?.(preset.id);
                  }}
                >
                  <div className="wb-preset-card-top">
                    <strong>{preset.name}</strong>
                    <span className="wb-preset-dots" aria-hidden="true">
                      <i style={{ background: "var(--accent)" }} />
                      <i style={{ background: "var(--fire)" }} />
                      <i style={{ background: "var(--brass)" }} />
                    </span>
                  </div>
                  <small className="wb-preset-tagline">{preset.tagline}</small>
                  <span className="wb-preset-mini-bar" aria-hidden="true">
                    {PRESET_BAR_TOKENS.map((tok) => (
                      <i key={tok} style={{ background: `var(--${tok})` }} />
                    ))}
                  </span>
                </Button>
              </ThemeScope>
            );
          })}
        </div>
      </section>

      <div className="wb-scale-pair">
        <section className="wb-token-group">
          <h2>常用间距</h2>
          <div className="wb-spacing-scale">
            {tokensData.spacing.tokens.filter(({ name }) => SPACING_ROLES.has(name)).map(({ name, value }) => (
              <div key={name} title={`--${name}`}>
                <i aria-hidden="true" style={{ height: `var(--${name})` }} />
                <code>{value}</code><small>{SPACING_ROLES.get(name)}</small>
              </div>
            ))}
          </div>
        </section>
        <section className="wb-token-group">
          <h2>常用圆角</h2>
          <div className="wb-corner-scale">
            {tokensData.radius.tokens.filter(({ name }) => CORNER_ROLES.has(name)).map(({ name, value }) => (
              <div key={name} title={`--${name}`}>
                <i aria-hidden="true" style={{ borderRadius: `var(--${name})` }} />
                <code>{value}</code><small>{CORNER_ROLES.get(name)}</small>
              </div>
            ))}
          </div>
          <p className="wb-scale-note">嵌套托盘的外圆角等于内卡圆角加内边距。</p>
        </section>
      </div>
      <Disclosure className="wb-palette-details" label={`完整色表（${String(COLOR_TOKENS.length)}）`}>
        {COLOR_SECTIONS.map((section) => (
          <section key={section.title} className="wb-token-group">
            <h2>{section.title}</h2>
            <div className="wb-swatch-grid">
              {COLOR_TOKENS.filter(({ name }) => section.match(name)).map((token) => {
                const hex = colors[token.name];
                const backdrop = CONTRAST_BACKGROUNDS.get(token.name);

                return (
                  <div key={token.name} className="wb-token-card">
                    <div className="wb-token-preview" style={{ background: `var(--${token.name})` }} />
                    <div className="wb-token-info">
                      <code>--{token.name}</code>
                      <span>{hex}</span>
                      <small>{token.usage}</small>
                      {backdrop && hex.length === 7 && colors[backdrop].length === 7 ? (
                        <small>与 {backdrop} 的对比度 {contrastRatio(hex, colors[backdrop]).toFixed(1)}:1</small>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        ))}
      </Disclosure>

      {/* Typography */}
      <section className="wb-token-group">
        <h2>字号与行高</h2>
        <p className="wb-lead">
          中文 {tokensData.type.families.chinese} · 英文 {tokensData.type.families.english} · 等宽 {tokensData.type.families["mono-face"]}
        </p>
        <div className="wb-type-stack">
          {tokensData.type.groups.flatMap((group) =>
            group.styles.map((spec) => (
              <MotionCard key={`${group.name}-${spec.name}`} interactive={false} className="wb-type-row">
                <div>
                  <Tag>{group.name}</Tag>
                  <code style={{ display: "block", marginTop: "var(--space-1)" }}>{spec.name}</code>
                  <small>
                    {spec.fontSize} / {spec.lineHeight} · w{spec.fontWeight}
                  </small>
                </div>
                <div>
                  <div
                    style={{
                      font: `var(--type-${spec.name})`,
                      letterSpacing: "letterSpacing" in spec ? spec.letterSpacing : undefined,
                    }}
                  >
                    {spec.sample}
                  </div>
                  <small style={{ display: "block", marginTop: "var(--space-1)" }}>{spec.usage}</small>
                </div>
              </MotionCard>
            )),
          )}
        </div>
      </section>

      <section className="wb-token-group">
        <h2>阴影</h2>
        <div className="wb-shadow-grid" style={{ marginTop: "var(--space-6)" }}>
          {tokensData.shadow.tokens.map((item) => (
            <div
              key={item.name}
              style={{
                padding: "var(--space-4)",
                borderRadius: "var(--radius-md)",
                background: "var(--bg-raised)",
                border: "1px solid var(--line)",
                boxShadow: `var(--${item.name})`,
              }}
            >
              <code>--{item.name}</code>
              <small style={{ display: "block", marginTop: "var(--space-1)" }}>{item.usage}</small>
            </div>
          ))}
        </div>
      </section>

      <section className={`wb-token-group wb-motion-lab${forceMotion ? " is-force-motion" : ""}`} style={labStyle}>
        <div className="wb-section-head" style={{ marginBottom: "var(--space-2)" }}>
          <div>
            <h2>动效实验室（Motion Lab）</h2>
            <p className="wb-lead">{tokensData.motion.note}</p>
          </div>
          <div className="wb-row">
            <Button size="sm" variant="primary" onClick={replayMotion}>
              <Icon name="play" size={14} />
              重播缓动对比
            </Button>
            <Button
              size="sm"
              onClick={() => {
                if (reducedMotion && !forceMotion) setForceMotion(true);
                setMotionLoop((v) => !v);
              }}
            >
              {motionLoop && canAnimate ? "暂停循环" : "开启循环"}
            </Button>
            <Button size="sm" onClick={replayStagger}>
              <Icon name="refresh" size={14} />
              重播错峰入场
            </Button>
          </div>
        </div>

        {reducedMotion && !forceMotion ? (
          <Banner tone="warning">
            <div className="wb-row" style={{ justifyContent: "space-between", width: "100%" }}>
              <span>检测到系统已开启「减少动态效果（prefers-reduced-motion）」，全局过渡与动画已按无障碍规范暂停。</span>
              <Button
                size="sm"
                onClick={() => {
                  setForceMotion(true);
                  setMotionRunKey((k) => k + 1);
                }}
              >
                仅在此实验区预览动效
              </Button>
            </div>
          </Banner>
        ) : null}

        <div className="wb-motion-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <div className="wb-motion-card-head">
              <div>
                <h3>缓动曲线实时对比</h3>
                <small>虚线为终点参考线，点击任意轨道可立即同步重播</small>
              </div>
              <Segmented<MotionSpeed>
                aria-label="对比播放速度"
                value={motionSpeed}
                onChange={(next) => {
                  setMotionSpeed(next);
                  setMotionRunKey((k) => k + 1);
                }}
                options={[
                  { value: "compare", label: "慢放 1.15s" },
                  { value: "real", label: "实速 0.62s" },
                ]}
              />
            </div>

            <div className="wb-motion-list">
              {tokensData.easing.tokens.map((curve) => (
                <div key={curve.name} className="wb-motion-item">
                  <div className="wb-motion-item-meta">
                    <div className="wb-motion-item-title">
                      <EasingSparkline value={curve.value} />
                      <div>
                        <code>--{curve.name}</code>
                        <span className="wb-motion-formula">{curve.value}</span>
                      </div>
                    </div>
                    <small>{curve.usage}</small>
                  </div>
                  <Button
                    variant="ghost"
                    className="wb-motion-track"
                    onClick={replayMotion}
                    aria-label={`重播 --${curve.name} 缓动曲线对比`}
                    title="点击同步重播全部曲线"
                  >
                    <span className="wb-motion-lane">
                      <span className="wb-motion-start" aria-hidden="true" />
                      <span className="wb-motion-finish" aria-hidden="true" />
                      <span
                        key={`trail-${String(motionRunKey)}`}
                        className="wb-motion-trail"
                        style={{ animationTimingFunction: `var(--${curve.name})` }}
                        aria-hidden="true"
                      />
                      <span
                        key={`puck-${String(motionRunKey)}`}
                        className="wb-motion-carrier"
                        style={{ animationTimingFunction: `var(--${curve.name})` }}
                        aria-hidden="true"
                      >
                        <span className="wb-motion-puck" />
                      </span>
                    </span>
                  </Button>
                </div>
              ))}
            </div>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>嵌套托盘 · 模糊聚焦与瞬时光晕（Blur & Bloom）</h3>
            <SurfaceTray key={staggerKey}>
              {["模糊聚焦浮现 · blur + bloom", "同心内卡升起 · rise + step 1", "克制黑曜石内卡 · rise + step 2"].map((label, idx) => (
                <MotionReveal key={label} variant={idx === 0 ? "blur" : "rise"} delayIndex={idx}>
                  <MotionCard bloom={idx === 0} style={{ padding: "var(--space-3) var(--space-4)" }}>
                    <strong style={{ fontSize: 13.5 }}>{label}</strong>
                    <small style={{ display: "block", marginTop: 2 }}>
                      外圆角随内卡圆角和托盘边距计算。
                    </small>
                  </MotionCard>
                </MotionReveal>
              ))}
            </SurfaceTray>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>3D 多面体掷骰与落定回弹（Die Settle）</h3>
            <div style={{ display: "grid", placeItems: "center", padding: "var(--space-2) 0" }}>
              <DieCanvas sides={dieSides} value={dieValue} rolling replayKey={dieRun} size={164} inspectable />
            </div>
            <div className="wb-row" style={{ justifyContent: "center" }}>
              {([4, 6, 8, 10, 12, 20] as const).map((sides) => (
                <Button
                  key={sides}
                  size="sm"
                  variant={sides === dieSides ? "primary" : undefined}
                  onClick={() => {
                    rollDemoDie(sides);
                  }}
                >
                  掷 D{sides}
                </Button>
              ))}
            </div>
            <small style={{ textAlign: "center" }}>
              按住拖动或使用方向键查看各面，松开后回到掷出的点数。
            </small>
          </MotionCard>
        </div>
      </section>
    </div>
  );
}
