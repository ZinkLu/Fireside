import { endGame, setPace, assignSeat } from "@/entities/play";
import type { GameDetail, GamePace, SeatDetail } from "@fireside/api-client";
import { paceLabels } from "@fireside/domain";
import {
  ActionRow,
  Banner,
  Button,
  Collapsible,
  Dialog,
  PanelSection,
  Segmented,
} from "@fireside/ui";
import { SeatList } from "@fireside/play-ui";
import { useState } from "react";
import { useClient } from "@/shared/api/client";
import { tableImageOf } from "@/entities/media";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { ConfirmButton } from "@/shared/ui/ConfirmButton";
import { useGameAction } from "./api";
import { CardToggle, SeatCardView } from "./CardPanel";
import { seatColorOf } from "@/features/cast";
import { GmTools } from "./GmTools";
import { KnowledgePanel } from "./KnowledgePanel";
import { NotePanel } from "./SeatPanels";
import { type SeatDialog, RevealDialog, RollDialog, StateDialog, GmSeatRow } from "./GmSeatActions";
import { SceneForm } from "./GmSceneForm";
import { DirectorRequestDialog, GmPersonaSection, DirectorBriefSection, TableStates } from "./DirectorPanel";

/** GM controls for pacing, scenes, notes, the backstage brief, seats and state. */
export function GmPanel({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const [dialog, setDialog] = useState<SeatDialog | null>(null);
  const [publicClue, setPublicClue] = useState(false);
  const [asking, setAsking] = useState(false);
  const live = game.status === "active" && game.me?.role === "gm";
  const client = useClient();

  const gm = game.seats.find((seat) => seat.role === "gm");

  const takeover = useAction(() => assignSeat(client, game.id, gm?.id ?? "", { occupant: "me" }), {
    invalidate: [qk.game(game.id)],
  });

  const pace = useGameAction<GamePace>(game.id, (client, value) => setPace(client, game.id, { pace: value }));
  const end = useGameAction<undefined>(game.id, (client) => endGame(client, game.id), { successText: "这一局结束了" });
  const others = seats.filter((seat) => seat.role !== "gm");
  const inspected = dialog?.kind === "view" ? seats.find((seat) => seat.seat_id === dialog.seat.seat_id) : null;
  const close = () => { setDialog(null); };

  // SAFETY: Object.keys enumerates exactly the keys of the exhaustive `paceLabels: Readonly<Record<GamePace, string>>` contract from @fireside/domain.
  return (
    <div className="fs-panel-stack">
      {game.status === "active" && game.my_seat_id === null && gm ? (
        <Button variant="primary" loading={takeover.isPending} onClick={() => { takeover.mutate(); }}>接管 GM 座位</Button>
      ) : null}

      {live ? (
        <PanelSection title="发言节奏">
          <Segmented
            block
            aria-label="发言节奏"
            value={game.pace}
            options={(Object.keys(paceLabels) as GamePace[]).map((value) => ({ value, label: paceLabels[value] }))}
            onChange={(value) => { pace.mutate(value); }}
          />
          {pace.error ? <Banner tone="danger">{errorText(pace.error)}</Banner> : null}
        </PanelSection>
      ) : null}

      {live ? <GmTools game={game} /> : null}

      {live ? (
        <PanelSection title="场景与在场人物">
          <Collapsible summary={game.scene_title ? `切换场景 · ${game.scene_title}` : "切换场景"}>
            <SceneForm key={`${game.scene_title}:${game.scene_time}:${game.scene_place ?? ""}:${game.scene_image ?? ""}`} game={game} />
          </Collapsible>
        </PanelSection>
      ) : null}

      <PanelSection
        title="座位"
        meta={others.length}
        actions={live ? <Button variant="ghost" size="sm" onClick={() => { setPublicClue(true); }}>公开线索</Button> : undefined}
      >
        <SeatList>
          {others.map((seat) => <GmSeatRow key={seat.seat_id} game={game} seat={seat} onOpen={setDialog} />)}
        </SeatList>
      </PanelSection>

      <DirectorBriefSection game={game} onAsk={live ? () => { setAsking(true); } : undefined} />

      <GmPersonaSection game={game} />

      <PanelSection title="本局状态">
        <TableStates game={game} />
      </PanelSection>

      {live ? (
        <PanelSection>
          <ActionRow>
            <ConfirmButton variant="danger" size="sm" confirmation="结束后这一局只能回看，不能再继续。" confirmedLabel="结束这一局" onConfirm={() => { end.mutate(undefined); }}>
              结束这一局
            </ConfirmButton>
          </ActionRow>
          {end.error ? <Banner tone="danger">{errorText(end.error)}</Banner> : null}
        </PanelSection>
      ) : null}

      {dialog?.kind === "reveal" ? <RevealDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {dialog?.kind === "roll" ? <RollDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {dialog?.kind === "state" ? <StateDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {inspected ? (
        <Dialog open onClose={close} title={inspected.name}>
          <div className="fs-panel-stack">
            <CardToggle />
            <SeatCardView seat={inspected} seatColor={seatColorOf(game.seats, inspected.seat_id)} image={tableImageOf(game.images, inspected.entity_id)} />
            <PanelSection title="GM 透露">
              <KnowledgePanel game={game} seatId={inspected.seat_id} />
            </PanelSection>
            <NotePanel game={game} seat={inspected} />
          </div>
        </Dialog>
      ) : null}
      {publicClue ? <RevealDialog game={game} seat={null} onClose={() => { setPublicClue(false); }} /> : null}
      {asking ? <DirectorRequestDialog game={game} onClose={() => { setAsking(false); }} /> : null}
    </div>
  );
}

export { GmPersonaSection } from "./DirectorPanel";

export { DirectorBriefSection } from "./DirectorPanel";

export { TableStates } from "./DirectorPanel";
