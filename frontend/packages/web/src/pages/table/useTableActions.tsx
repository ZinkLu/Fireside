import { continueGame, passTurn } from "@/entities/play";
import { type GameDetail } from "@fireside/api-client";
import { resolveTableDock, seatNameOf } from "@fireside/domain";
import { Button } from "@fireside/ui";
import {
  TableDockStatus,
  TablePlaybackCard,
  TablePlaybackNotice,
  type useRollStage,
} from "@fireside/play-ui";
import { useCallback, useMemo, useState } from "react";
import {
  useGameAction,
  GmComposer,
  PlayerComposer,
  RollPrompt,
  type TablePresentation,
  type TableActions,
} from "@/widgets/table";
import { errorText } from "@/shared/i18n/errors";

export function useTableActions(
  game: GameDetail, isPhone: boolean, playback: TablePresentation["playback"], rollStage: ReturnType<typeof useRollStage>,
) {
  const resume = useGameAction<undefined>(game.id, (client) => continueGame(client, game.id));
  const pass = useGameAction<undefined>(game.id, (client) => passTurn(client, game.id));
  const [composerFocused, setComposerFocused] = useState(false);
  const [hasComposerDraft, setHasComposerDraft] = useState(false);
  const [seatsOpen, setSeatsOpen] = useState(false);
  const [traces, setTraces] = useState(false);
  const live = game.status === "active";
  const canPost = live && game.my_seat_id !== null && game.me?.role !== "gm";

  const dock = useMemo(() => resolveTableDock({
    game: {
      status: game.status,
      pace: game.pace,
      busy: game.busy,
      working_seat_id: game.working_seat_id,
      working_phase: game.working_phase,
      error: game.error,
      my_seat_id: game.my_seat_id,
      me_role: game.me?.role ?? null,
      pending_speakers: game.pending_speakers,
      pending_roll_seat_id: game.pending_roll?.seat_id ?? null,
      seats: game.seats,
    },
    hasLocalWork: playback.hasLocalWork,
    composerFocused,
    hasComposerDraft,
  }), [composerFocused, game, hasComposerDraft, playback.hasLocalWork]);

  const handleServerContinue = useCallback(() => {
    if (!game.busy && game.pace !== "paused") resume.mutate(undefined);
  }, [game.busy, game.pace, resume]);

  const handlePlayerPass = useCallback(() => {
    if (!game.busy && game.pace !== "paused") pass.mutate(undefined);
  }, [game.busy, game.pace, pass]);

  const errorMessage = game.error
    ? `没能接着往下写：${game.error}`
    : pass.error
      ? errorText(pass.error)
      : resume.error
      ? errorText(resume.error)
      : undefined;

  const canRetry = live && !game.busy && game.pace !== "paused" && (dock.canRetryError || Boolean(resume.error));

  const dockErrorStrip = errorMessage ? (
    <TableDockStatus
      tone="danger"
      compact
      message={errorMessage}
      action={canRetry ? (
        <Button size="sm" loading={resume.isPending} onClick={handleServerContinue}>
          继续重试
        </Button>
      ) : undefined}
    />
  ) : undefined;

  const dockPlaybackCard = dock.fullPlaybackCard && playback.progress ? (
    <TablePlaybackCard
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      ready={playback.waitingForContinue}
      showShortcut={!isPhone}
      onAdvance={playback.advance}
    />
  ) : dock.spectatorCanAdvance ? (
    <TablePlaybackCard
      actionLabel="继续"
      ariaLabel="继续下一轮"
      showShortcut={false}
      ready
      loading={resume.isPending}
      onAdvance={handleServerContinue}
    />
  ) : undefined;

  const dockNotice = dock.compactPlaybackNotice && playback.progress ? (
    <TablePlaybackNotice
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      onAdvance={playback.advance}
    />
  ) : dock.playerCanAdvance ? (
    <TableDockStatus
      compact
      message={dock.statusMessage ?? "故事在等下一步"}
      action={(
        <Button size="sm" loading={resume.isPending} onClick={handleServerContinue}>
          继续
        </Button>
      )}
    />
  ) : dock.statusMessage && (canPost || (live && game.me?.role === "gm")) ? (
    <TableDockStatus compact message={dock.statusMessage} />
  ) : undefined;

  const dockStatusCard = !dockPlaybackCard && dock.statusMessage ? (
    <TableDockStatus message={dock.statusMessage} />
  ) : undefined;

  const composer = canPost
    ? (
      <PlayerComposer
        game={game}
        canSpeak={dock.canPlayerSpeak}
        deferPrimary={playback.hasLocalWork}
        onSkip={dock.canPlayerSkip ? handlePlayerPass : undefined}
        skipLoading={pass.isPending}
        onFocusChange={setComposerFocused}
        onDraftChange={setHasComposerDraft}
      />
    )
    : live && game.me?.role === "gm"
      ? (
        <GmComposer
          game={game}
          deferPrimary={playback.hasLocalWork}
          onFocusChange={setComposerFocused}
          onDraftChange={setHasComposerDraft}
        />
      )
      : null;

  const roll = live ? game.pending_roll : null;
  const rollMine = roll?.seat_id === game.my_seat_id;
  const myTurn = Boolean(live && game.my_seat_id && game.pending_speakers[0] === game.my_seat_id);

  const rollPrompt = roll ? (
    <RollPrompt
      game={game}
      seatId={roll.seat_id}
      request={roll}
      who={roll.seat_id === game.my_seat_id ? "你" : seatNameOf(game.seats, roll.seat_id)}
      waiting={roll.seat_id !== game.my_seat_id && game.me?.role !== "gm"}
      deferPrimary={playback.hasLocalWork}
      onBeginGrab={rollStage.beginGrab}
      onAbortGrab={rollStage.cancelGrab}
    />
  ) : null;

  const actions: TableActions = {
    onTraces: () => { setTraces(true); },
    onOpenSeats: () => { setSeatsOpen(true); },
    rollPrompt,
    rollMine,
    myTurn,
    showEnded: dock.showEnded,
    dockErrorStrip,
    dockNotice,
    dockPlaybackCard,
    dockStatusCard,
    composer,
  };

  return { actions, seatsOpen, setSeatsOpen, traces, setTraces };
}
