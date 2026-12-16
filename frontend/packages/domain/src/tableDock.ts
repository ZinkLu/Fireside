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
  /** What the AI is doing: preparing backstage (before the opening or mid-game), thinking, or narrating. */
  readonly working_phase?: string | null;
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
  /** True when the seated player holds the floor: the GM called on them and nothing else blocks speaking. */
  readonly canPlayerSpeak: boolean;
  /** True when a seated player can keep their character silent on its turn (POST /games/{id}/pass) from beside Send. */
  readonly canPlayerSkip: boolean;
  /** True when a seated player without the floor can ask the AI to take the next step. */
  readonly playerCanAdvance: boolean;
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

/**
 * What the AI step in flight is doing, without trailing punctuation: the dock adds an ellipsis and the story
 * feed animated dots. Backstage preparation runs before the opening and again whenever the brief is refreshed.
 */
export function workingLabel(worker: Pick<DockSeatInfo, "role" | "name"> | undefined, phase: string | null | undefined): string {
  if (phase === "preparing") return "幕后正在准备";

  if (!worker) return "正在推进这一局";

  if (worker.role === "gm") return phase === "thinking" ? "旁白正在构思" : "旁白正在铺陈";

  return phase === "thinking" ? `${worker.name}正在斟酌` : `${worker.name}正在落笔`;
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
  const usesWorldInterpreter = gmSeat?.occupant_kind === "ai";
  const headSpeaker = seatById(game.seats, game.pending_speakers[0]);
  const rollSeat = seatById(game.seats, game.pending_roll_seat_id);

  const blockedByHumanRoll = Boolean(rollSeat && rollSeat.occupant_kind !== "ai");
  const blockedByHumanSpeaker = Boolean(headSpeaker && headSpeaker.occupant_kind !== "ai");

  const hasAiStep = rollSeat?.occupant_kind === "ai"
    || headSpeaker?.occupant_kind === "ai"
    || (!headSpeaker && usesWorldInterpreter);

  const canServerContinue = live
    && !hasLocalWork
    && !game.busy
    && game.pace !== "paused"
    && !blockedByHumanRoll
    && !blockedByHumanSpeaker
    && hasAiStep;

  // One floor: a seated player speaks or stays silent only at the head of the GM's queue.
  const myTurn = canPost && game.pending_speakers[0] === game.my_seat_id;
  const canPlayerSpeak = myTurn && game.pace !== "paused" && !game.pending_roll_seat_id;
  const canPlayerSkip = canPlayerSpeak && !hasLocalWork && !game.busy;
  const playerCanAdvance = canPost && !myTurn && canServerContinue && !game.pending_roll_seat_id;
  const spectatorCanAdvance = live && !canCompose && !hasLocalWork && canServerContinue && !game.pending_roll_seat_id;
  const canRetryError = live && !game.busy && game.pace !== "paused" && Boolean(game.error);

  let statusMessage: string | undefined;

  if (!showEnded && !hasLocalWork) {
    if (game.pace === "paused") {
      statusMessage = "GM 暂停了这一局";
    } else {
      // Name only the speakers ahead of a queued viewer; the floor reaches them in order.
      const myIndex = canCompose && game.my_seat_id ? game.pending_speakers.indexOf(game.my_seat_id) : -1;
      const ahead = myIndex >= 0 ? game.pending_speakers.slice(0, myIndex) : game.pending_speakers;
      const waitingNames = pendingSpeakerNames(game.seats, ahead, canCompose ? game.my_seat_id : null);

      if (waitingNames.length > 0) {
        statusMessage = `等${waitingNames.join("、")}开口`;
      }
    }

    if (!statusMessage && playerCanAdvance) {
      statusMessage = "故事在等下一步";
    } else if (!statusMessage && canPost && !myTurn && !usesWorldInterpreter && !game.busy && !game.pending_roll_seat_id) {
      statusMessage = "等 GM 叙述";
    }

    if (!statusMessage && !canCompose && !spectatorCanAdvance && !game.pending_roll_seat_id) {
      if (game.busy) {
        statusMessage = `${workingLabel(seatById(game.seats, game.working_seat_id), game.working_phase)}…`;
      } else if (blockedByHumanSpeaker && headSpeaker) {
        statusMessage = `等${headSpeaker.name}开口`;
      } else if (!usesWorldInterpreter) {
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
    canPlayerSpeak,
    canPlayerSkip,
    playerCanAdvance,
    spectatorCanAdvance,
    statusMessage,
    canRetryError,
  };
}
