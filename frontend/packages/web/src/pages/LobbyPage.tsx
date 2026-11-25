// glossary-exception: Seat assignments include model configuration.
import type { GameDetail, Lobby as LobbyData, LobbySeat, SeatOccupant } from "@fireside/api-client";
import { chooseOccupant, defaultSeatChoices, seatInitial, seatPlans, seatRoleLabels, type SeatChoice } from "@fireside/domain";
import {
  Banner,
  Button,
  CharacterSelect,
  CharacterSelectHeader,
  CharacterSelectStage,
  CharacterSpotlight,
  Dialog,
  Drawer,
  Field,
  Icon,
  LaunchBar,
  LineupDivider,
  LineupPip,
  PanelSection,
  SeatCard,
  SeatList,
  Segmented,
  Tag,
  TextInput,
  ThemeScope,
} from "@fireside/ui";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useLobby } from "../entities/play";
import { ModelInput } from "../features/ModelInput";
import { SeatAvatar } from "../features/table/CastList";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { useMediaUrl } from "../shared/api/useMediaUrl";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { QueryState } from "../shared/ui/QueryState";
import "../shared/play.css";

interface SeatEntry {
  key: string;
  entityId: string | null;
  no: number;
  name: string;
  role: LobbySeat["role"];
  roleLabel: string;
  summary: string;
  avatarRef: string | null;
  seatColor?: string;
}

const PLAYER_OPTIONS: { value: SeatOccupant; label: string; you?: boolean }[] = [
  { value: "ai", label: "AI 扮演" },
  { value: "me", label: "由我扮演", you: true },
  { value: "open", label: "留给朋友" },
];

const GM_OPTIONS: { value: SeatOccupant; label: string; you?: boolean }[] = [
  { value: "ai", label: "AI 主持" },
  { value: "me", label: "由我担任", you: true },
];

function seatToken(no: number): string | undefined {
  return no > 0 ? `var(--seat-${String(((no - 1) % 8) + 1)})` : undefined;
}

function roleBadgeText(entry: SeatEntry): string {
  return entry.role === "gm" ? "GM" : "可选角色";
}

function isInteractiveShortcutBlocked(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) return true;
  return Boolean(target.closest('[role="radiogroup"]'));
}

function Lobby({ versionId, lobby }: { versionId: string; lobby: LobbyData }) {
  const { title: moduleTitle, seats, seed, version } = lobby;
  const client = useClient();
  const nav = useNavigate();
  const [title, setTitle] = useState(moduleTitle);
  const [choices, setChoices] = useState<SeatChoice[]>(() => defaultSeatChoices(seats));
  const [models, setModels] = useState<Partial<Record<string, string>>>({});
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [premiseOpen, setPremiseOpen] = useState(false);
  const [bloomTarget, setBloomTarget] = useState<string | null>(null);
  const [clientKey] = useState(() => crypto.randomUUID());

  const { gmEntry, playerEntries, pickEntries, allEntries } = useMemo(() => {
    const players = seats.filter((seat) => seat.role === "player");
    const npcs = seats.filter((seat) => seat.role === "npc");
    const gm: SeatEntry = {
      key: "gm",
      entityId: null,
      no: 0,
      name: "GM",
      role: "gm",
      roleLabel: "讲述与裁定",
      summary: "讲述故事流转，演绎各方人物并裁定检定。",
      avatarRef: null,
    };
    const playable: SeatEntry[] = players.map((seat, index) => ({
      key: seat.entity_id,
      entityId: seat.entity_id,
      no: index + 1,
      name: seat.name,
      role: seat.role,
      roleLabel: seatRoleLabels[seat.role],
      summary: seat.summary,
      avatarRef: seat.avatar_ref,
      seatColor: seatToken(index + 1),
    }));
    const npcList: SeatEntry[] = npcs.map((seat, index) => ({
      key: seat.entity_id,
      entityId: seat.entity_id,
      no: players.length + index + 1,
      name: seat.name,
      role: seat.role,
      roleLabel: seatRoleLabels[seat.role],
      summary: seat.summary,
      avatarRef: seat.avatar_ref,
      seatColor: seatToken(players.length + index + 1),
    }));
    // Main champion-pick selector shows GM and playable characters only; NPCs stay behind the scenes as AI.
    const pick: SeatEntry[] = [gm, ...playable];
    return { gmEntry: gm, playerEntries: playable, pickEntries: pick, allEntries: [...pick, ...npcList] };
  }, [seats]);

  const [focusedKey, setFocusedKey] = useState<string>(() => {
    const initialMine = choices.find((choice) => choice.occupant === "me");
    const candidate = initialMine ? (initialMine.entity_id ?? "gm") : (playerEntries.at(0)?.key ?? "gm");
    return pickEntries.some((entry) => entry.key === candidate) ? candidate : (playerEntries.at(0)?.key ?? "gm");
  });

  useEffect(() => {
    if (!bloomTarget) return;
    const timer = window.setTimeout(() => { setBloomTarget(null); }, 760);
    return () => { window.clearTimeout(timer); };
  }, [bloomTarget]);

  useEffect(() => {
    if (settingsOpen || premiseOpen || pickEntries.length <= 1) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (isInteractiveShortcutBlocked(event.target) || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      setFocusedKey((current) => {
        const idx = pickEntries.findIndex((entry) => entry.key === current);
        const startIdx = idx >= 0 ? idx : 0;
        const delta = event.key === "ArrowRight" ? 1 : -1;
        return pickEntries[(startIdx + delta + pickEntries.length) % pickEntries.length].key;
      });
    };
    window.addEventListener("keydown", onKeyDown);
    return () => { window.removeEventListener("keydown", onKeyDown); };
  }, [pickEntries, premiseOpen, settingsOpen]);

  const start = useAction(() => client.POST<GameDetail>(`/module-versions/${versionId}/games`, {
    body: {
      title: title.trim(),
      client_key: clientKey,
      seats: seatPlans(choices).map((s) => ({
        ...s,
        model_id: s.occupant === "ai" ? (models[s.entity_id ?? "gm"]?.trim() ?? null) : null,
      })),
    },
  }), {
    invalidate: [qk.playLibrary()],
    onSuccess: (game) => { void nav(`/play/${game.id}`); },
    onError: () => true,
  });

  const occupantOf = (entityId: string | null) =>
    choices.find((choice) => choice.entity_id === entityId)?.occupant ?? "ai";

  const choose = (entry: SeatEntry, occupant: SeatOccupant) => {
    setChoices((current) => chooseOccupant(current, entry.entityId, occupant));
    if (pickEntries.some((item) => item.key === entry.key)) setFocusedKey(entry.key);
    if (occupant === "me") setBloomTarget(entry.key);
  };

  const focusedIndex = Math.max(0, pickEntries.findIndex((entry) => entry.key === focusedKey));
  const focused = pickEntries[focusedIndex] ?? gmEntry;
  const focusedOccupant = occupantOf(focused.entityId);
  const { url: focusedPortrait } = useMediaUrl(
    focused.avatarRef ? `/media/${focused.avatarRef}/content` : null,
    focused.role !== "gm",
  );

  const mine = choices.find((choice) => choice.occupant === "me");
  const mineEntry = mine ? allEntries.find((entry) => entry.entityId === mine.entity_id) : undefined;
  const openPlayerCount = playerEntries.filter((entry) => occupantOf(entry.entityId) === "open").length;
  const aiPlayableCount = pickEntries.filter((entry) => occupantOf(entry.entityId) === "ai").length;
  const aiSeatsAll = allEntries.filter((entry) => occupantOf(entry.entityId) === "ai");
  const customModelCount = aiSeatsAll.filter((entry) => Boolean(models[entry.key]?.trim())).length;
  const hasCustomSettings = customModelCount > 0 || title.trim() !== moduleTitle.trim();

  const intro = seed.trim();
  const { theme } = useModuleTheme([version.module_id, versionId]);

  const mineHeadline = !title.trim()
    ? "请先在房间设置中填写对局名称"
    : mineEntry
      ? (mineEntry.role === "gm" ? "你担任 GM" : `你扮演 ${mineEntry.name}`)
      : "旁观模式 · 尚未选择角色";
  const launchTone: "ready" | "warn" | "block" = !title.trim() ? "block" : mineEntry ? "ready" : "warn";
  const launchMeta = [
    playerEntries.length > 0 ? `${String(playerEntries.length)} 位可选角色` : "",
    aiPlayableCount > 0 ? `${String(aiPlayableCount)} 位 AI` : "",
    openPlayerCount > 0 ? `${String(openPlayerCount)} 位留给朋友` : "",
  ].filter(Boolean).join(" · ");

  const renderPip = (entry: SeatEntry) => {
    const occ = occupantOf(entry.entityId);
    const active = focused.key === entry.key;
    return (
      <LineupPip
        key={entry.key}
        label={`查看 ${entry.name}`}
        name={entry.name}
        seatColor={entry.seatColor}
        active={active}
        ringTone={occ === "me" ? "accent" : occ === "open" ? "dashed" : "default"}
        badge={occ === "me" ? "你" : occ === "open" ? "空" : undefined}
        badgeTone={occ === "open" ? "muted" : "accent"}
        onClick={() => { setFocusedKey(entry.key); }}
      >
        <SeatAvatar
          seat={{ name: entry.name, avatar_ref: entry.avatarRef, role: entry.role }}
          color={entry.seatColor}
          size="md"
          shape="circle"
          away={occ === "open"}
        />
      </LineupPip>
    );
  };

  return (
    <ThemeScope theme={theme} fill>
      <CharacterSelect
        header={
          <CharacterSelectHeader
            back={
              <Link className="fs-btn fs-btn--ghost fs-btn--sm" to={APP_MODULES.home.to}>
                <Icon name="back" size={14} />
                <span>{APP_MODULES.home.label}</span>
              </Link>
            }
            title={moduleTitle}
            badge={title.trim() && title.trim() !== moduleTitle.trim() ? <Tag tone="outline">{title.trim()}</Tag> : undefined}
            actions={
              <>
                {intro ? (
                  <Button size="sm" variant="ghost" onClick={() => { setPremiseOpen(true); }}>
                    <Icon name="book" size={14} />
                    <span>故事背景</span>
                  </Button>
                ) : null}
                <Button
                  size="sm"
                  variant={hasCustomSettings ? undefined : "ghost"}
                  onClick={() => { setSettingsOpen(true); }}
                >
                  <Icon name="sliders" size={14} />
                  <span>房间设置</span>
                </Button>
              </>
            }
          />
        }
      >
        <CharacterSelectStage
          seatColor={focused.seatColor}
          picked={focusedOccupant === "me"}
          bloom={bloomTarget === focused.key}
        >
          <CharacterSpotlight
            characterKey={focused.key}
            portraitSrc={focusedPortrait}
            emblem={focused.role === "gm" ? "GM" : seatInitial(focused.name)}
            seatColor={focused.seatColor}
            roleLabel={roleBadgeText(focused)}
            counter={pickEntries.length > 1 ? `${String(focusedIndex + 1)} / ${String(pickEntries.length)}` : undefined}
            picked={focusedOccupant === "me"}
            bloom={bloomTarget === focused.key}
            name={focused.name}
            description={focused.summary || undefined}
            noteIcon="link"
            note={focusedOccupant === "open" ? "开局后在「座位」创建邀请链接" : undefined}
            control={
              <Segmented
                key={focused.role === "gm" ? "gm" : "player"}
                aria-label={`${focused.name}由谁来`}
                size="lg"
                block
                value={focusedOccupant}
                options={focused.role === "gm" ? GM_OPTIONS : PLAYER_OPTIONS}
                onChange={(value) => { choose(focused, value); }}
              />
            }
          />

          <LaunchBar
            lineupLabel="切换人物"
            tone={launchTone}
            headline={mineHeadline}
            meta={launchMeta}
            error={start.error ? <Banner tone="danger">{errorText(start.error)}</Banner> : undefined}
            lineup={
              <>
                {renderPip(gmEntry)}
                {playerEntries.length > 0 ? <LineupDivider /> : null}
                {playerEntries.map(renderPip)}
              </>
            }
            startLabel="开始这一局"
            startDisabled={!title.trim()}
            startLoading={start.isPending}
            onStart={() => { start.mutate(); }}
          />
        </CharacterSelectStage>

        {intro ? (
          <Dialog
            open={premiseOpen}
            title={`关于「${moduleTitle}」`}
            onClose={() => { setPremiseOpen(false); }}
            footer={<Button variant="primary" onClick={() => { setPremiseOpen(false); }}>知道了</Button>}
          >
            <p className="lobby-premise-copy">{intro}</p>
          </Dialog>
        ) : null}

        <Drawer
          open={settingsOpen}
          side="right"
          title="房间设置"
          onClose={() => { setSettingsOpen(false); }}
        >
          <div className="stack">
            <PanelSection title="基本设置">
              <Field label="对局名称">
                <TextInput
                  id="lobby-name"
                  value={title}
                  onChange={setTitle}
                  maxLength={200}
                  disabled={start.isPending}
                />
              </Field>
            </PanelSection>

            <PanelSection title="AI 角色模型" meta={customModelCount > 0 ? `已指定 ${String(customModelCount)} 项` : undefined}>
              {aiSeatsAll.length > 0 ? (
                <SeatList aria-label="AI 座位模型配置">
                  {aiSeatsAll.map((entry) => {
                    const value = models[entry.key] ?? "";
                    return (
                      <SeatCard
                        key={entry.key}
                        compact
                        seatColor={entry.seatColor}
                        avatar={
                          <SeatAvatar
                            seat={{ name: entry.name, avatar_ref: entry.avatarRef, role: entry.role }}
                            color={entry.seatColor}
                            size="sm"
                          />
                        }
                        name={entry.name}
                        badge={<Tag tone="outline">{entry.role === "gm" ? "GM" : entry.roleLabel}</Tag>}
                        control={
                          value.trim() ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => { setModels((prev) => ({ ...prev, [entry.key]: "" })); }}
                            >
                              恢复默认
                            </Button>
                          ) : undefined
                        }
                        secondary={
                          <ModelInput
                            aria-label={`${entry.name}的模型`}
                            value={value}
                            onChange={(next) => { setModels((prev) => ({ ...prev, [entry.key]: next })); }}
                            placeholder="留空则使用默认模型，例如 openai:gpt-5"
                          />
                        }
                      />
                    );
                  })}
                </SeatList>
              ) : (
                <p className="muted" style={{ margin: 0 }}>当前没有由 AI 扮演的座位。</p>
              )}
            </PanelSection>
          </div>
        </Drawer>
      </CharacterSelect>
    </ThemeScope>
  );
}

export function LobbyPage() {
  const { versionId = "" } = useParams();
  const lobby = useLobby(versionId);
  return <QueryState q={lobby}>{(value) => <Lobby versionId={versionId} lobby={value} />}</QueryState>;
}
