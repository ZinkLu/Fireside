import type { GameDetail, GameDraft, GameEvent, GameWorking, KnowledgeEntry } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { isPrivateEvent, seatNameOf } from "@fireside/domain";
import { Banner, Button, Dialog, ThemeScope } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Navigate, useParams } from "react-router";
import { useGame, useGameEvents, useGameKnowledge } from "../entities/play";
import { GmComposer, PlayerComposer, RollPrompt } from "../features/table/Composer";
import { EndedSummary } from "../features/table/EndedSummary";
import { useEarlierEvents, useGameAction } from "../features/table/api";
import { TableLayout, PhoneLayout, type TableCtx } from "../features/table/TableLayouts";
import { useIsPhone } from "../features/table/useIsPhone";
import { isPanelKey, panelsFor, type AsideKey, type PanelKey } from "../features/table/panels";
import { useAction } from "../shared/api/useAction";
import { useClient, useGuestSession } from "../shared/api/client";
import { gameViewKey, qk } from "../shared/api/qk";
import { useGameStream } from "../shared/api/realtime";
import { errorText } from "../shared/i18n/errors";
import { useModuleTheme } from "../shared/moduleTheme";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { useMediaQuery } from "../shared/ui/useMediaQuery";
import { TraceList } from "../widgets/agentTraces/AgentTraceViews";
import "../shared/play.css";

function TurnStatus({
  game,
  events,
  knowledge,
  isGuest,
}: {
  game: GameDetail;
  events: readonly GameEvent[];
  knowledge?: readonly KnowledgeEntry[];
  isGuest: boolean;
}) {
  const resume = useGameAction<undefined>(game.id, "continue", () => ({}));
  const client = useClient();
  const auto = useAction(() => client.PUT<GameDetail>(`/games/${game.id}/auto-advance`, {body: {enabled: !game.auto_advance}}), {invalidate: [qk.game(game.id)]});
  const live = game.status === "active";

  // End-of-game recap view
  if (!live) return <EndedSummary game={game} events={events} knowledge={knowledge} isGuest={isGuest} />;
  const speakers = game.pace === "turns" ? game.pending_speakers.filter((id) => id !== game.my_seat_id).map((id) => seatNameOf(game.seats, id)) : [];
  const hints = [game.pace === "paused" ? "GM 暂停了这一局" : "", speakers.length ? `等${speakers.join("、")}开口` : ""].filter(Boolean);
  const rollAction = Boolean(game.pending_roll && (game.pending_roll.seat_id === game.my_seat_id || game.me?.role === "gm"));
  const speechAction = game.me?.role === "gm" ? !game.busy && !game.pending_roll : game.pending_speakers.includes(game.my_seat_id ?? "") && game.pending_roll?.seat_id !== game.my_seat_id;
  const primaryElsewhere = rollAction || speechAction;

  return <div className="fs-turn">
    {game.error ? <Banner tone="danger">没能接着往下写：{game.error}</Banner> : null}
    {resume.error ? <Banner tone="danger">{errorText(resume.error)}</Banner> : null}
    <div className="fs-turn__row">
      {hints.length ? <p className="fs-turn__hint">{hints.join("；")}</p> : null}
      <div className="fs-turn__actions">
        <Button variant={primaryElsewhere ? undefined : "primary"} size="sm" disabled={game.busy || game.pace === "paused"} loading={resume.isPending} onClick={() => { resume.mutate(undefined); }}>继续</Button>
        <Button size="sm" className="fs-auto-toggle" aria-pressed={game.auto_advance} loading={auto.isPending} onClick={() => { auto.mutate(); }}><span className="fs-auto-toggle__track" aria-hidden="true"><span /></span>自动推进</Button>
      </div>
    </div>
  </div>;
}

function Table({ game, isGuest }: { game: GameDetail; isGuest: boolean }) {
  const qc = useQueryClient();
  const events = useGameEvents(game.id, gameViewKey(game));
  const isPhone = useIsPhone();
  const compact = useMediaQuery("(max-width: 1100px)");
  const narrow = useMediaQuery("(max-width: 900px)");
  const panels = panelsFor(game, isGuest);
  const tableTheme = useModuleTheme([game.id, game.module_id]);
  const [chosen, setChosen] = useState<PanelKey | null>(null);
  const panel = chosen && panels.includes(chosen) ? chosen : panels[0];
  const [sheet, setSheet] = useState<AsideKey | null>(null);
  const [traces, setTraces] = useState(false);
  const [drafts, setDrafts] = useState<GameDraft[]>([]);
  const view = gameViewKey(game);
  const [draftView, setDraftView] = useState(view);

  if (draftView !== view) {
    setDraftView(view);
    setDrafts([]);
  }

  const [unread, setUnread] = useState<Partial<Record<PanelKey, boolean>>>({});
  const myKnowledge = useGameKnowledge(game, undefined, !game.gm);
  const [seen, setSeen] = useState<ReadonlySet<string> | null>(null);
  const current = useMemo(() => new Set((myKnowledge.data?.entries ?? []).map((entry) => entry.id)), [myKnowledge.data]);

  if (seen === null && myKnowledge.isSuccess) setSeen(current);
  // Determine the active reference page for the current viewport.
  const inDrawer = isPhone || compact;
  const visible: PanelKey | null = inDrawer ? (isPanelKey(sheet) ? sheet : null) : panel;

  const open = (key: PanelKey) => {
    setChosen(key);
    setUnread((previous) => ({ ...previous, [key]: false }));

    if (key !== "knowledge") setSeen(current);
  };

  const openSheet = (key: AsideKey) => {
    setSheet(key);

    if (isPanelKey(key)) open(key);
  };

  const closeSheet = () => {
    if (sheet === "knowledge") setSeen(current);
    setSheet(null);
  };

  const mark = (key: PanelKey) => { if (visible !== key) setUnread((previous) => ({ ...previous, [key]: true })); };

  const connection = useGameStream(game.id, gameViewKey(game), {
    onDraft: (draft) => { setDrafts((previous) => [...previous.filter((item) => item.seat_id !== draft.seat_id || item.field !== draft.field), draft]); },
    onEvent: (event) => {
      setDrafts((previous) => previous.filter((item) => item.seat_id !== event.author_seat_id));

      if (isPrivateEvent(event) && event.author_seat_id !== game.my_seat_id) mark("whispers");
    },
    onWorking: (working: GameWorking) => {
      qc.setQueryData<GameDetail>(qk.game(game.id), (previous) => previous && { ...previous, busy: working.busy, working_seat_id: working.seat_id ?? null, error: working.error ?? null });

      if (!working.busy) setDrafts([]);
    },
    onKnowledgeChanged: (seatId) => { if (seatId === game.my_seat_id) mark("knowledge"); },
  });

  const thinking = game.busy ? game.working_seat_id : null;
  const live = game.status === "active";
  const earlier = useEarlierEvents(game.id, gameViewKey(game), events.data?.at(0)?.seq ?? 1);
  const canPost = live && game.my_seat_id !== null && game.me?.role !== "gm";
  const turnStatus = <TurnStatus game={game} events={events.data ?? []} knowledge={myKnowledge.data?.entries} isGuest={isGuest} />;
  const composer = canPost ? <PlayerComposer game={game} /> : live && game.me?.role === "gm" ? <GmComposer game={game} /> : null;

  // The roller receives the action and other seats see a waiting state.
  const roll = live ? game.pending_roll : null;

  const rollPrompt = roll ? <RollPrompt game={game} seatId={roll.seat_id} request={roll}
    who={roll.seat_id === game.my_seat_id ? "你" : seatNameOf(game.seats, roll.seat_id)}
    waiting={roll.seat_id !== game.my_seat_id && game.me?.role !== "gm"} /> : null;

  const ctx: TableCtx = {
    game, isGuest, compact, narrow, panels, panel, open, sheet, openSheet, closeSheet,
    unread, me: game.me ?? null, seen: seen ?? current, connection,
    onTraces: () => { setTraces(true); },
    events, drafts, thinking,
    earlier: { available: earlier.available, load: earlier.load },
    rollPrompt, turnStatus, composer,
    theme: tableTheme.theme,
    themePresets: tableTheme.presets,
    onSelectThemePreset: tableTheme.setPreset,
    onSelectCustomColor: tableTheme.setCustomColor,
  };

  return <ThemeScope theme={tableTheme.theme} className="table-layout">
    {isPhone ? <PhoneLayout ctx={ctx} /> : <TableLayout ctx={ctx} />}
    {traces ? <Dialog open title="调用记录" onClose={() => { setTraces(false); }} wide><TraceList gameId={game.id} seatName={(id) => seatNameOf(game.seats, id)} /></Dialog> : null}
  </ThemeScope>;
}

export function TablePage() {
  const { gameId = "" } = useParams();
  const guest = useGuestSession();
  const game = useGame(gameId);
  useEffect(() => {
    document.title = game.data ? `${game.data.title} · Fireside` : "Fireside";

    return () => { document.title = "Fireside"; };
  }, [game.data?.title]); // eslint-disable-line react-hooks/exhaustive-deps -- Follow title changes only.

  if (guest && guest.gameId !== gameId) return <Navigate replace to={`/play/${guest.gameId}`} />;

  if (guest && isApiError(game.error) && (game.error.code === "E_VISIBILITY_DENIED" || game.error.code === "E_AUTH_REQUIRED")) return <main className="join-page"><div className="join-card"><span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span><h1>这个座位换人了</h1><p>想回到桌上的话，请向 GM 要一个新的邀请链接。</p></div></main>;

  return <main className="table-page"><QueryState q={game}>{(detail: GameDetail): ReactNode => <Table key={detail.id + (detail.my_seat_id ?? "observer")} game={detail} isGuest={Boolean(guest)} />}</QueryState></main>;
}
