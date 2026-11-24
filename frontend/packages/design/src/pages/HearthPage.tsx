import {
  MOCK_ACTIVE_GAMES,
  MOCK_MODULES,
} from "@fireside/mock";
import type { ModuleThemeSpec } from "@fireside/theme";
import { Button, DieIcon, Icon, MotionCard, MotionReveal, SurfaceTray, Tag, ThemeScope, Toggle } from "@fireside/ui";
import { useState, type CSSProperties } from "react";

export interface HearthPageProps {
  resolveTheme: (moduleId: string) => ModuleThemeSpec;
  onResumeGame: (moduleId: string) => void;
  onOpenModule: (moduleId: string) => void;
  onStartModule: (moduleId: string) => void;
  onOpenCatalog: () => void;
}

export function HearthPage({
  resolveTheme,
  onResumeGame,
  onOpenModule,
  onStartModule,
  onOpenCatalog,
}: HearthPageProps) {
  const [focusMode, setFocusMode] = useState(false);

  const activeGames = MOCK_ACTIVE_GAMES.filter((g) => g.status === "active");
  const current = activeGames[0] ?? MOCK_ACTIVE_GAMES[0];
  const others = MOCK_ACTIVE_GAMES.filter((g) => g.id !== current.id);
  const currentModule = MOCK_MODULES.find((m) => m.id === current.moduleId) ?? MOCK_MODULES[0];
  const heroArt = currentModule.backdrop;

  return (
    <main className="fs2-page">
      <header className="fs2-page-head">
        <div className="fs2-page-head-meta">
          <h1>我的牌桌</h1>
          <span className="fs2-page-head-sub">{activeGames.length} 局进行中</span>
        </div>
        <Button onClick={onOpenCatalog}>
          <Icon name="plus" size={16} />
          开一局
        </Button>
      </header>

      <section className="fs2-hearth-spread" aria-label="继续进行中的一局">
        <MotionReveal variant="dramatic" delayIndex={0}>
          <article className="wb-hero-poster">
            <div className="wb-hero-art" aria-hidden="true">
              {heroArt ? <img className="fs-motion-breathe" src={heroArt} alt="" /> : null}
            </div>
            <header className="wb-hero-top">
              <span className="wb-live-pill">进行中 · {current.mySeatName}</span>
              <span className="wb-hero-meta-chip">
                {currentModule.ruleSystem} · {current.eventCount} 条记录 · {current.updatedLabel}
              </span>
            </header>
            <div className="wb-hero-copy">
              {currentModule.series ? <span className="wb-hero-series">{currentModule.series}</span> : null}
              <h2>{currentModule.title}</h2>
              <p className="wb-hero-scene">
                <span>{current.sceneTitle}</span>
                <span aria-hidden="true">·</span>
                <span>{current.turnHint}</span>
              </p>
            </div>
            <footer className="wb-hero-footer">
              <div className="wb-hero-quote">
                <strong>{current.lastSpeaker}</strong>
                <p>「{current.lastLine}」</p>
              </div>
              <Button
                variant="primary"
                size="lg"
                onClick={() => {
                  onResumeGame(currentModule.id);
                }}
              >
                继续这一局
                <Icon name="arrow" size={17} />
              </Button>
            </footer>
          </article>
        </MotionReveal>

        {/* 仅对多条目组合使用黑曜石嵌套托盘 */}
        <MotionReveal variant="rise" delayIndex={1}>
          <SurfaceTray aria-label="桌上近况">
            {focusMode ? (
              <div className="fs2-tray-notice fs-motion-fade">仅保留待办检定</div>
            ) : null}

            {current.pendingCheck ? (
              <MotionCard
                bloom={focusMode}
                className="fs2-tray-row is-clickable"
                onClick={() => {
                  onResumeGame(currentModule.id);
                }}
              >
                <span className="fs2-row-icon-circle is-accent">
                  <DieIcon sides={currentModule.ruleDie} size={19} />
                </span>
                <div className="fs2-tray-row-body">
                  <div className="fs2-tray-row-head">
                    <strong>{current.pendingCheck.seatName}</strong>
                    <Tag tone="accent">待检定</Tag>
                  </div>
                  <p className="fs2-tray-row-sub">{current.pendingCheck.reason}</p>
                </div>
                <span className="fs2-tray-time">现在</span>
              </MotionCard>
            ) : null}

            {!focusMode ? (
              <>
                <MotionReveal variant="blur" delayIndex={0}>
                  <MotionCard interactive={false} style={{ padding: "var(--space-4) var(--space-4)" }}>
                    <div className="wb-row" style={{ justifyContent: "space-between", marginBottom: "var(--space-2)" }}>
                      <strong style={{ fontSize: 13.5, fontWeight: 600 }}>在场人物</strong>
                      <small>{currentModule.cast.length} 位</small>
                    </div>
                    <div className="wb-cast-row">
                      {currentModule.cast.map((member) => {
                        const src = member.portrait;
                        return (
                          <div
                            key={member.id}
                            className="wb-cast-chip"
                            style={{ "--seat": `var(--seat-${String(member.seatIndex)})` } as CSSProperties}
                          >
                            <span className="wb-avatar">
                              {src ? <img src={src} alt={member.name} /> : member.name.slice(0, 1)}
                            </span>
                            <small>{member.name}</small>
                          </div>
                        );
                      })}
                    </div>
                  </MotionCard>
                </MotionReveal>

                <MotionReveal variant="blur" delayIndex={1}>
                  <MotionCard interactive={false} style={{ padding: "var(--space-4) var(--space-4)" }}>
                    <div className="wb-row" style={{ justifyContent: "space-between", marginBottom: "var(--space-2)" }}>
                      <strong style={{ fontSize: 13.5, fontWeight: 600 }}>当前目标</strong>
                      <small>
                        {current.goals.filter((g) => g.done).length}/{current.goals.length}
                      </small>
                    </div>
                    <ul className="wb-goal-list">
                      {current.goals.map((goal) => (
                        <li key={goal.text} className={goal.done ? "is-done" : undefined}>
                          <span className="wb-goal-dot" aria-hidden="true">
                            {goal.done ? <Icon name="check" size={10} /> : null}
                          </span>
                          <span>{goal.text}</span>
                        </li>
                      ))}
                    </ul>
                  </MotionCard>
                </MotionReveal>
              </>
            ) : null}

            <MotionCard interactive={false} className="fs2-focus-bar">
              <div className="fs2-focus-bar-left">
                <span className="fs2-row-icon-circle" style={{ width: 32, height: 32 }}>
                  <Icon name="flame" size={15} />
                </span>
                <strong style={{ fontSize: 14, fontWeight: 600 }}>专注</strong>
                {focusMode ? (
                  <span className="fs-bloom-pill">
                    <span className="fs2-stacked-dots">
                      {currentModule.cast.map((member) => {
                        const src = member.portrait;
                        return (
                          <span
                            key={member.id}
                            className="fs2-stacked-dot"
                            style={{ "--seat": `var(--seat-${String(member.seatIndex)})` } as CSSProperties}
                          >
                            {src ? <img src={src} alt="" /> : member.name.slice(0, 1)}
                          </span>
                        );
                      })}
                    </span>
                    <small style={{ color: "var(--text)", fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                      {currentModule.cast.length}
                    </small>
                  </span>
                ) : null}
              </div>
              <Toggle checked={focusMode} onChange={setFocusMode} />
            </MotionCard>
          </SurfaceTray>
        </MotionReveal>
      </section>

      {others.length > 0 ? (
        <section aria-label="其他对局">
          <div className="fs2-section-title">
            <h2>其他对局</h2>
          </div>
          <SurfaceTray>
            {others.map((game, idx) => {
              const mod = MOCK_MODULES.find((m) => m.id === game.moduleId) ?? MOCK_MODULES[0];
              const avatar = mod.cast[0].portrait;
              return (
                <MotionReveal key={game.id} variant="blur" delayIndex={idx}>
                  <MotionCard
                    className="fs2-tray-row is-clickable"
                    onClick={() => {
                      onResumeGame(game.moduleId);
                    }}
                  >
                    <span
                      className="wb-avatar"
                      style={{
                        width: 40,
                        height: 40,
                        "--seat": `var(--seat-${String(game.mySeatIndex)})`,
                      } as CSSProperties}
                    >
                      {avatar ? <img src={avatar} alt={game.mySeatName} /> : game.mySeatName.slice(0, 1)}
                    </span>
                    <div className="fs2-tray-row-body">
                      <div className="fs2-tray-row-head">
                        <strong>{game.title}</strong>
                        <Tag>{game.status === "ended" ? "已结束 · 回看" : `扮演 ${game.mySeatName}`}</Tag>
                      </div>
                      <p className="fs2-tray-row-sub">
                        {game.lastSpeaker}：{game.lastLine}
                      </p>
                    </div>
                    <span className="fs2-tray-time">{game.updatedLabel}</span>
                  </MotionCard>
                </MotionReveal>
              );
            })}
          </SurfaceTray>
        </section>
      ) : null}

      <section aria-label="发现模组">
        <div className="fs2-section-title">
          <h2>发现模组</h2>
          <Button variant="ghost" size="sm" onClick={onOpenCatalog}>
            逛模组馆
            <Icon name="arrow" size={15} />
          </Button>
        </div>
        <div className="fs2-catalog-grid">
          {MOCK_MODULES.map((mod, idx) => {
            const theme = resolveTheme(mod.id);
            const coverBg = mod.backdrop;
            return (
              <MotionReveal key={mod.id} variant="rise" delayIndex={idx}>
                <ThemeScope theme={theme} style={{ height: "100%" }}>
                  <MotionCard className="fs2-book-card">
                    <div
                      className="fs2-book-cover"
                      role="button"
                      tabIndex={0}
                      onClick={() => {
                        onOpenModule(mod.id);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          onOpenModule(mod.id);
                        }
                      }}
                    >
                      {coverBg ? <img className="is-bg" src={coverBg} alt="" /> : null}
                      <div className="fs2-book-cover-meta">
                        <span className="fs2-theme-dot-chip">
                          <i aria-hidden="true" />
                          {mod.genre}
                        </span>
                        <Tag>{mod.ruleSystem}</Tag>
                      </div>
                      <div className="fs2-book-cover-title">
                        {mod.series ? <small>{mod.series}</small> : null}
                        <h3>{mod.title}</h3>
                      </div>
                    </div>
                    <div className="fs2-book-body">
                      <p>{mod.summary}</p>
                      <footer className="fs2-book-foot">
                        <small>
                          {mod.playersRange} · {mod.duration}
                        </small>
                        <div className="wb-row" style={{ gap: "var(--space-2)" }}>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              onOpenModule(mod.id);
                            }}
                          >
                            详情
                          </Button>
                          <Button
                            size="sm"
                            onClick={() => {
                              onStartModule(mod.id);
                            }}
                          >
                            入座
                            <Icon name="arrow" size={13} />
                          </Button>
                        </div>
                      </footer>
                    </div>
                  </MotionCard>
                </ThemeScope>
              </MotionReveal>
            );
          })}
        </div>
      </section>
    </main>
  );
}
