/** Pure decision model mapping Story Table game and playback state to single-focus bottom dock modes. */

export interface DockSeatInfo {
  readonly id: string;
  readonly role: string;
  readonly name: string;
  readonly occupant_kind: string;
}

export interface DockGameSnapshot {
  readonly status: string;
  readonly pace: string;
  readonly busy: boolean;
  readonly working_seat_id?: string | null;
  readonly error?: string | null;
  readonly my_seat_id: string | null;
  readonly me_role?: string | null;
  readonly pending_speakers: readonly string[];
  readonly pending_roll_seat_id?: string | null;
  readonly seats: readonly DockSeatInfo[];
}

export interface DockResolutionInput {
  readonly game: DockGameSnapshot;
  readonly hasLocalWork: boolean;
  readonly composerFocused: boolean;
  readonly hasComposerDraft: boolean;
}

export interface DockResolution {
  /** Render the ended strip only after local unread beats are drained. */
  readonly showEnded: boolean;
  /** Render the whole dock card as a clickable playback advance surface. */
  readonly fullPlaybackCard: boolean;
  /** Keep the composer visible during typing protection and mount a compact unread notice strip above it. */
  readonly compactPlaybackNotice: boolean;
  /** True when POST /games/{id}/continue can advance an AI turn on the current backend. */
  readonly canServerContinue: boolean;
  /** True when a seated player can invoke the explicit POST /games/{id}/pass action beside Send. */
  readonly canPlayerSkip: boolean;
  /** True when an idle spectator can click the full dock card to trigger the next AI round. */
  readonly spectatorCanAdvance: boolean;
  /** Quiet single-line status copy shown above the composer or as the standalone dock card. */
  readonly statusMessage?: string;
  /** True when the error strip should offer a retry button. */
  readonly canRetryError: boolean;
}

function seatById(seats: readonly DockSeatInfo[], id: string | null | undefined): DockSeatInfo | undefined {
  if (!id) return undefined;

  return seats.find((seat) => seat.id === id);
}

function pendingSpeakerNames(
  seats: readonly DockSeatInfo[],
  ids: readonly string[],
  excludeSeatId?: string | null,
): string[] {
  const names: string[] = [];

  for (const id of ids) {
    if (excludeSeatId && id === excludeSeatId) continue;
    const seat = seatById(seats, id);

    if (seat) names.push(seat.name);
  }

  return names;
}

/** Resolve which single-focus surface the Story Table bottom dock should present. */
export function resolveTableDock({
  game,
  hasLocalWork,
  composerFocused,
  hasComposerDraft,
}: DockResolutionInput): DockResolution {
  const live = game.status === "active";
  const showEnded = !live && !hasLocalWork;
  const canPost = live && game.my_seat_id !== null && game.me_role !== "gm";
  const isHumanGm = live && game.me_role === "gm";
  const canCompose = canPost || isHumanGm;
  const draftProtected = canCompose && (composerFocused || hasComposerDraft);
  const fullPlaybackCard = hasLocalWork && !draftProtected;
  const compactPlaybackNotice = hasLocalWork && draftProtected;

  const gmSeat = game.seats.find((seat) => seat.role === "gm");
  const gmIsAi = gmSeat?.occupant_kind === "ai";
  const headSpeaker = seatById(game.seats, game.pending_speakers[0]);
  const rollSeat = seatById(game.seats, game.pending_roll_seat_id);

  const blockedByHumanRoll = Boolean(rollSeat && rollSeat.occupant_kind !== "ai");
  const blockedByHumanSpeaker = Boolean(headSpeaker && headSpeaker.occupant_kind !== "ai");

  const hasAiStep = rollSeat?.occupant_kind === "ai"
    || headSpeaker?.occupant_kind === "ai"
    || (!headSpeaker && gmIsAi);

  const canServerContinue = live
    && !hasLocalWork
    && !game.busy
    && game.pace !== "paused"
    && !blockedByHumanRoll
    && !blockedByHumanSpeaker
    && hasAiStep;

  const canPlayerSkip = canPost
    && !hasLocalWork
    && !game.busy
    && game.pace !== "paused"
    && !game.pending_roll_seat_id
    && (game.pace === "free" || game.pending_speakers[0] === game.my_seat_id);

  const spectatorCanAdvance = live && !canCompose && !hasLocalWork && canServerContinue && !game.pending_roll_seat_id;
  const canRetryError = live && !game.busy && game.pace !== "paused" && Boolean(game.error);

  let statusMessage: string | undefined;

  if (!showEnded && !hasLocalWork) {
    if (game.pace === "paused") {
      statusMessage = "GM 暂停了这一局";
    } else if (game.pace === "turns") {
      const waitingNames = pendingSpeakerNames(
        game.seats,
        game.pending_speakers,
        canCompose ? game.my_seat_id : null,
      );

      const myTurnPending = game.my_seat_id !== null && game.pending_speakers.includes(game.my_seat_id);

      if (waitingNames.length > 0 && (!canPost || !myTurnPending)) {
        statusMessage = `等${waitingNames.join("、")}开口`;
      }
    }

    if (!statusMessage && !canCompose && !spectatorCanAdvance && !game.pending_roll_seat_id) {
      if (game.busy) {
        const worker = seatById(game.seats, game.working_seat_id);
        statusMessage = worker
          ? (worker.role === "gm" ? "GM 正在铺陈…" : `${worker.name}正在落笔…`)
          : "正在推进这一局…";
      } else if (blockedByHumanSpeaker && headSpeaker) {
        statusMessage = `等${headSpeaker.name}开口`;
      } else if (!gmIsAi) {
        statusMessage = "等 GM 叙述";
      } else {
        statusMessage = "等待下一轮";
      }
    }
  }

  return {
    showEnded,
    fullPlaybackCard,
    compactPlaybackNotice,
    canServerContinue,
    canPlayerSkip,
    spectatorCanAdvance,
    statusMessage,
    canRetryError,
  };
}
