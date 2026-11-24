import { MOCK_MODULES } from "@fireside/mock";
import type { ModuleThemeSpec } from "@fireside/theme";
import { Button, Checkbox, Icon, MotionCard, MotionReveal, SurfaceTray, Tag, ThemeScope } from "@fireside/ui";
import { useState, type CSSProperties } from "react";

export interface LobbyPageProps {
  moduleId: string;
  theme: ModuleThemeSpec;
  onBack: () => void;
  onEnterTable: (moduleId: string, seatName: string, asGm: boolean) => void;
}

export function LobbyPage({ moduleId, theme, onBack, onEnterTable }: LobbyPageProps) {
  const mod = MOCK_MODULES.find((m) => m.id === moduleId) ?? MOCK_MODULES[0];
  const playable = mod.cast.filter((p) => p.role !== "npc");
  const [selectedId, setSelectedId] = useState<string>(playable[0]?.id ?? "gm");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [reservedIds, setReservedIds] = useState<readonly string[]>([]);
  const [copied, setCopied] = useState(false);

  const isGm = selectedId === "gm";
  const selectedPerson = playable.find((p) => p.id === selectedId);
  const teammates = playable.filter((p) => p.id !== selectedId);
  const reservedCount = inviteOpen ? reservedIds.filter((id) => id !== selectedId).length : 0;

  const toggleReserve = (id: string, checked: boolean) => {
    setReservedIds((prev) => (checked ? [...prev, id] : prev.filter((item) => item !== id)));
  };

  return (
    <main className="fs2-page fs2-page--narrow">
      <button type="button" className="fs2-back-btn" onClick={onBack}>
        <Icon name="back" size={15} />
        返回上一页
      </button>

      <ThemeScope theme={theme}>
        <MotionReveal variant="dramatic">
          <SurfaceTray density="spacious">
            <MotionCard interactive={false} style={{ padding: "var(--space-6) var(--space-6)" }}>
              <div className="wb-row" style={{ marginBottom: "var(--space-2)" }}>
                <span className="fs2-theme-dot-chip">
                  <i aria-hidden="true" />
                  {theme.name}
                </span>
                <Tag>{mod.ruleSystem}</Tag>
                <Tag>{mod.version}</Tag>
              </div>
              <h1 style={{ margin: "var(--space-1) 0 var(--space-2)", font: "900 30px/1.25 var(--font-display)" }}>
                入座 · {mod.series ? `${mod.series} · ${mod.title}` : mod.title}
              </h1>
              <p style={{ margin: 0, color: "var(--text-2)", font: "400 15px/26px var(--font-story)" }}>
                {mod.summary}
              </p>
            </MotionCard>

            <div className="fs2-role-grid" role="radiogroup" aria-label="选择你的座位">
              {playable.map((person) => {
                const src = person.portrait;
                const checked = selectedId === person.id;
                return (
                  <button
                    key={person.id}
                    type="button"
                    role="radio"
                    aria-checked={checked}
                    className="fs2-role-option"
                    onClick={() => {
                      setSelectedId(person.id);
                    }}
                  >
                    <span
                      className="fs2-cast-portrait"
                      style={{
                        width: 46,
                        height: 54,
                        "--seat": `var(--seat-${String(person.seatIndex)})`,
                      } as CSSProperties}
                    >
                      {src ? <img src={src} alt={person.name} /> : person.name.slice(0, 1)}
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <strong style={{ display: "block", fontFamily: "var(--font-display)", fontSize: 15.5 }}>
                        {person.name}
                      </strong>
                      <small style={{ display: "block", color: "var(--text-3)", marginBottom: "var(--space-1)" }}>
                        {person.title}
                      </small>
                      <small style={{ color: "var(--text-2)" }}>{person.summary}</small>
                    </div>
                  </button>
                );
              })}

              <button
                type="button"
                role="radio"
                aria-checked={isGm}
                className="fs2-role-option"
                onClick={() => {
                  setSelectedId("gm");
                }}
              >
                <span className="fs2-cast-portrait" style={{ width: 46, height: 54 }}>
                  <Icon name="book" size={20} />
                </span>
                <div>
                  <strong style={{ display: "block", fontFamily: "var(--font-display)", fontSize: 15.5 }}>
                    我来担任 GM
                  </strong>
                  <small style={{ display: "block", color: "var(--text-3)", marginBottom: "var(--space-1)" }}>
                    真人主持全桌
                  </small>
                  <small style={{ color: "var(--text-2)" }}>
                    查看全量真相，掌控节奏、暗骰与线索透露。
                  </small>
                </div>
              </button>
            </div>

            {inviteOpen ? (
              <MotionReveal variant="blur">
                <MotionCard interactive={false} style={{ padding: "var(--space-4) var(--space-4)", display: "grid", gap: "var(--space-3)" }}>
                  <strong style={{ fontSize: 14 }}>为朋友预留座位</strong>
                  <div className="wb-row" style={{ gap: "var(--space-4)" }}>
                    {teammates.map((person) => (
                      <Checkbox
                        key={person.id}
                        label={`${person.name}（${person.title}）`}
                        checked={reservedIds.includes(person.id)}
                        onChange={(checked) => {
                          toggleReserve(person.id, checked);
                        }}
                      />
                    ))}
                  </div>
                  <div className="wb-row" style={{ justifyContent: "space-between" }}>
                    <small>朋友打开链接直接坐进对应座位，看不到其他座位的秘密。</small>
                    <Button
                      size="sm"
                      onClick={() => {
                        setCopied(true);
                      }}
                    >
                      <Icon name={copied ? "check" : "link"} size={14} />
                      {copied ? "已复制模拟邀请链接" : "复制邀请链接"}
                    </Button>
                  </div>
                </MotionCard>
              </MotionReveal>
            ) : null}

            <MotionCard
              interactive={false}
              style={{
                padding: "var(--space-4) var(--space-4)",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: "var(--space-3)",
              }}
            >
              <div className="wb-row">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setInviteOpen((open) => !open);
                  }}
                >
                  <Icon name="users" size={15} />
                  {inviteOpen ? "收起朋友留座" : "和朋友一起玩"}
                </Button>
                <small style={{ color: "var(--text-3)" }}>
                  {selectedPerson
                    ? `扮演 ${selectedPerson.name} · ${reservedCount > 0 ? `留 ${String(reservedCount)} 位给朋友，` : ""}其余 AI 补位`
                    : "你担任 GM · AI 扮演场上角色"}
                </small>
              </div>

              <Button
                variant="primary"
                size="lg"
                onClick={() => {
                  onEnterTable(mod.id, isGm ? "GM" : (selectedPerson?.name ?? "玩家"), isGm);
                }}
              >
                入座，开始这一局
                <Icon name="arrow" size={17} />
              </Button>
            </MotionCard>
          </SurfaceTray>
        </MotionReveal>
      </ThemeScope>
    </main>
  );
}
