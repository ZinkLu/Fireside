import type { GameDetail, ImageView, Lobby as LobbyData, LobbySeat, SeatOccupant } from "@fireside/api-client";
import { chooseOccupant, defaultSeatChoices, seatInitial, seatPlans, type SeatChoice } from "@fireside/domain";
import {
  Banner,
  Button,
  CharacterSelect,
  CharacterSelectHeader,
  CharacterSelectStage,
  CharacterSpotlight,
  type CrestVariant,
  Icon,
  LaunchBar,
  LineupDivider,
  LineupPip,
  Segmented,
  ThemeScope,
} from "@fireside/ui";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { useLobby } from "../entities/play";
import { ModuleTitlePage } from "../features/modules/ModuleTitlePage";
import { SeatAvatar } from "../features/table/CastList";
import { GmPersonaDialog } from "../features/table/GmPersonaDialog";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { stageImageUrl } from "../shared/api/mediaImage";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES } from "../shared/modules";
import { useAppTheme } from "../shared/appTheme";
import { useLaunchTransition } from "../shared/ui/launchTransition";
import { QueryState } from "../shared/ui/QueryState";
import "../shared/play.css";

interface SeatEntry {
  key: string;
  entityId: string | null;
  no: number;
  name: string;
  aliases: readonly string[];
  role: LobbySeat["role"];
  summary: string;
  avatar: ImageView | null;
  seatColor?: string;
  crestVariant: CrestVariant;
}

const PLAYER_CRESTS: readonly CrestVariant[] = ["ring", "diamond", "hex"];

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

function seatAliases(seat: LobbySeat): string[] {
  const raw: unknown = seat.aliases;

  if (!Array.isArray(raw)) return [];

  return raw
    .filter((item): item is string => typeof item === "string")
    .map((item) => item.trim())
    .filter((item) => item && item !== seat.name);
}

function isInteractiveShortcutBlocked(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;

  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) return true;

  return Boolean(target.closest('[role="radiogroup"]'));
}

function Lobby({ versionId, lobby }: { versionId: string; lobby: LobbyData }) {
  const { title: moduleTitle, seats } = lobby;
  const client = useClient();
  const nav = useNavigate();
  const launchTransition = useLaunchTransition();
  const [choices, setChoices] = useState<SeatChoice[]>(() => defaultSeatChoices(seats));
  const picking = useLocation().hash === "#seats";
  const [clientKey] = useState(() => crypto.randomUUID());
  const [gmPersona, setGmPersona] = useState("");
  const [editingPersona, setEditingPersona] = useState(false);

  const { gmEntry, playerEntries, pickEntries } = useMemo(() => {
    const players = seats.filter((seat) => seat.role === "player");

    const gm: SeatEntry = {
      key: "gm",
      entityId: null,
      no: 0,
      name: "GM",
      aliases: [],
      role: "gm",
      summary: "讲述故事流转，演绎各方人物并裁定检定。",
      avatar: null,
      seatColor: "var(--brass)",
      crestVariant: "compass",
    };

    const playable: SeatEntry[] = players.map((seat, index) => ({
      key: seat.entity_id,
      entityId: seat.entity_id,
      no: index + 1,
      name: seat.name,
      aliases: seatAliases(seat),
      role: seat.role,
      summary: seat.summary,
      avatar: seat.avatar,
      seatColor: seatToken(index + 1),
      crestVariant: PLAYER_CRESTS[index % PLAYER_CRESTS.length],
    }));

    // Main champion-pick selector shows GM and playable characters only; NPCs stay behind the scenes as AI.
    const pick: SeatEntry[] = [gm, ...playable];

    return { gmEntry: gm, playerEntries: playable, pickEntries: pick };
  }, [seats]);

  const [focusedKey, setFocusedKey] = useState<string>(() => {
    const initialMine = choices.find((choice) => choice.occupant === "me");
    const candidate = initialMine ? (initialMine.entity_id ?? "gm") : (playerEntries.at(0)?.key ?? "gm");

    return pickEntries.some((entry) => entry.key === candidate) ? candidate : (playerEntries.at(0)?.key ?? "gm");
  });

  const stepFocus = useCallback((delta: -1 | 1) => {
    if (pickEntries.length <= 1) return;
    setFocusedKey((current) => {
      const idx = pickEntries.findIndex((entry) => entry.key === current);
      const startIdx = idx >= 0 ? idx : 0;

      return pickEntries[(startIdx + delta + pickEntries.length) % pickEntries.length].key;
    });
  }, [pickEntries]);

  useEffect(() => {
    if (!picking || pickEntries.length <= 1) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (isInteractiveShortcutBlocked(event.target) || event.metaKey || event.ctrlKey || event.altKey) return;

      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      stepFocus(event.key === "ArrowRight" ? 1 : -1);
    };

    window.addEventListener("keydown", onKeyDown);

    return () => { window.removeEventListener("keydown", onKeyDown); };
  }, [pickEntries.length, picking, stepFocus]);

  const start = useAction(() => client.POST<GameDetail>(`/module-versions/${versionId}/games`, {
    body: {
      title: moduleTitle.trim(),
      client_key: clientKey,
      gm_persona: gmPersona,
      seats: seatPlans(choices).map((s) => ({
        ...s,
        model_id: null,
      })),
    },
  }), {
    invalidate: [qk.playLibrary()],
    onSuccess: (game) => {
      launchTransition.complete(() => { void nav(`/play/${game.id}`); });
    },
    onError: () => {
      launchTransition.cancel();

      return true;
    },
  });

  const occupantOf = (entityId: string | null) =>
    choices.find((choice) => choice.entity_id === entityId)?.occupant ?? "ai";

  const choose = (entry: SeatEntry, occupant: SeatOccupant) => {
    setChoices((current) => chooseOccupant(current, entry.entityId, occupant));

    if (pickEntries.some((item) => item.key === entry.key)) setFocusedKey(entry.key);
  };

  const focusedIndex = Math.max(0, pickEntries.findIndex((entry) => entry.key === focusedKey));
  const focused = pickEntries[focusedIndex] ?? gmEntry;
  const focusedOccupant = occupantOf(focused.entityId);
  const focusedPlayerIndex = playerEntries.findIndex((entry) => entry.key === focused.key);

  const spotlightCounter = focused.role === "gm"
    ? "GM"
    : playerEntries.length > 0
      ? `${String(focusedPlayerIndex + 1)} / ${String(playerEntries.length)}`
      : undefined;

  const focusedPortrait = focused.avatar && focused.role !== "gm" ? stageImageUrl(focused.avatar, true) : null;

  const mine = choices.find((choice) => choice.occupant === "me");
  const mineEntry = mine ? pickEntries.find((entry) => entry.entityId === mine.entity_id) : undefined;
  const gmOccupant = occupantOf(null);
  const aiPlayerCount = playerEntries.filter((entry) => occupantOf(entry.entityId) === "ai").length;
  const openPlayerCount = playerEntries.filter((entry) => occupantOf(entry.entityId) === "open").length;

  const { theme } = useAppTheme();

  const mineHeadline = mineEntry
    ? (mineEntry.role === "gm" ? "你担任 GM" : `你扮演 ${mineEntry.name}`)
    : "旁观模式 · 未选角色";

  const launchTone: "ready" | "warn" = mineEntry ? "ready" : "warn";
  const companionUnit = mineEntry?.role === "player" ? "位 AI 同伴" : "位 AI 角色";

  const launchMeta = [
    gmOccupant === "ai" ? "AI 主持" : "",
    gmPersona ? "自定 GM 风格" : "",
    aiPlayerCount > 0 ? `${String(aiPlayerCount)} ${companionUnit}` : "",
    openPlayerCount > 0 ? `${String(openPlayerCount)} 位留给朋友` : "",
  ].filter(Boolean).join(" · ");

  const renderPip = (entry: SeatEntry) => {
    const occ = occupantOf(entry.entityId);
    const active = focused.key === entry.key;

    const badge = occ === "me"
      ? <Icon name="check" size={10} weight="bold" />
      : occ === "open"
        ? <Icon name="link" size={10} />
        : undefined;

    return (
      <LineupPip
        key={entry.key}
        label={`查看 ${entry.name}`}
        name={entry.name}
        seatColor={entry.seatColor}
        active={active}
        ringTone={occ === "me" ? "accent" : occ === "open" ? "dashed" : "default"}
        badge={badge}
        badgeTone={occ === "open" ? "muted" : "accent"}
        onClick={() => { setFocusedKey(entry.key); }}
      >
        <SeatAvatar
          seat={{ name: entry.name, role: entry.role }}
          image={entry.avatar}
          color={entry.role === "gm" ? undefined : entry.seatColor}
          size="md"
          circle
          away={occ === "open"}
        />
      </LineupPip>
    );
  };

  const back = <Link className="fs-btn fs-btn--ghost fs-btn--sm" to={APP_MODULES.home.to}>
    <Icon name="back" size={14} />返回大厅
  </Link>;

  if (!picking) return (
    <ThemeScope theme={theme} fill>
      <main className="module-opening">
        <nav className="module-opening-nav" aria-label="开局导航">
          {back}
          <Link className="fs-btn fs-btn--sm" to="#seats">直接选角</Link>
        </nav>
        <ModuleTitlePage page={lobby} moduleId={lobby.version.module_id}
          action={<Link className="fs-btn fs-btn--primary" to="#seats">选择角色 <Icon name="arrow" size={16} /></Link>} />
      </main>
    </ThemeScope>
  );

  return (
    <ThemeScope theme={theme} fill>
      <CharacterSelect
        header={
          <CharacterSelectHeader
            back={back}
            title={moduleTitle}
            actions={<Link className="fs-btn fs-btn--ghost fs-btn--sm" to={`/play/new/${versionId}`}>
              <Icon name="book" size={14} />模组扉页
            </Link>}
          />
        }
      >
        <CharacterSelectStage
          seatColor={focused.seatColor}
          picked={focusedOccupant === "me"}
        >
          <CharacterSpotlight
            characterKey={focused.key}
            portraitSrc={focusedPortrait}
            emblem={focused.role === "gm" ? "GM" : seatInitial(focused.name)}
            emblemIcon={focused.role === "gm" ? "quill" : undefined}
            crestVariant={focused.crestVariant}
            seatColor={focused.seatColor}
            counter={spotlightCounter}
            onPrev={pickEntries.length > 1 ? () => { stepFocus(-1); } : undefined}
            onNext={pickEntries.length > 1 ? () => { stepFocus(1); } : undefined}
            prevLabel="上一位（←）"
            nextLabel="下一位（→）"
            picked={focusedOccupant === "me"}
            name={focused.name}
            subtitle={focused.aliases.length > 0 ? focused.aliases.join(" · ") : undefined}
            description={focused.summary || undefined}
            noteIcon="quill"
            note={focused.role === "gm" ? (
              <>
                {gmPersona ? "这一局用你写的 GM 风格" : "沿用默认的 GM 风格"}{" "}
                <Button variant="ghost" size="sm" onClick={() => { setEditingPersona(true); }}>调整风格</Button>
              </>
            ) : undefined}
            control={
              <Segmented
                key={focused.key}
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
            startDisabled={!moduleTitle.trim()}
            startLoading={start.isPending}
            onStart={(origin) => {
              launchTransition.begin(origin, theme);
              start.mutate();
            }}
          />
        </CharacterSelectStage>

      </CharacterSelect>
      {editingPersona ? (
        <GmPersonaDialog
          persona={gmPersona}
          onSave={(next) => { setGmPersona(next); setEditingPersona(false); }}
          onClose={() => { setEditingPersona(false); }}
        />
      ) : null}
    </ThemeScope>
  );
}

export function LobbyPage() {
  const { versionId = "" } = useParams();
  const lobby = useLobby(versionId);

  return <QueryState q={lobby}>{(value) => <Lobby key={versionId} versionId={versionId} lobby={value} />}</QueryState>;
}
