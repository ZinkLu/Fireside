import { MOCK_MODULES } from "@fireside/mock";
import type { ModuleThemeSpec } from "@fireside/theme";
import { Button, EmptyState, Icon, MotionCard, MotionReveal, SearchField, SurfaceTray, Tag, ThemeScope } from "@fireside/ui";
import { useState, type CSSProperties } from "react";

export interface CatalogPageProps {
  selectedModuleId: string | null;
  wantedIds: readonly string[];
  onToggleWant: (moduleId: string) => void;
  resolveTheme: (moduleId: string) => ModuleThemeSpec;
  onSelectModule: (moduleId: string | null) => void;
  onStartModule: (moduleId: string) => void;
}

const FILTERS = [
  { id: "all", label: "全部" },
  ...Array.from(new Set(MOCK_MODULES.flatMap(mod => mod.tags)), tag => ({ id: `tag:${tag}`, label: tag })),
  { id: "wanted", label: "想玩" },
];

export function CatalogPage({
  selectedModuleId,
  wantedIds,
  onToggleWant,
  resolveTheme,
  onSelectModule,
  onStartModule,
}: CatalogPageProps) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");

  if (selectedModuleId) {
    const mod = MOCK_MODULES.find((m) => m.id === selectedModuleId) ?? MOCK_MODULES[0];
    const theme = resolveTheme(mod.id);
    const wanted = wantedIds.includes(mod.id);
    const backdrop = mod.backdrop;

    return (
      <main className="fs2-page">
        <button
          type="button"
          className="fs2-back-btn"
          onClick={() => {
            onSelectModule(null);
          }}
        >
          <Icon name="back" size={15} />
          返回模组馆
        </button>

        <ThemeScope theme={theme}>
          <MotionReveal variant="dramatic">
            <section className="fs2-detail-hero" style={{ marginBottom: "var(--space-8)" }}>
              <div className="fs2-detail-hero-bg" aria-hidden="true">
                {backdrop ? <img className="fs-motion-breathe" src={backdrop} alt="" /> : null}
              </div>
              <div className="wb-row" style={{ marginBottom: "var(--space-3)" }}>
                <span className="fs2-theme-dot-chip">
                  <i aria-hidden="true" />
                  {theme.name}
                </span>
                <Tag>{mod.ruleSystem}</Tag>
                <Tag>{mod.playersRange}</Tag>
                <Tag>{mod.duration}</Tag>
              </div>
              {mod.series ? (
                <span className="wb-hero-series" style={{ marginBottom: 2 }}>
                  {mod.series}
                </span>
              ) : null}
              <h1>{mod.title}</h1>
              <p className="fs2-detail-opening">{mod.summary}</p>
              <div className="wb-row">
                <Button
                  variant="primary"
                  size="lg"
                  onClick={() => {
                    onStartModule(mod.id);
                  }}
                >
                  选角入座
                  <Icon name="arrow" size={17} />
                </Button>
                <Button
                  size="lg"
                  aria-pressed={wanted}
                  onClick={() => {
                    onToggleWant(mod.id);
                  }}
                >
                  <Icon name="bookmark" size={16} weight={wanted ? "fill" : "regular"} />
                  {wanted ? "已加入想玩" : "加入想玩"}
                </Button>
              </div>
            </section>
          </MotionReveal>

          <section style={{ marginBottom: 36 }}>
            <div className="fs2-section-title" style={{ marginTop: 0 }}>
              <h2>登场人物</h2>
              <small>玩家与 NPC 都可以由真人或 AI 扮演</small>
            </div>
            <SurfaceTray>
              <div className="fs2-cast-grid">
                {mod.cast.map((person, idx) => {
                  const src = person.portrait;
                  return (
                    <MotionReveal key={person.id} variant="blur" delayIndex={idx}>
                      <MotionCard interactive={false} className="fs2-cast-card">
                        <span
                          className="fs2-cast-portrait"
                          style={{ "--seat": `var(--seat-${String(person.seatIndex)})` } as CSSProperties}
                        >
                          {src ? <img src={src} alt={person.name} /> : person.name.slice(0, 1)}
                        </span>
                        <div style={{ minWidth: 0 }}>
                          <div className="wb-row" style={{ gap: "var(--space-2)", marginBottom: "var(--space-1)" }}>
                            <strong style={{ fontFamily: "var(--font-display)", fontSize: 15.5 }}>
                              {person.name}
                            </strong>
                            <Tag>{person.role === "npc" ? "关键 NPC" : "可选"}</Tag>
                          </div>
                          <small style={{ display: "block", marginBottom: "var(--space-1)" }}>{person.title}</small>
                          <p style={{ margin: 0, fontSize: 13, lineHeight: "20px", color: "var(--text-3)" }}>
                            {person.summary}
                          </p>
                        </div>
                      </MotionCard>
                    </MotionReveal>
                  );
                })}
              </div>
            </SurfaceTray>
          </section>

        </ThemeScope>
      </main>
    );
  }

  const trimmed = query.trim().toLowerCase();
  const visible = MOCK_MODULES.filter((mod) => {
    if (filter === "wanted" && !wantedIds.includes(mod.id)) return false;
    if (filter.startsWith("tag:") && !mod.tags.some(tag => `tag:${tag}` === filter)) {
      return false;
    }
    if (!trimmed) return true;
    return `${mod.title} ${mod.series ?? ""} ${mod.summary} ${mod.ruleSystem} ${mod.tags.join(" ")}`
      .toLowerCase()
      .includes(trimmed);
  });

  return (
    <main className="fs2-page">
      <header className="fs2-page-head">
        <div className="fs2-page-head-meta">
          <h1>模组馆</h1>
          <span className="fs2-page-head-sub">共 {MOCK_MODULES.length} 部精选可开局模组</span>
        </div>
      </header>

      <div className="fs2-catalog-toolbar">
        <div className="fs2-filter-pills" role="group" aria-label="题材筛选">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="fs2-pill-btn"
              aria-pressed={filter === item.id}
              onClick={() => {
                setFilter(item.id);
              }}
            >
              {item.label}
              {item.id === "wanted" && wantedIds.length > 0 ? ` (${String(wantedIds.length)})` : ""}
            </button>
          ))}
        </div>
        <div style={{ width: "min(300px, 100%)" }}>
          <SearchField
            value={query}
            onChange={setQuery}
            label="搜索模组"
            placeholder="搜模组名、规则或题材…"
          />
        </div>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          icon="book"
          title="没有匹配的模组"
          actions={
            <Button
              onClick={() => {
                setQuery("");
                setFilter("all");
              }}
            >
              重置筛选
            </Button>
          }
        >
          试试换个关键词，或者回到全部模组看看。
        </EmptyState>
      ) : (
        <div className="fs2-catalog-grid">
          {visible.map((mod, idx) => {
            const theme = resolveTheme(mod.id);
            const wanted = wantedIds.includes(mod.id);
            const backdrop = mod.backdrop;
            return (
              <MotionReveal key={mod.id} variant="rise" delayIndex={idx}>
                <ThemeScope theme={theme} style={{ height: "100%" }}>
                  <MotionCard className="fs2-book-card">
                    <div
                      className="fs2-book-cover"
                      role="button"
                      tabIndex={0}
                      onClick={() => {
                        onSelectModule(mod.id);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          onSelectModule(mod.id);
                        }
                      }}
                    >
                      {backdrop ? <img className="is-bg" src={backdrop} alt="" /> : null}
                      <div className="fs2-book-cover-meta">
                        <span className="fs2-theme-dot-chip">
                          <i aria-hidden="true" />
                          {theme.name}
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
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-pressed={wanted}
                          onClick={() => {
                            onToggleWant(mod.id);
                          }}
                        >
                          <Icon name="bookmark" size={14} weight={wanted ? "fill" : "regular"} />
                          {wanted ? "已想玩" : "想玩"}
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
                      </footer>
                    </div>
                  </MotionCard>
                </ThemeScope>
              </MotionReveal>
            );
          })}
        </div>
      )}
    </main>
  );
}
