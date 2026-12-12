import { useGame } from "@/entities/play";
import { type GameDetail, isApiError } from "@fireside/api-client";
import { seatNameOf } from "@fireside/domain";
import { Dialog, ThemeScope, Icon } from "@fireside/ui";
import {
  RollStageOverlay,
} from "@fireside/play-ui";
import { useEffect, type ReactNode } from "react";
import { Navigate, useParams } from "react-router";
import {
  SeatsPanel,
  PhoneLayout,
  TableLayout,
  TableDataContext,
  type TableData,
  TableLayoutContext,
  TablePresentationContext,
  TableActionsContext,
} from "@/widgets/table";
import { useGuestSession } from "@/shared/api/client";
import { gameViewKey } from "@/shared/api/qk";
import { QueryState } from "@/entities/queries";
import { TraceList } from "@/widgets/agentTraces";

import { useTablePanels } from "./useTablePanels";
import { useTablePlayback } from "./useTablePlayback";
import { useTableActions } from "./useTableActions";
import { useTableRealtime } from "./useTableRealtime";

function TableSession({ game, isGuest, panels }: { game: GameDetail; isGuest: boolean; panels: ReturnType<typeof useTablePanels> }) {
  const { layout, isPhone, setSheet, observeEvent } = panels;
  const { presentation, dispatchLive, rollStage, events, drafts, earlier } = useTablePlayback(game, isPhone || layout.compact, setSheet);
  const connection = useTableRealtime(game, dispatchLive, observeEvent);
  const { actions, seatsOpen, setSeatsOpen, traces, setTraces } = useTableActions(game, isPhone, presentation.playback, rollStage);
  const thinking = game.busy ? game.working_seat_id : null;

  const data: TableData = {
    game,
    isGuest,
    me: game.me ?? null,
    connection,
    events,
    drafts,
    thinking,
    earlier: { available: earlier.available, load: earlier.load },
  };

  return (
    <ThemeScope theme={layout.theme} data-testid="table-layout" className="table-layout">
      <TableDataContext value={data}>
        <TableLayoutContext value={layout}>
          <TablePresentationContext value={presentation}>
            <TableActionsContext value={actions}>
              {isPhone ? <PhoneLayout /> : <TableLayout />}
            </TableActionsContext>
          </TablePresentationContext>
        </TableLayoutContext>
      </TableDataContext>
      {seatsOpen && !isGuest ? (
        <Dialog open title="座位与邀请" onClose={() => { setSeatsOpen(false); }} wide>
          <SeatsPanel game={game} />
        </Dialog>
      ) : null}
      {traces ? (
        <Dialog open title="调用记录" onClose={() => { setTraces(false); }} wide>
          <TraceList gameId={game.id} seatName={(id) => seatNameOf(game.seats, id)} />
        </Dialog>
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
    </ThemeScope>
  );
}

function Table({ game, isGuest }: { game: GameDetail; isGuest: boolean }) {
  const panels = useTablePanels(game);

  return <TableSession key={gameViewKey(game)} game={game} isGuest={isGuest} panels={panels} />;
}

export function TablePage() {
  const { gameId = "" } = useParams();
  const guest = useGuestSession();
  const game = useGame(gameId);
  const gameTitle = game.data?.title;

  useEffect(() => {
    document.title = gameTitle ? `${gameTitle} · Fireside` : "Fireside";

    return () => { document.title = "Fireside"; };
  }, [gameTitle]);

  if (guest && guest.gameId !== gameId) return <Navigate replace to={`/play/${guest.gameId}`} />;

  if (guest && isApiError(game.error) && (game.error.code === "E_VISIBILITY_DENIED" || game.error.code === "E_AUTH_REQUIRED")) {
    return (
      <main className="join-page">
        <div className="join-card">
          <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
          <h1>这个座位换人了</h1>
          <p>想回到桌上的话，请向 GM 要一个新的邀请链接。</p>
        </div>
      </main>
    );
  }

  return (
    <main className="table-page">
      <QueryState q={game}>
        {(detail: GameDetail): ReactNode => <Table key={detail.id + (detail.my_seat_id ?? "observer")} game={detail} isGuest={Boolean(guest)} />}
      </QueryState>
    </main>
  );
}
