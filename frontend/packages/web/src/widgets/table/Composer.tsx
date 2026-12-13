import { narrate as publishNarration, postToTable, roll as submitRoll } from "@/entities/play";
import type { GameDetail } from "@fireside/api-client";
import { Banner } from "@fireside/ui";
import { GmComposerBox, PlayerComposerBox, RollPromptCard, type RollGrabPreview } from "@fireside/play-ui";
import { useEffect, useRef, useState } from "react";
import { errorText } from "@/shared/i18n/errors";
import { useGameAction } from "./api";
import { seatColorOf } from "@/features/cast";

const newKey = () => crypto.randomUUID().replaceAll("-", "");

/** Reuse the request key if the same submission is retried. */
function useClientKey() {
  const key = useRef(newKey());

  return { current: () => key.current, next: () => { key.current = newKey(); } };
}

export function PlayerComposer({
  game,
  canSpeak,
  deferPrimary = false,
  onSkip,
  skipLoading = false,
  onFocusChange,
  onDraftChange,
}: {
  game: GameDetail;
  /** The seat holds the floor; drafting stays open while it waits for the GM to call on it. */
  canSpeak: boolean;
  deferPrimary?: boolean;
  onSkip?: () => void;
  skipLoading?: boolean;
  onFocusChange?: (focused: boolean) => void;
  onDraftChange?: (hasDraft: boolean) => void;
}) {
  const [speech, setSpeech] = useState("");
  const [action, setAction] = useState("");
  const clientKey = useClientKey();
  const hasDraft = Boolean(speech.trim() || action.trim());

  useEffect(() => {
    onDraftChange?.(hasDraft);
  }, [hasDraft, onDraftChange]);

  useEffect(() => () => {
    onDraftChange?.(false);
    onFocusChange?.(false);
  }, [onDraftChange, onFocusChange]);

  const post = useGameAction<undefined>(game.id, (client) => postToTable(client, game.id, { kind: "story", speech: speech.trim(), action: action.trim(), client_key: clientKey.current() }), {
    onDone: () => { setSpeech(""); setAction(""); clientKey.next(); },
  });

  const name = game.me?.name ?? "";
  const mineTurn = game.my_seat_id !== null && game.pending_speakers[0] === game.my_seat_id;
  const seat = seatColorOf(game.seats, game.my_seat_id);

  return (
    <PlayerComposerBox
      speakerName={name}
      seatColor={seat}
      myTurn={mineTurn}
      primary={!deferPrimary && canSpeak}
      sendDisabled={!canSpeak}
      sendTitle={canSpeak ? undefined : "等 GM 点到你再发言"}
      speech={speech}
      action={action}
      onSpeechChange={setSpeech}
      onActionChange={setAction}
      onSubmit={() => { post.mutate(undefined); }}
      onSkip={onSkip}
      skipLoading={skipLoading}
      onFocusChange={onFocusChange}
      loading={post.isPending}
      error={post.error ? <Banner tone="danger">{errorText(post.error)}</Banner> : undefined}
    />
  );
}

export function GmComposer({
  game,
  deferPrimary = false,
  onFocusChange,
  onDraftChange,
}: {
  game: GameDetail;
  deferPrimary?: boolean;
  onFocusChange?: (focused: boolean) => void;
  onDraftChange?: (hasDraft: boolean) => void;
}) {
  const [text, setText] = useState("");
  const clientKey = useClientKey();
  const hasDraft = Boolean(text.trim());

  useEffect(() => {
    onDraftChange?.(hasDraft);
  }, [hasDraft, onDraftChange]);

  useEffect(() => () => {
    onDraftChange?.(false);
    onFocusChange?.(false);
  }, [onDraftChange, onFocusChange]);

  const narrate = useGameAction<undefined>(game.id, (client) => publishNarration(client, game.id, { text: text.trim(), client_key: clientKey.current() }), {
    onDone: () => { setText(""); clientKey.next(); },
  });

  return (
    <GmComposerBox
      text={text}
      onTextChange={setText}
      onSubmit={() => { narrate.mutate(undefined); }}
      onFocusChange={onFocusChange}
      primary={!deferPrimary && !game.busy && !game.pending_roll}
      loading={narrate.isPending}
      error={narrate.error ? <Banner tone="danger">{errorText(narrate.error)}</Banner> : undefined}
    />
  );
}

/** The assigned roller can act. Other seats see a pending request. */
export function RollPrompt({
  game,
  seatId,
  request,
  who,
  waiting,
  deferPrimary = false,
  onBeginGrab,
  onAbortGrab,
}: {
  game: GameDetail;
  seatId: string;
  request: NonNullable<GameDetail["pending_roll"]>;
  who: string;
  waiting?: boolean;
  deferPrimary?: boolean;
  onBeginGrab?: (preview: RollGrabPreview) => void;
  onAbortGrab?: () => void;
}) {
  const { reason, target, formula, comparator, basis } = request;
  const key = useClientKey();
  const roll = useGameAction<undefined>(game.id, (client) => submitRoll(client, game.id, { seat_id: seatId, client_key: key.current() }), { onDone: key.next });
  const mine = seatId === game.my_seat_id;

  useEffect(() => {
    if (roll.error) onAbortGrab?.();
  }, [onAbortGrab, roll.error]);

  const handleGrabRoll = onBeginGrab && !waiting
    ? ({ startX, startY }: { readonly startX: number; readonly startY: number }) => {
        onBeginGrab({
          id: `grab-${key.current()}`,
          formula,
          actor: mine ? game.me?.name : who,
          reason,
          target,
          comparator,
          startX,
          startY,
          onCommit: () => { roll.mutate(undefined); },
        });
      }
    : undefined;

  return (
    <RollPromptCard
      who={who}
      formula={formula}
      reason={reason}
      basis={basis}
      target={target}
      comparator={comparator}
      mode={waiting ? "waiting" : mine ? "mine" : "gm"}
      primary={!deferPrimary && (mine || game.me?.role === "gm")}
      loading={roll.isPending}
      error={roll.error ? <Banner tone="danger">{errorText(roll.error)}</Banner> : undefined}
      onRoll={() => { roll.mutate(undefined); }}
      onGrabRoll={handleGrabRoll}
    />
  );
}
