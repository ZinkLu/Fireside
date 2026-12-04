import { resolveTableDock, type DockGameSnapshot, type DockSeatInfo } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { MODULE_THEME_PRESETS, type ModuleThemeSpec } from "@fireside/theme";
import {
  ActionRow,
  Avatar,
  Button,
  CalcCue,
  CastMemberList,
  ChapterList,
  ChatComposerBar,
  ChatMessagesShell,
  ChatPeerSelector,
  ChatThreadView,
  clampWingWidth,
  Dialog,
  Disclosure,
  DraftLine,
  EmptyState,
  EndedDockStrip,
  EndedRecapCard,
  FollowLatestCue,
  GM_OCCUPANT_OPTIONS,
  GmComposerBox,
  groupStateRuns,
  Icon,
  InviteLinkDialog,
  PanelSection,
  PlayerComposerBox,
  resolveTableWidths,
  RollCard,
  RollIndexList,
  RollPromptCard,
  RollStageOverlay,
  SceneCue,
  SceneHeading,
  ScenePaceBadge,
  SearchField,
  SEAT_OCCUPANT_OPTIONS,
  SeatCard,
  SeatList,
  SeatsRosterLayout,
  Segmented,
  Select,
  StageCue,
  StateChangeChip,
  StateChangeCluster,
  StoryFeedItem,
  StoryProseLine,
  TABLE_WING_LIMITS,
  TableDockCard,
  TableDockStatus,
  TableNotebookShell,
  TableOptionsMenu,
  TablePlaybackCard,
  TablePlaybackNotice,
  TableTopBar,
  Tabs,
  Tag,
  TextArea,
  ThinkingCue,
  UnreadDot,
  useFollowLatest,
  useReducedMotion,
  useRollStage,
  useStoryPlayback,
  useTableDockMetrics,
  WingResizeHandle,
  type CastMemberItem,
  type ChatMessageItem,
  type RollStageEntry,
  type NotebookRevealItem,
  type PlaybackSourceEvent,
  type TableReadSize,
  type TableSeatOccupant,
} from "@fireside/ui";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import {
  MOCK_BOOK_ENTRIES,
  MOCK_DEMO_ROUNDS,
  MOCK_GM_PLAN,
  MOCK_OOC,
  MOCK_SEATS,
  MOCK_STORY_ITEMS,
  MOCK_WHISPERS,
  PREVIEW_ROLL_PRESETS,
  type MockOoc,
  type MockRoll,
  type MockStoryItem,
  type MockWhisper,
  type PreviewRole,
  type PreviewRollFormula,
  type PreviewScenario,
} from "./tablePreviewData";
import "./table-preview.css";

type LeftKey = "scene" | "card" | "book" | "archive" | "recap";

type RightKey = "gm" | "messages" | "note" | "ooc";

interface TableGridStyle extends CSSProperties {
  "--table-left"?: string;
  "--table-right"?: string;
}

const ROLE_OPTIONS: { value: PreviewRole; label: string }[] = [
  { value: "player", label: "玩家 · 白小楼" },
  { value: "gm", label: "真人 GM" },
  { value: "spectator", label: "纯旁观" },
];

const SCENARIO_OPTIONS: { value: PreviewScenario; label: string }[] = [
  { value: "free", label: "自由发言" },
  { value: "myTurn", label: "轮到你" },
  { value: "reading", label: "未读推进" },
  { value: "typing", label: "打字保护" },
  { value: "roll", label: "待掷骰" },
  { value: "drafting", label: "AI 铺陈中" },
  { value: "waiting", label: "等他人" },
  { value: "paused", label: "已暂停" },
  { value: "error", label: "报错重试" },
  { value: "ended", label: "已结束" },
];

const PREVIEW_ROLL_OPTIONS = PREVIEW_ROLL_PRESETS.map((preset) => ({
  value: preset.value,
  label: preset.shortLabel,
}));

function buildDemoRoundItems(roundIndex: number, stamp: string): MockStoryItem[] {
  const round = MOCK_DEMO_ROUNDS[roundIndex % MOCK_DEMO_ROUNDS.length];

  return round.map((entry, idx) => ({
    ...entry,
    id: `evt_round_${stamp}_${String(idx)}`,
  }));
}

const PACE_OPTIONS: { value: "free" | "turns" | "paused"; label: string }[] = [
  { value: "free", label: "自由发言" },
  { value: "turns", label: "轮流发言" },
  { value: "paused", label: "已暂停" },
];

const THEME_PRESET_OPTIONS = MODULE_THEME_PRESETS.map((preset) => ({
  id: preset.id,
  name: preset.name,
  accentColor: preset.colors.accent,
}));

function leftKeysFor(role: PreviewRole, scenario: PreviewScenario): LeftKey[] {
  if (scenario === "ended") {
    return role === "player" ? ["recap", "card"] : ["recap", "book", "archive"];
  }

  if (role === "player") return ["scene", "card"];

  if (role === "gm") return ["scene", "book"];

  return ["scene", "book", "archive"];
}

function rightKeysFor(role: PreviewRole, scenario: PreviewScenario): RightKey[] {
  if (scenario === "ended") {
    return role === "spectator" ? ["ooc"] : ["messages", "note"];
  }

  if (role === "player") return ["messages", "note"];

  if (role === "gm") return ["gm", "messages", "note"];

  return ["ooc"];
}

function labelFor(key: LeftKey | RightKey, role: PreviewRole): string {
  switch (key) {
    case "scene":
      return "场记";
    case "recap":
      return "本局索引";
    case "card":
      return "人物";
    case "book":
      return "模组";
    case "archive":
      return "本局档案";
    case "gm":
      return "GM";
    case "messages":
      return "消息";
    case "note":
      return role === "gm" ? "主持记录" : "自由笔记本";
    case "ooc":
      return "场外讨论";
  }
}

export function TablePreviewView({
  theme,
  onSelectTheme,
}: {
  theme: ModuleThemeSpec;
  onSelectTheme: (themeId: string) => void;
}) {
  const [role, setRole] = useState<PreviewRole>("player");
  const [scenario, setScenario] = useState<PreviewScenario>("free");
  const [scenarioNonce, setScenarioNonce] = useState(0);
  const [leftTab, setLeftTab] = useState<LeftKey>("scene");
  const [rightTab, setRightTab] = useState<RightKey>("messages");
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [leftWidth, setLeftWidth] = useState<number>(TABLE_WING_LIMITS.left.default);
  const [rightWidth, setRightWidth] = useState<number>(TABLE_WING_LIMITS.right.default);
  const [containerWidth, setContainerWidth] = useState(0);
  const [resizing, setResizing] = useState(false);
  const tableRef = useRef<HTMLDivElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const feedRef = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);

  const [pace, setPace] = useState<"free" | "turns" | "paused">("free");
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [composerFocused, setComposerFocused] = useState(false);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const [seatsOpen, setSeatsOpen] = useState(false);

  const [seatModes, setSeatModes] = useState<Record<string, TableSeatOccupant>>({
    gm: "ai",
    bai: "me",
    liu: "ai",
    su: "open",
    yan: "ai",
    shuang: "ai",
  });

  const [previewInviteSeatId, setPreviewInviteSeatId] = useState<string | null>(null);

  const [previewInvites, setPreviewInvites] = useState<Record<string, string>>({
    su: "https://fireside.local/join/inv_demo_suwanqing",
  });

  const [inviteCopied, setInviteCopied] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const [sizeChoice, setSizeChoice] = useState<TableReadSize>("md");

  const [extraItems, setExtraItems] = useState<MockStoryItem[]>([]);
  const [beatIndex, setBeatIndex] = useState(0);
  const [rollResolved, setRollResolved] = useState(false);
  const [rollFormula, setRollFormula] = useState<PreviewRollFormula>("1d20+4");
  const activeRollPreset = PREVIEW_ROLL_PRESETS.find((preset) => preset.value === rollFormula) ?? PREVIEW_ROLL_PRESETS[0];

  const [speech, setSpeech] = useState("");
  const [actionText, setActionText] = useState("");
  const [gmText, setGmText] = useState("");

  const [msgTab, setMsgTab] = useState<"whispers" | "ooc">("whispers");
  const [whispers, setWhispers] = useState<MockWhisper[]>([...MOCK_WHISPERS]);
  const [whisperSeat, setWhisperSeat] = useState("bai");
  const [whisperDraft, setWhisperDraft] = useState("");
  const [oocList, setOocList] = useState<MockOoc[]>([...MOCK_OOC]);
  const [oocDraft, setOocDraft] = useState("");

  const [playerNote, setPlayerNote] = useState("## 亭中疑点\n\n- **后院西窗**：窗台积雪像是被袖风拂净的\n- **燕十三**：剑鞘尾端沾有渡口青苔\n\n> 问问苏晚晴是否闻出茶里有断肠草气味。");
  const [gmNote, setGmNote] = useState("## 进度追踪\n\n- 雪停之前 **[2/4]**：玩家已察觉下毒与后院脚步\n- 若白小楼推开后窗，触发**枯井暗影**线");
  const [noteSaving, setNoteSaving] = useState(false);

  const [gmPlan, setGmPlan] = useState(MOCK_GM_PLAN);
  const [editingPlan, setEditingPlan] = useState(false);
  const [planDraft, setPlanDraft] = useState("");
  const [bookQuery, setBookQuery] = useState("");

  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const jumpTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const noteTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const reduced = useReducedMotion();

  useEffect(() => () => {
    clearTimeout(toastTimer.current);
    clearTimeout(jumpTimer.current);
    clearTimeout(noteTimer.current);
  }, []);

  useEffect(() => {
    const el = tableRef.current;

    if (!el) return;
    setContainerWidth(el.clientWidth);

    const observer = new ResizeObserver((entries) => {
      const width = entries.at(0)?.contentRect.width ?? el.clientWidth;

      if (width > 0) setContainerWidth(Math.round(width));
    });

    observer.observe(el);

    return () => { observer.disconnect(); };
  }, []);

  const flashToast = (text: string) => {
    setToast(text);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => { setToast(null); }, 2000);
  };

  const applyPreviewState = (nextRole: PreviewRole, nextScenario: PreviewScenario) => {
    const lKeys = leftKeysFor(nextRole, nextScenario);
    const rKeys = rightKeysFor(nextRole, nextScenario);
    const nextNonce = scenarioNonce + 1;
    setScenarioNonce(nextNonce);
    setLeftTab(lKeys[0]);
    setRightTab(rKeys[0]);
    setLeftCollapsed(false);
    setRightCollapsed(nextScenario === "ended" || nextRole === "spectator");
    setRollResolved(false);
    setComposerFocused(false);
    setPreviewError(nextScenario === "error" ? "AI 响应超时，请稍后重试" : null);
    setPace(nextScenario === "paused" ? "paused" : nextScenario === "waiting" ? "turns" : "free");

    setSeatModes((prev) => ({
      ...prev,
      gm: nextRole === "gm" ? "me" : "ai",
      bai: nextRole === "player" ? "me" : "ai",
    }));

    if (nextScenario === "reading" || nextScenario === "typing") {
      setExtraItems(buildDemoRoundItems(0, `sc_${String(nextNonce)}`));
      setBeatIndex(1);

      if (nextScenario === "typing") {
        setSpeech(nextRole === "player" ? "先别急着动手，先听听院外动静" : "");
        setActionText("");
        setGmText(nextRole === "gm" ? "风雪骤紧，檐角忽地坠下一团雪" : "");
      } else {
        setSpeech("");
        setActionText("");
        setGmText("");
      }
    } else {
      setExtraItems([]);
      setSpeech("");
      setActionText("");
      setGmText("");
    }
  };

  const handleRoleChange = (nextRole: PreviewRole) => {
    setRole(nextRole);
    applyPreviewState(nextRole, scenario);
  };

  const handleScenarioChange = (nextScenario: PreviewScenario) => {
    setScenario(nextScenario);
    applyPreviewState(role, nextScenario);
  };

  const leftKeys = leftKeysFor(role, scenario);
  const rightKeys = rightKeysFor(role, scenario);
  const activeLeft = leftKeys.includes(leftTab) ? leftTab : leftKeys[0];
  const activeRight = rightKeys.includes(rightTab) ? rightTab : rightKeys[0];

  const items = useMemo(
    () => [...MOCK_STORY_ITEMS, ...extraItems],
    [extraItems],
  );

  const chapters = useMemo(() => {
    const list: { id: string; index: number; title: string; meta: string; current: boolean }[] = [];

    for (const item of items) {
      if (item.kind !== "scene") continue;
      list.push({ id: item.id, index: list.length + 1, title: item.text, meta: item.meta ?? "", current: false });
    }

    const last = list.at(-1);

    if (last) last.current = true;

    return list;
  }, [items]);

  const rolls = useMemo(() => {
    const list: { id: string; roll: MockRoll }[] = [];

    for (const item of items) {
      if (item.kind !== "roll" || !item.roll) continue;

      if (item.gmOnly && role === "player") continue;
      list.push({ id: item.id, roll: item.roll });
    }

    return list;
  }, [items, role]);

  const rollIndexItems = useMemo(
    () => rolls.map(({ id, roll }) => ({
      id,
      actor: roll.actor,
      reason: roll.reason,
      formula: roll.formula,
      value: roll.value,
      outcome: roll.outcome,
      verdictLabel: roll.verdictLabel,
      secret: roll.secret,
    })),
    [rolls],
  );

  const currentSceneTitle = chapters.at(-1)?.title ?? "第一幕 · 春风亭外";
  const currentSceneMeta = chapters.at(-1)?.meta ?? "大雪初落 · 亥时";

  const visibleSeats = useMemo(() => {
    if (role === "player") return MOCK_SEATS.filter((seat) => seat.present);

    return MOCK_SEATS;
  }, [role]);

  const pendingSpeakers = useMemo<readonly string[]>(() => {
    if (scenario === "ended") return [];

    if (scenario === "myTurn") return ["bai"];

    if (scenario === "waiting" || pace === "turns") return ["liu"];

    return [];
  }, [pace, scenario]);

  const castMembers = useMemo<CastMemberItem[]>(() => visibleSeats.map((seat) => {
    const mine = (role === "player" && seat.id === "bai") || (role === "gm" && seat.id === "gm");
    const thinking = scenario === "drafting" && seat.id === "gm";
    const turn = scenario !== "ended" && pendingSpeakers.includes(seat.id);
    const mode = seatModes[seat.id] ?? "ai";

    const badge = mine
      ? <Tag tone="you">你</Tag>
      : mode === "open"
        ? (
          <span className="fs-cast__open" role="img" title="空位" aria-label="空位">
            <Icon name="link" size={11} />
          </span>
        )
        : undefined;

    return {
      id: seat.id,
      name: seat.name,
      avatar: (
        <Avatar
          name={seat.name}
          initial={seat.initial}
          tone={seat.role === "gm" ? "gm" : "seat"}
          seatColor={seat.seatColor}
          away={!seat.present}
        />
      ),
      badge,
      turn,
      mine,
      away: !seat.present,
      thinking,
      gm: seat.role === "gm",
    };
  }), [pendingSpeakers, role, scenario, seatModes, visibleSeats]);

  const presentCount = useMemo(() => MOCK_SEATS.filter((seat) => seat.present).length, []);
  const baiSeat = MOCK_SEATS[1];

  const livePlaybackItems = useMemo(
    () => extraItems.map((item): PlaybackSourceEvent & { readonly raw: MockStoryItem } => ({
      id: item.id,
      kind: item.kind,
      text: item.text,
      authorSeatId: item.seatId ?? null,
      speaker: item.speaker,
      isOwn: Boolean(item.isOwn),
      raw: item,
    })),
    [extraItems],
  );

  const previewViewKey = `preview:${role}:${scenario}:${String(scenarioNonce)}`;

  const playback = useStoryPlayback({
    liveEvents: livePlaybackItems,
    viewKey: previewViewKey,
  });

  const liveStageRolls = useMemo<readonly RollStageEntry[]>(() => {
    const entries: RollStageEntry[] = [];

    for (const beat of playback.visibleBeats) {
      if (beat.partIndex !== 0) continue;
      const item = beat.event.raw;

      if (item.kind !== "roll" || !item.roll) continue;
      entries.push({
        id: item.id,
        roll: item.roll,
        actor: item.roll.actor,
        targetElementId: `preview-evt-${item.id}`,
      });
    }

    return entries;
  }, [playback.visibleBeats]);

  const rollStage = useRollStage({
    viewKey: previewViewKey,
    liveRolls: liveStageRolls,
  });

  const visibleBeatCount = playback.visibleBeats.length;

  const follow = useFollowLatest({
    container: feedRef,
    active: !playback.activeSettled || (!playback.hasLocalWork && scenario === "drafting"),
    pulse: visibleBeatCount + (scenario === "drafting" ? 1 : 0) + (scenario === "roll" && !rollResolved ? 1 : 0),
    itemPulse: visibleBeatCount + (scenario === "ended" && !playback.hasLocalWork ? 1 : 0),
    viewKey: previewViewKey,
  });

  useTableDockMetrics({
    host: mainRef,
    scroller: feedRef,
    dock: dockRef,
    dockHidden: follow.away,
  });

  const jumpTo = (itemId: string) => {
    playback.flushThrough(itemId);

    const scrollNow = () => {
      const el = document.getElementById(`preview-evt-${itemId}`);

      if (el) {
        el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
        setHighlightedId(itemId);
        clearTimeout(jumpTimer.current);
        jumpTimer.current = setTimeout(() => { setHighlightedId(null); }, 1500);
      }
    };

    if (document.getElementById(`preview-evt-${itemId}`)) scrollNow();
    else requestAnimationFrame(scrollNow);
  };

  const triggerDemoRound = () => {
    const added = buildDemoRoundItems(beatIndex, String(Date.now()));
    setBeatIndex((idx) => idx + 1);
    setExtraItems((prev) => [...prev, ...added]);
  };

  const handleSkipTurn = () => {
    setComposerFocused(false);
    triggerDemoRound();
  };

  const handleRetryError = () => {
    setPreviewError(null);
    triggerDemoRound();
  };

  const handlePlayerSend = () => {
    const sp = speech.trim();
    const ac = actionText.trim();

    if (!sp && !ac) return;
    const added: MockStoryItem[] = [];

    if (sp) {
      added.push({
        id: `evt_ps_${String(Date.now())}`,
        kind: "speech",
        seatId: "bai",
        speaker: "白小楼",
        text: sp,
        isOwn: true,
      });
    }

    if (ac) {
      added.push({
        id: `evt_pa_${String(Date.now())}`,
        kind: "action",
        seatId: "bai",
        speaker: "白小楼",
        text: ac,
        isOwn: true,
      });
    }

    setExtraItems((prev) => [...prev, ...added]);
    setSpeech("");
    setActionText("");
  };

  const handleGmSend = () => {
    const text = gmText.trim();

    if (!text) return;
    setExtraItems((prev) => [
      ...prev,
      {
        id: `evt_gm_${String(Date.now())}`,
        kind: "narration",
        seatId: "gm",
        text,
        isOwn: true,
      },
    ]);
    setGmText("");
  };

  const handleRollAction = () => {
    const roll = activeRollPreset.sample();

    setExtraItems((prev) => [
      ...prev,
      {
        id: `evt_roll_${String(Date.now())}`,
        kind: "roll",
        seatId: "bai",
        text: "",
        liveCheck: true,
        roll,
      },
    ]);
    setRollResolved(true);
  };

  const seatColorById = (id?: string) => MOCK_SEATS.find((seat) => seat.id === id)?.seatColor;

  const sendWhisper = (targetSeatId: string) => {
    const text = whisperDraft.trim();

    if (!text) return;
    setWhispers((prev) => [
      ...prev,
      { id: `w_${String(Date.now())}`, seatId: targetSeatId, fromGm: role === "gm", text },
    ]);
    setWhisperDraft("");
  };

  const sendOoc = () => {
    const text = oocDraft.trim();

    if (!text) return;
    const author = role === "player" ? "白小楼" : role === "gm" ? "GM" : "房主";
    setOocList((prev) => [...prev, { id: `o_${String(Date.now())}`, author, text }]);
    setOocDraft("");
  };

  const handleNoteChange = (next: string, isGmNote: boolean) => {
    if (isGmNote) setGmNote(next);
    else setPlayerNote(next);
    setNoteSaving(true);
    clearTimeout(noteTimer.current);
    noteTimer.current = setTimeout(() => { setNoteSaving(false); }, 320);
  };

  const layoutSummary = scenario === "ended"
    ? "通栏顶栏 · 左：本局索引与档案 · 右：默认收起"
    : role === "player"
      ? "通栏顶栏 · 左：场记·人物 · 右：IM 对话·笔记（含 GM 透露）"
      : role === "gm"
        ? "通栏顶栏 · 左：场记·模组书 · 右：GM·IM 对话·主持记录"
        : "通栏顶栏 · 左：场记·模组·档案 · 右：默认收起（按需展开场外）";

  const playerReveals = useMemo<NotebookRevealItem[]>(
    () => baiSeat.clues.map((clue) => ({
      id: clue.id,
      title: clue.title,
      isNew: clue.isNew,
      content: <p>{clue.text}</p>,
    })),
    [baiSeat.clues],
  );

  const renderLeftPanel = (): ReactNode => {
    if (activeLeft === "scene") {
      return (
        <div className="fs-col__pad fs-panel-stack">
          <SceneHeading title={currentSceneTitle} meta={currentSceneMeta} />

          <PanelSection
            title="在场"
            meta={presentCount}
            actions={(
              <ScenePaceBadge
                pace={scenario === "ended" ? "ended" : pace}
                label={scenario === "ended" ? "已结束" : pace === "free" ? "自由发言" : pace === "turns" ? "轮流发言" : "已暂停"}
                live={scenario !== "ended" && pace !== "paused"}
              />
            )}
          >
            <CastMemberList items={castMembers} />
          </PanelSection>

          <PanelSection title="本局幕次" meta={chapters.length}>
            <ChapterList items={chapters} onSelect={(chapter) => { jumpTo(chapter.id); }} />
          </PanelSection>
        </div>
      );
    }

    if (activeLeft === "card") {
      return (
        <div className="fs-col__pad">
          <section className="fs-sheet" aria-label="白小楼的人物文档">
            <header className="fs-sheet__head">
              <Avatar name={baiSeat.name} initial={baiSeat.initial} tone="seat" seatColor={baiSeat.seatColor} size="lg" />
              <div>
                <h3>{baiSeat.name}</h3>
                <p>{baiSeat.roleLabel}</p>
              </div>
            </header>
            <div className="fs-sheet__section">
              <h4>状态</h4>
              <dl className="fs-facts">
                {baiSeat.states.map((st) => (
                  <div key={st.key} className="is-num">
                    <dt>{st.key}</dt>
                    <dd>{st.value}</dd>
                  </div>
                ))}
              </dl>
            </div>
            <div className="fs-sheet__section">
              <h4>简介</h4>
              <p>{baiSeat.summary}</p>
            </div>
            <div className="fs-sheet__section">
              <h4>正文</h4>
              {baiSeat.body.map((para, idx) => <p key={idx}>{para}</p>)}
            </div>
          </section>
        </div>
      );
    }

    if (activeLeft === "book") {
      const q = bookQuery.trim().toLowerCase();

      const filtered = q
        ? MOCK_BOOK_ENTRIES.filter((entry) => `${entry.path} ${entry.summary} ${entry.body}`.toLowerCase().includes(q))
        : MOCK_BOOK_ENTRIES;

      return (
        <div className="fs-col__pad fs-panel-stack">
          <PanelSection title="模组文档" meta={filtered.length}>
            <SearchField label="搜索模组文档" placeholder="搜索路径、正文或属性" value={bookQuery} onChange={setBookQuery} />
            <div className="fs-panel-stack fs-panel-stack--spaced">
              {filtered.map((entry) => (
                <Disclosure key={entry.id} label={entry.path}>
                  <div className="wb-book-entry">
                    <small>{entry.docType}</small>
                    <p>{entry.summary}</p>
                    <dl className="fs-facts">
                      {entry.facts.map((fact) => (
                        <div key={fact.key} className="is-num">
                          <dt>{fact.key}</dt>
                          <dd>{fact.value}</dd>
                        </div>
                      ))}
                    </dl>
                    <p>{entry.body}</p>
                  </div>
                </Disclosure>
              ))}
            </div>
          </PanelSection>
        </div>
      );
    }

    if (activeLeft === "archive") {
      const archiveSeats = MOCK_SEATS.filter((seat) => seat.role !== "gm");
      const threadMsgs = whispers.filter((msg) => msg.seatId === whisperSeat);

      return (
        <div className="fs-col__pad fs-panel-stack">
          <PanelSection title="本局计划">
            <div className="fs-note-card"><p>{gmPlan}</p></div>
          </PanelSection>

          <PanelSection title="主持记录">
            <div className="fs-note-card"><p>{gmNote}</p></div>
          </PanelSection>

          <PanelSection title="人物档案" meta={archiveSeats.length}>
            <div className="fs-archive-seats">
              {archiveSeats.map((seat) => (
                <Disclosure key={seat.id} label={`${seat.name} · ${seat.roleLabel}`}>
                  <div className="wb-book-entry">
                    <p>{seat.summary}</p>
                    {seat.clues.length > 0 ? (
                      <ul className="fs-know">
                        {seat.clues.map((clue) => (
                          <li key={clue.id} className="fs-know__item is-revealed">
                            <div className="fs-know__head"><h4>{clue.title}</h4></div>
                            <p>{clue.text}</p>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                </Disclosure>
              ))}
            </div>
          </PanelSection>

          <PanelSection title="私信记录（只读）">
            <div className="fs-whisper">
              <Select
                aria-label="查看角色私信"
                value={whisperSeat}
                options={archiveSeats.map((seat) => ({ value: seat.id, label: seat.name }))}
                onChange={setWhisperSeat}
              />
              {threadMsgs.length > 0 ? (
                <ul className="fs-whisper__list">
                  {threadMsgs.map((msg) => (
                    <li key={msg.id} className={msg.revealTitle ? "fs-whisper__reveal" : `fs-whisper__msg${msg.fromGm ? " is-mine" : ""}`}>
                      {msg.revealTitle ? <small><Icon name="eye" size={14} />GM 透露：{msg.revealTitle}</small> : null}
                      <p>{msg.text}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState tone="quiet" icon="mail" title="静悄悄的。" />
              )}
            </div>
          </PanelSection>
        </div>
      );
    }

    return (
      <div className="fs-col__pad fs-panel-stack">
        <PanelSection title="本局幕次" meta={chapters.length}>
          <ChapterList
            items={chapters}
            ariaLabel="本局幕次索引"
            showCurrentBadge={false}
            onSelect={(chapter) => { jumpTo(chapter.id); }}
          />
        </PanelSection>

        <PanelSection title="关键检定" meta={rollIndexItems.length}>
          <RollIndexList items={rollIndexItems} onSelect={(roll) => { jumpTo(roll.id); }} />
        </PanelSection>

        <PanelSection title="揭示过的线索" meta={baiSeat.clues.length} tone="private">
          <ul className="fs-know">
            {baiSeat.clues.map((clue) => (
              <li key={clue.id} className="fs-know__item is-revealed">
                <div className="fs-know__head"><h4>{clue.title}</h4></div>
                <p>{clue.text}</p>
              </li>
            ))}
          </ul>
        </PanelSection>
      </div>
    );
  };

  const renderRightPanel = (): ReactNode => {
    if (activeRight === "gm") {
      const others = MOCK_SEATS.filter((seat) => seat.role !== "gm");

      return (
        <div className="fs-col__pad fs-panel-stack">
          <PanelSection title="发言节奏">
            <Segmented block aria-label="发言节奏" value={pace} options={PACE_OPTIONS} onChange={setPace} />
          </PanelSection>

          <PanelSection title="桌上操作">
            <ActionRow>
              <Button size="sm" onClick={() => { flashToast("预览：已打开「扮演路人」"); }}>扮演路人</Button>
              <Button size="sm" onClick={() => { flashToast("预览：已打开「本局计算器」"); }}>本局计算器</Button>
              <Button size="sm" onClick={() => { flashToast("预览：已打开「主持掷骰」"); }}>主持掷骰</Button>
            </ActionRow>
          </PanelSection>

          <PanelSection title="座位" meta={others.length}>
            <SeatList>
              {others.map((seat) => (
                <SeatCard
                  key={seat.id}
                  compact
                  seatColor={seat.seatColor}
                  dimmed={!seat.present}
                  avatar={<Avatar name={seat.name} initial={seat.initial} tone="seat" seatColor={seat.seatColor} away={!seat.present} />}
                  name={seat.name}
                  subtitle={seat.present ? undefined : "不在场"}
                  control={
                    <Button size="sm" onClick={() => { flashToast(`已点名 ${seat.name} 发言`); }}>点名</Button>
                  }
                />
              ))}
            </SeatList>
          </PanelSection>

          <PanelSection
            title="本局计划"
            actions={!editingPlan ? (
              <Button size="sm" variant="ghost" onClick={() => { setPlanDraft(gmPlan); setEditingPlan(true); }}>编辑计划</Button>
            ) : undefined}
          >
            {editingPlan ? (
              <>
                <TextArea aria-label="计划正文" rows={5} value={planDraft} onChange={setPlanDraft} />
                <ActionRow align="end">
                  <Button size="sm" onClick={() => { setEditingPlan(false); }}>取消</Button>
                  <Button size="sm" onClick={() => { setGmPlan(planDraft); setEditingPlan(false); flashToast("已保存本局计划"); }}>保存</Button>
                </ActionRow>
              </>
            ) : (
              <div className="fs-note-card"><p>{gmPlan}</p></div>
            )}
          </PanelSection>
        </div>
      );
    }

    if (activeRight === "note") {
      const isGmNote = role === "gm";
      const currentNote = isGmNote ? gmNote : playerNote;
      const canEdit = scenario !== "ended";

      return (
        <div className="fs-col__fill">
          <TableNotebookShell
            title={isGmNote ? "主持记录" : "自由笔记本"}
            statusLabel={canEdit ? (noteSaving ? "正在保存…" : "已自动保存") : undefined}
            statusTone={noteSaving ? "busy" : "idle"}
            reveals={isGmNote ? [] : playerReveals}
          >
            <DocumentEditor
              key={isGmNote ? "preview-gm-note" : "preview-player-note"}
              compact
              label="笔记正文"
              value={currentNote}
              readOnly={!canEdit}
              placeholder={isGmNote ? "记下脉络、伏笔与待办…" : "记下线索、猜想与人物关系…"}
              onChange={(next) => { handleNoteChange(next, isGmNote); }}
            />
          </TableNotebookShell>
        </div>
      );
    }

    const myOocAuthor = role === "player" ? "白小楼" : role === "gm" ? "GM" : "房主";

    const oocChatItems: ChatMessageItem[] = oocList.map((msg, index) => {
      const mine = msg.author === myOocAuthor;
      const prev = index > 0 ? oocList[index - 1] : undefined;
      const seat = MOCK_SEATS.find((item) => item.name === msg.author);

      return {
        kind: "message",
        id: msg.id,
        sender: msg.author,
        text: msg.text,
        mine,
        grouped: prev?.author === msg.author,
        seatColor: seat?.seatColor,
      };
    });

    const renderOocChat = () => (
      <section className="fs-chat fs-chat--ooc" aria-label="场外讨论">
        <ChatThreadView
          variant="ooc"
          messages={oocChatItems}
          threadKey={`preview-ooc:${role}`}
          emptyState={<EmptyState tone="quiet" icon="users" title="桌边安静着。" />}
        />
        {scenario !== "ended" ? (
          <ChatComposerBar
            value={oocDraft}
            onChange={setOocDraft}
            onSubmit={sendOoc}
            inputLabel="场外消息"
            placeholder="说点场外话…"
            sendLabel="发送讨论"
          />
        ) : null}
      </section>
    );

    if (activeRight === "ooc") {
      return <div className="fs-col__fill">{renderOocChat()}</div>;
    }

    const activeSeat = role === "player" ? "bai" : whisperSeat;
    const threadMsgs = whispers.filter((msg) => msg.seatId === activeSeat);
    const otherSeats = MOCK_SEATS.filter((seat) => seat.role !== "gm");
    const peerSeat = otherSeats.find((seat) => seat.id === activeSeat);

    const whisperChatItems: ChatMessageItem[] = threadMsgs.map((msg, index) => {
      if (msg.revealTitle) {
        return { kind: "reveal", id: msg.id, title: msg.revealTitle, text: msg.text };
      }

      const mine = role === "gm" ? msg.fromGm : !msg.fromGm;
      const prev = index > 0 ? threadMsgs[index - 1] : undefined;
      const prevMine = prev && !prev.revealTitle ? (role === "gm" ? prev.fromGm : !prev.fromGm) : null;

      return {
        kind: "message",
        id: msg.id,
        sender: msg.fromGm ? "GM" : (peerSeat?.name ?? "玩家"),
        text: msg.text,
        mine,
        grouped: prevMine === mine,
        seatColor: !msg.fromGm ? peerSeat?.seatColor : undefined,
      };
    });

    return (
      <div className="fs-col__fill">
        <ChatMessagesShell activeTab={msgTab} onChangeTab={setMsgTab}>
          {msgTab === "whispers" ? (
            <div className="fs-chat">
              {role === "gm" ? (
                <ChatPeerSelector
                  peers={otherSeats.map((seat) => ({ id: seat.id, name: seat.name, seatColor: seat.seatColor }))}
                  selectedId={whisperSeat}
                  onSelect={setWhisperSeat}
                />
              ) : null}
              <ChatThreadView
                messages={whisperChatItems}
                threadKey={`preview-whisper:${role}:${activeSeat}`}
                emptyState={<EmptyState tone="quiet" icon="mail" title="静悄悄的。" />}
              />
              {scenario !== "ended" ? (
                <ChatComposerBar
                  value={whisperDraft}
                  onChange={setWhisperDraft}
                  onSubmit={() => { sendWhisper(activeSeat); }}
                  inputLabel="私信内容"
                  placeholder={role === "gm" ? `回复${peerSeat?.name ?? "这位玩家"}…` : "私下告诉 GM…"}
                  sendLabel="发送私信"
                  privateTone
                />
              ) : null}
            </div>
          ) : renderOocChat()}
        </ChatMessagesShell>
      </div>
    );
  };

  const pendingRollVisible = scenario === "roll" && !rollResolved;
  const rollIsMine = pendingRollVisible && role === "player";
  const myTurn = scenario !== "ended" && role === "player" && pendingSpeakers.includes("bai");
  const hasComposerDraft = (role === "player" && Boolean(speech.trim() || actionText.trim())) || (role === "gm" && Boolean(gmText.trim()));

  const dockSeats = useMemo<readonly DockSeatInfo[]>(() => MOCK_SEATS.map((seat) => {
    const occupant = seatModes[seat.id] ?? "ai";
    const isHumanOccupant = occupant !== "ai" || (seat.id === "bai" && scenario === "myTurn");

    return {
      id: seat.id,
      role: seat.role,
      name: seat.name,
      occupant_kind: isHumanOccupant ? "human" : "ai",
    };
  }), [scenario, seatModes]);

  const dockSnapshot = useMemo<DockGameSnapshot>(() => ({
    status: scenario === "ended" ? "ended" : "active",
    pace,
    busy: scenario === "drafting",
    working_seat_id: scenario === "drafting" ? "gm" : null,
    error: previewError,
    my_seat_id: role === "player" ? "bai" : role === "gm" ? "gm" : null,
    me_role: role === "player" ? "player" : role === "gm" ? "gm" : null,
    pending_speakers: pendingSpeakers,
    pending_roll_seat_id: pendingRollVisible ? "bai" : null,
    seats: dockSeats,
  }), [dockSeats, pace, pendingRollVisible, pendingSpeakers, previewError, role, scenario]);

  const dock = useMemo(() => resolveTableDock({
    game: dockSnapshot,
    hasLocalWork: playback.hasLocalWork,
    composerFocused,
    hasComposerDraft,
  }), [composerFocused, dockSnapshot, hasComposerDraft, playback.hasLocalWork]);

  const showEnded = dock.showEnded;
  const canCompose = !showEnded && (role === "player" || role === "gm");

  const dockStateSummary = showEnded
    ? "底栏：终局条（EndedDockStrip）"
    : dock.fullPlaybackCard
      ? "底栏：单焦点整卡推进区（点卡 / Space / 点空白推进）"
      : dock.compactPlaybackNotice
        ? "底栏：打字保护（顶边紧凑未读条 + 保留发言草稿）"
        : previewError
          ? "底栏：报错重试条（TableDockStatus · danger）"
          : pendingRollVisible
            ? "底栏：掷骰焦点卡（RollPromptCard）"
            : dock.spectatorCanAdvance
              ? "底栏：旁观空闲推进卡（点继续推下一轮）"
              : dock.statusMessage
                ? `底栏：安静状态提示（${dock.statusMessage}）`
                : myTurn
                  ? "底栏：被点名发言（炉火底光 · 轮到你）"
                  : dock.canPlayerSkip
                    ? "底栏：自由发言（含独立「跳过」）"
                    : role === "gm"
                      ? "底栏：真人 GM 叙述框"
                      : layoutSummary;

  const canReplayScenario = (scenario === "reading" && !playback.hasLocalWork)
    || (scenario === "typing" && !playback.hasLocalWork)
    || (scenario === "roll" && rollResolved)
    || (scenario === "error" && !previewError);

  const rendered = resolveTableWidths(
    { leftWidth, rightWidth },
    { containerWidth, leftVisible: !leftCollapsed, rightVisible: !rightCollapsed },
  );

  const leftMax = clampWingWidth(
    "left",
    TABLE_WING_LIMITS.left.max,
    containerWidth > 0 ? containerWidth : undefined,
    rightCollapsed ? 0 : rendered.rightWidth,
  );

  const rightMax = clampWingWidth(
    "right",
    TABLE_WING_LIMITS.right.max,
    containerWidth > 0 ? containerWidth : undefined,
    leftCollapsed ? 0 : rendered.leftWidth,
  );

  const renderedLeft = rendered.leftWidth;
  const renderedRight = rendered.rightWidth;

  const tableClass = [
    "fs-table",
    "fs-table--columns",
    resizing ? "is-resizing" : undefined,
    leftCollapsed ? "is-left-collapsed" : undefined,
    rightCollapsed ? "is-right-collapsed" : undefined,
  ].filter(Boolean).join(" ");

  const tableStyle: TableGridStyle = {
    "--table-left": `${String(renderedLeft)}px`,
    "--table-right": `${String(renderedRight)}px`,
  };

  const previewErrorStrip = previewError ? (
    <TableDockStatus
      tone="danger"
      compact
      message={`没能接着往下写：${previewError}`}
      action={dock.canRetryError ? (
        <Button size="sm" onClick={handleRetryError}>继续重试</Button>
      ) : undefined}
    />
  ) : undefined;

  const previewPlaybackCard = dock.fullPlaybackCard && playback.progress ? (
    <TablePlaybackCard
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      ready={playback.waitingForContinue}
      onAdvance={playback.advance}
    />
  ) : dock.spectatorCanAdvance ? (
    <TablePlaybackCard
      actionLabel="继续"
      ariaLabel="继续下一轮"
      showShortcut={false}
      ready
      onAdvance={triggerDemoRound}
    />
  ) : undefined;

  const previewNotice = dock.compactPlaybackNotice && playback.progress ? (
    <TablePlaybackNotice
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      onAdvance={playback.advance}
    />
  ) : dock.statusMessage && canCompose ? (
    <TableDockStatus compact message={dock.statusMessage} />
  ) : undefined;

  const previewStatusCard = !previewPlaybackCard && dock.statusMessage ? (
    <TableDockStatus message={dock.statusMessage} />
  ) : undefined;

  const gmSeat = MOCK_SEATS.find((seat) => seat.role === "gm");
  const playerSeats = MOCK_SEATS.filter((seat) => seat.role === "player");
  const npcSeats = MOCK_SEATS.filter((seat) => seat.role === "npc");

  const renderPreviewSeatRow = (seat: (typeof MOCK_SEATS)[number]) => {
    const mode = seatModes[seat.id] ?? "ai";
    const mine = mode === "me";
    const hasInvite = Boolean(previewInvites[seat.id]);

    const openInvite = () => {
      if (!previewInvites[seat.id]) {
        setPreviewInvites((prev) => ({
          ...prev,
          [seat.id]: `https://fireside.local/join/inv_${seat.id}_${String(Date.now()).slice(-4)}`,
        }));
      }

      setInviteCopied(false);
      setPreviewInviteSeatId(seat.id);
    };

    const assignSeat = (next: TableSeatOccupant) => {
      if (next === "open" && mode === "open") {
        openInvite();

        return;
      }

      setSeatModes((prev) => {
        const updated = { ...prev };

        if (next === "me") {
          for (const key of Object.keys(updated)) {
            if (updated[key] === "me") updated[key] = "ai";
          }
        }

        updated[seat.id] = next;

        return updated;
      });

      if (next === "open") {
        openInvite();
      } else if (next === "me") {
        if (seat.role === "gm") handleRoleChange("gm");
        else handleRoleChange("player");
      } else if (mine) {
        handleRoleChange("spectator");
      }
    };

    return (
      <SeatCard
        key={seat.id}
        compact
        className="table-seat"
        seatColor={seat.seatColor}
        highlight={mine}
        avatar={<Avatar name={seat.name} initial={seat.initial} tone={seat.role === "gm" ? "gm" : "seat"} seatColor={seat.seatColor} />}
        name={seat.name}
        badge={mine ? <Tag tone="you">你</Tag> : hasInvite ? (
          <span className="fs-seat-invite-badge" role="img" title="已发邀请" aria-label="已发邀请">
            <Icon name="link" size={12} />
          </span>
        ) : null}
        control={(
          <Segmented<TableSeatOccupant>
            block
            className="fs-seat-seg"
            aria-label={`${seat.name}由谁来`}
            value={mode}
            options={seat.role === "gm" ? GM_OCCUPANT_OPTIONS : SEAT_OCCUPANT_OPTIONS}
            onChange={assignSeat}
          />
        )}
      />
    );
  };

  const inviteSeat = previewInviteSeatId ? MOCK_SEATS.find((seat) => seat.id === previewInviteSeatId) ?? null : null;

  return (
    <div className="wb-table-shell">
      <div className="wb-table-bar" role="region" aria-label="牌桌预览控制条">
        <div className="wb-table-bar__group">
          <span className="wb-table-bar__label">视角</span>
          <Segmented<PreviewRole> aria-label="切换预览视角" value={role} options={ROLE_OPTIONS} onChange={handleRoleChange} />
        </div>
        <div className="wb-table-bar__group">
          <span className="wb-table-bar__label">状态</span>
          <Segmented<PreviewScenario> aria-label="切换预览状态" value={scenario} options={SCENARIO_OPTIONS} onChange={handleScenarioChange} />
        </div>
        {scenario === "roll" ? (
          <div className="wb-table-bar__group">
            <span className="wb-table-bar__label">骰式</span>
            <Segmented<PreviewRollFormula>
              aria-label="切换预览骰式"
              value={rollFormula}
              options={PREVIEW_ROLL_OPTIONS}
              onChange={(next) => {
                setRollFormula(next);
                setRollResolved(false);
              }}
            />
          </div>
        ) : null}
        <div className="wb-table-bar__meta">
          {canReplayScenario ? (
            <Button size="sm" variant="ghost" onClick={() => { applyPreviewState(role, scenario); }}>
              重放本态
            </Button>
          ) : null}
          <span className="wb-table-bar__hint">{dockStateSummary}</span>
        </div>
      </div>

      <div
        className="wb-table-stage"
        data-read-size={sizeChoice}
      >
        {toast ? <div className="wb-preview-toast" role="status">{toast}</div> : null}

        <div className="fs-table-shell">
          <TableTopBar
            back={(
              <Button size="sm" variant="ghost" className="fs-topbar__back" aria-label="返回大厅" onClick={() => { flashToast("预览模式：返回大厅"); }}>
                <Icon name="back" size={14} />
                <span>大厅</span>
              </Button>
            )}
            title="春风亭·雪夜刀"
            sceneTitle={leftCollapsed || activeLeft !== "scene" ? currentSceneTitle : undefined}
            onOpenSeats={() => { setSeatsOpen(true); }}
            wings={{
              leftOpen: !leftCollapsed,
              onToggleLeft: () => { setLeftCollapsed((v) => !v); },
              showRight: true,
              rightOpen: !rightCollapsed,
              onToggleRight: () => { setRightCollapsed((v) => !v); },
            }}
            optionsMenu={(
              <TableOptionsMenu
                themeId={theme.id}
                themeName={theme.name}
                themeAccentColor={theme.colors.accent}
                themePresets={THEME_PRESET_OPTIONS}
                onSelectThemePreset={onSelectTheme}
                readSize={sizeChoice}
                onChangeReadSize={setSizeChoice}
                footerAction={role !== "player" ? { label: "调用记录", icon: "archive", onClick: () => { flashToast("预览：打开调用记录弹窗"); } } : undefined}
              />
            )}
          />

          <div ref={tableRef} className={tableClass} style={tableStyle}>
            <aside
              className={`fs-col fs-col--side${leftCollapsed ? " is-collapsed" : ""}`}
              aria-label="只读资料与场记"
              aria-hidden={leftCollapsed || undefined}
              inert={leftCollapsed || undefined}
            >
              <Tabs
                panel
                value={activeLeft}
                items={leftKeys.map((key) => ({
                  key,
                  label: labelFor(key, role),
                }))}
                onChange={setLeftTab}
              >
                {renderLeftPanel()}
              </Tabs>
            </aside>

            <section ref={mainRef} className="fs-col fs-col--main" aria-label="故事">
              {!leftCollapsed ? (
                <WingResizeHandle
                  side="left"
                  value={renderedLeft}
                  min={TABLE_WING_LIMITS.left.min}
                  max={leftMax}
                  label="调整左栏宽度"
                  onChange={setLeftWidth}
                  onCommit={setLeftWidth}
                  onReset={() => { setLeftWidth(TABLE_WING_LIMITS.left.default); }}
                  onDraggingChange={setResizing}
                />
              ) : null}
              {!rightCollapsed ? (
                <WingResizeHandle
                  side="right"
                  value={renderedRight}
                  min={TABLE_WING_LIMITS.right.min}
                  max={rightMax}
                  label="调整右栏宽度"
                  onChange={setRightWidth}
                  onCommit={setRightWidth}
                  onReset={() => { setRightWidth(TABLE_WING_LIMITS.right.default); }}
                  onDraggingChange={setResizing}
                />
              ) : null}
              <div ref={feedRef} className="fs-read" role="region" aria-label="这一局的记录" tabIndex={-1} onClick={playback.onFeedClick}>
                <div className="fs-read__col table-feed">
                  {groupStateRuns(MOCK_STORY_ITEMS, (item) => item.kind === "state").map((run) => {
                    if (run.kind === "states") {
                      const canInspectPrivate = role !== "player";

                      return (
                        <StateChangeCluster key={run.items[0].item.id}>
                          {run.items.map(({ item }) => (
                            <StateChangeChip
                              key={item.id}
                              id={`preview-evt-${item.id}`}
                              owner={item.stateOwner}
                              label={item.stateKey ?? item.text}
                              previous={item.stateFrom}
                              value={item.stateTo}
                              privateHint={canInspectPrivate ? item.privateHint : undefined}
                              highlighted={highlightedId === item.id}
                            />
                          ))}
                        </StateChangeCluster>
                      );
                    }

                    const { item } = run;

                    if (item.gmOnly && item.kind !== "roll" && role === "player") return null;

                    const seatColor = seatColorById(item.seatId);
                    let body: ReactNode = null;

                    if (item.kind === "scene") {
                      body = <SceneCue title={item.text} meta={item.meta} />;
                    } else if (item.kind === "narration" || item.kind === "speech" || item.kind === "action") {
                      body = (
                        <StoryProseLine
                          kind={item.kind}
                          text={item.text}
                          speaker={item.kind === "narration" ? undefined : item.speaker}
                          seat={seatColor}
                        />
                      );
                    } else if (item.kind === "calc") {
                      body = (
                        <CalcCue
                          reason={item.calcReason}
                          code={item.calcCode}
                          result={item.calcResult}
                          gmOnly={item.gmOnly}
                        />
                      );
                    } else if (item.kind === "roll" && item.roll) {
                      body = item.gmOnly && role === "player"
                        ? <StageCue>GM 在帷幕后掷了骰。</StageCue>
                        : <RollCard roll={item.roll} actor={item.roll.actor} />;
                    }

                    return (
                      <StoryFeedItem key={item.id} id={`preview-evt-${item.id}`} highlighted={highlightedId === item.id}>
                        {body}
                      </StoryFeedItem>
                    );
                  })}

                  {groupStateRuns(playback.visibleBeats, (beat) => beat.event.raw.kind === "state").map((run) => {
                    if (run.kind === "states") {
                      const canInspectPrivate = role !== "player";

                      return (
                        <StateChangeCluster key={run.items[0].item.beatId}>
                          {run.items.map(({ item: beat }) => {
                            const item = beat.event.raw;

                            return (
                              <StateChangeChip
                                key={beat.beatId}
                                id={`preview-evt-${item.id}`}
                                owner={item.stateOwner}
                                label={item.stateKey ?? item.text}
                                previous={item.stateFrom}
                                value={item.stateTo}
                                privateHint={canInspectPrivate ? item.privateHint : undefined}
                                highlighted={highlightedId === item.id}
                              />
                            );
                          })}
                        </StateChangeCluster>
                      );
                    }

                    const { item: beat, index } = run;
                    const item = beat.event.raw;

                    if (item.gmOnly && item.kind !== "roll" && role === "player") return null;

                    const seatColor = seatColorById(item.seatId);
                    const isActiveStreaming = index === playback.activeIndex && beat.streamable && !playback.activeSettled;
                    const previousBeat = index > 0 ? playback.visibleBeats[index - 1] : undefined;

                    const continuedSpeaker = beat.partIndex > 0
                      || (previousBeat !== undefined && previousBeat.event.raw.seatId === item.seatId && previousBeat.event.raw.kind !== "narration");

                    let body: ReactNode = null;

                    if (item.kind === "scene") {
                      body = <SceneCue title={beat.text} meta={item.meta} />;
                    } else if (item.kind === "narration" || item.kind === "speech" || item.kind === "action") {
                      body = (
                        <StoryProseLine
                          kind={item.kind}
                          text={beat.text}
                          speaker={item.kind === "narration" || continuedSpeaker ? undefined : item.speaker}
                          seat={seatColor}
                          reveal={isActiveStreaming}
                          onComplete={isActiveStreaming ? playback.markActiveSettled : undefined}
                        />
                      );
                    } else if (item.kind === "roll" && item.roll) {
                      body = (
                        <RollCard
                          roll={item.roll}
                          actor={item.roll.actor}
                          staging={rollStage.isStaging(item.id)}
                          landed={rollStage.landedId === item.id}
                        />
                      );
                    }

                    return (
                      <StoryFeedItem
                        key={beat.beatId}
                        id={beat.partIndex === 0 ? `preview-evt-${item.id}` : undefined}
                        continuation={beat.partIndex > 0}
                        highlighted={beat.partIndex === 0 && highlightedId === item.id}
                      >
                        {body}
                      </StoryFeedItem>
                    );
                  })}

                  {!playback.hasLocalWork && scenario === "drafting" ? (
                    <>
                      <DraftLine
                        field="narration"
                        speaker="GM"
                        live
                        text="雪势忽转急骤，檐下**琉璃灯**晃出一道*长影*，恰落在后院月亮门的`门环`上"
                      />
                      <ThinkingCue gm />
                    </>
                  ) : null}

                  {showEnded ? (
                    <EndedRecapCard
                      id="preview-ended-recap"
                      stats={{
                        durationLabel: "48 分钟",
                        sceneCount: chapters.length,
                        rollCount: rolls.length,
                        critSuccessCount: 1,
                        critFailCount: 1,
                      }}
                      clues={baiSeat.clues.map((clue) => ({ key: clue.id, title: clue.title, text: clue.text }))}
                      lastLines={[
                        {
                          key: "line-su",
                          speaker: "苏晚晴",
                          text: "别动那壶凉茶。苦杏气藏在松烟底下，是三日断魂散的引子。",
                          seatColor: "var(--seat-3)",
                        },
                        {
                          key: "line-yan",
                          speaker: "燕十三",
                          text: "柳兄若想看我这柄剑，大可走近两步，不必隔着炭火眯眼。",
                          seatColor: "var(--seat-4)",
                        },
                      ]}
                      actions={(
                        <>
                          <Button size="sm" variant="primary" onClick={() => { handleScenarioChange("free"); }}>再开一局</Button>
                          <Button size="sm" onClick={() => { flashToast("预览：已导出回放记录"); }}>
                            <Icon name="download" size={14} />
                            <span>导出记录</span>
                          </Button>
                        </>
                      )}
                    />
                  ) : null}
                </div>
              </div>

              <div
                ref={dockRef}
                className={`fs-dock${follow.away ? " is-away" : ""}`}
                aria-hidden={follow.away || undefined}
                inert={follow.away || undefined}
              >
                <div className="fs-dock__col">
                  <TableDockCard
                    ended={showEnded}
                    myTurn={myTurn}
                    rollMine={rollIsMine}
                    playbackMode={Boolean(previewPlaybackCard)}
                    errorStrip={previewErrorStrip}
                    notice={previewNotice}
                    playbackCard={previewPlaybackCard}
                    statusCard={previewStatusCard}
                    rollPrompt={pendingRollVisible ? (
                      <RollPromptCard
                        who={rollIsMine ? "你" : "白小楼"}
                        formula={activeRollPreset.value}
                        reason={activeRollPreset.reason}
                        target={activeRollPreset.target}
                        comparator={activeRollPreset.comparator}
                        mode={role === "spectator" ? "waiting" : rollIsMine ? "mine" : "gm"}
                        primary={!playback.hasLocalWork && (rollIsMine || role === "gm")}
                        onRoll={handleRollAction}
                        onGrabRoll={role === "spectator" ? undefined : ({ startX, startY }) => {
                          rollStage.beginGrab({
                            id: `preview-grab-${String(Date.now())}`,
                            formula: activeRollPreset.value,
                            actor: activeRollPreset.actor,
                            reason: activeRollPreset.reason,
                            target: activeRollPreset.target,
                            comparator: activeRollPreset.comparator,
                            startX,
                            startY,
                            onCommit: handleRollAction,
                          });
                        }}
                      />
                    ) : undefined}
                    composer={role === "player" ? (
                      <PlayerComposerBox
                        speakerName="白小楼"
                        seatColor="var(--seat-1)"
                        myTurn={myTurn}
                        primary={!playback.hasLocalWork && myTurn && !rollIsMine}
                        speech={speech}
                        action={actionText}
                        onSpeechChange={setSpeech}
                        onActionChange={setActionText}
                        onSubmit={handlePlayerSend}
                        onSkip={dock.canPlayerSkip ? handleSkipTurn : undefined}
                        onFocusChange={setComposerFocused}
                      />
                    ) : role === "gm" ? (
                      <GmComposerBox
                        text={gmText}
                        onTextChange={setGmText}
                        onSubmit={handleGmSend}
                        onFocusChange={setComposerFocused}
                        primary={!playback.hasLocalWork && !pendingRollVisible}
                      />
                    ) : undefined}
                    endedStrip={(
                      <EndedDockStrip
                        sceneCount={chapters.length}
                        rollCount={rolls.length}
                        onJumpToSummary={() => { document.getElementById("preview-ended-recap")?.scrollIntoView({ behavior: reduced ? "auto" : "smooth" }); }}
                        actions={(
                          <Button size="sm" variant="ghost" onClick={() => { flashToast("预览：已导出回放记录"); }}>
                            <Icon name="download" size={14} />
                            <span>导出记录</span>
                          </Button>
                        )}
                      />
                    )}
                  />
                </div>
              </div>
              <FollowLatestCue
                away={follow.away}
                unread={follow.unread}
                attention={!showEnded && (rollIsMine || myTurn)}
                className="fs-latest-cue--dock"
                onJump={follow.jumpToLatest}
              />
            </section>

            <aside
              className={`fs-col fs-col--aside${rightCollapsed ? " is-collapsed" : ""}`}
              aria-label="互动与记录"
              aria-hidden={rightCollapsed || undefined}
              inert={rightCollapsed || undefined}
            >
              <Tabs
                panel
                value={activeRight}
                items={rightKeys.map((key) => ({
                  key,
                  label: (
                    <>
                      {labelFor(key, role)}
                      {key === "messages" || (key === "note" && role === "player" && activeRight !== "note") ? (
                        <UnreadDot privateTone srLabel="" />
                      ) : null}
                    </>
                  ),
                }))}
                onChange={setRightTab}
              >
                {renderRightPanel()}
              </Tabs>
            </aside>
          </div>
        </div>

        {seatsOpen ? (
          <Dialog open title="座位与邀请" onClose={() => { setSeatsOpen(false); setPreviewInviteSeatId(null); }} wide>
            <SeatsRosterLayout
              gmRow={gmSeat ? renderPreviewSeatRow(gmSeat) : undefined}
              playerCount={playerSeats.length}
              playerRows={playerSeats.map(renderPreviewSeatRow)}
              npcCount={npcSeats.length}
              npcRows={npcSeats.map(renderPreviewSeatRow)}
            />
          </Dialog>
        ) : null}

        {inviteSeat ? (
          <InviteLinkDialog
            open
            seatName={inviteSeat.name}
            inviteUrl={previewInvites[inviteSeat.id] ?? `https://fireside.local/join/inv_${inviteSeat.id}`}
            copied={inviteCopied}
            expiryLabel="一次性有效 · 有效期 7 天"
            onCopy={() => {
              setInviteCopied(true);
              flashToast("已复制邀请链接");
            }}
            onRegenerate={() => {
              setPreviewInvites((prev) => ({
                ...prev,
                [inviteSeat.id]: `https://fireside.local/join/inv_${inviteSeat.id}_${String(Date.now()).slice(-4)}`,
              }));
              setInviteCopied(false);
              flashToast("已重新生成邀请链接");
            }}
            onRevoke={() => {
              setPreviewInvites((prev) => Object.fromEntries(
                Object.entries(prev).filter(([key]) => key !== inviteSeat.id),
              ));
              setPreviewInviteSeatId(null);
              flashToast("已撤销邀请");
            }}
            onClose={() => { setPreviewInviteSeatId(null); }}
          />
        ) : null}

        {rollStage.open ? (
          <RollStageOverlay
            entry={rollStage.active}
            grab={rollStage.manual?.preview}
            onCommitGrab={rollStage.commitGrab}
            onCancelGrab={rollStage.cancelGrab}
            onComplete={rollStage.completeActive}
          />
        ) : null}
      </div>
    </div>
  );
}
