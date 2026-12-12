import { resolveTableDock, type DockGameSnapshot, type DockSeatInfo } from "@fireside/domain";
import {
  Avatar,
  Icon,
  Tag,
  useFollowLatest,
  useReducedMotion,
} from "@fireside/ui";
import {
  TABLE_WING_LIMITS,
  useRollStage,
  useStoryPlayback,
  useTableDockMetrics,
  type CastMemberItem,
  type RollStageEntry,
  type NotebookRevealItem,
  type PlaybackSourceEvent,
  type TableReadSize,
  type TableSeatOccupant,
} from "@fireside/play-ui";
import { useEffect, useMemo, useRef, useState } from "react";
import {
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
import { type LeftKey, type RightKey, buildDemoRoundItems, type PreviewPace, leftKeysFor, rightKeysFor } from "./tablePreviewModel";

export function useTablePreview() {
  const [role, setRole] = useState<PreviewRole>("player");
  const [scenario, setScenario] = useState<PreviewScenario>("idle");
  const [scenarioNonce, setScenarioNonce] = useState(0);
  const [leftTab, setLeftTab] = useState<LeftKey>("scene");
  const [rightTab, setRightTab] = useState<RightKey>("messages");
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [leftWidth, setLeftWidth] = useState<number>(TABLE_WING_LIMITS.left.default);
  const [rightWidth, setRightWidth] = useState<number>(TABLE_WING_LIMITS.right.default);
  const mainRef = useRef<HTMLElement>(null);
  const feedRef = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);

  const [pace, setPace] = useState<PreviewPace>("active");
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
    setPace(nextScenario === "paused" ? "paused" : "active");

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

    if (scenario === "waiting") return ["liu"];

    return [];
  }, [scenario]);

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
                  : role === "gm"
                      ? "底栏：真人 GM 叙述框"
                      : layoutSummary;

  const canReplayScenario = (scenario === "reading" && !playback.hasLocalWork)
    || (scenario === "typing" && !playback.hasLocalWork)
    || (scenario === "roll" && rollResolved)
    || (scenario === "error" && !previewError);

  return {
    reference: {
      scenario, pace, whispers, whisperSeat, setWhisperSeat, gmNote, bookQuery, setBookQuery,
      activeLeft, chapters, rollIndexItems, currentSceneTitle, currentSceneMeta, castMembers,
      presentCount, baiSeat, jumpTo,
    },
    interaction: {
      role, scenario, pace, setPace, msgTab, setMsgTab, whispers, whisperSeat, setWhisperSeat,
      whisperDraft, setWhisperDraft, oocList, oocDraft, setOocDraft, playerNote, gmNote, noteSaving,
      flashToast, activeRight, sendWhisper, sendOoc, handleNoteChange, playerReveals,
    },
    seats: {
      seatsOpen, setSeatsOpen, seatModes, setSeatModes, previewInviteSeatId,
      setPreviewInviteSeatId, previewInvites, setPreviewInvites, inviteCopied, setInviteCopied,
      flashToast, handleRoleChange,
    },
    story: {
      role, scenario, mainRef, feedRef, dockRef, previewError, setComposerFocused, highlightedId,
      activeRollPreset, speech, setSpeech, actionText, setActionText, gmText, setGmText, reduced,
      flashToast, handleScenarioChange, chapters, rolls, baiSeat, playback, rollStage, follow,
      triggerDemoRound, handleSkipTurn, handleRetryError, handlePlayerSend, handleGmSend,
      handleRollAction, seatColorById, pendingRollVisible, rollIsMine, myTurn, dock, showEnded,
      canCompose,
    },
    controls: {
      role, scenario, setLeftTab, setRightTab, leftCollapsed, setLeftCollapsed, rightCollapsed,
      setRightCollapsed, leftWidth, setLeftWidth, rightWidth, setRightWidth, setSeatsOpen, toast,
      sizeChoice, setSizeChoice, setRollResolved, rollFormula, setRollFormula, flashToast,
      applyPreviewState, handleRoleChange, handleScenarioChange, leftKeys, rightKeys, activeLeft,
      activeRight, currentSceneTitle, rollStage, dockStateSummary, canReplayScenario,
    },
  };
}

export type TablePreviewState = ReturnType<typeof useTablePreview>;
