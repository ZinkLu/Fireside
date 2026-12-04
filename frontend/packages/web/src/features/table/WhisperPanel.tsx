import type { GameDetail, GameEvent, ImageView, SeatDetail } from "@fireside/api-client";
import { mergeEvents, seatNameOf } from "@fireside/domain";
import {
  Banner,
  ChatComposerBar,
  ChatPeerSelector,
  ChatThreadView,
  EmptyState,
  type ChatMessageItem,
} from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { useGamePrivate } from "../../entities/play";
import { useClient } from "../../shared/api/client";
import { mediaImageUrl, tableImageOf } from "../../shared/api/mediaImage";
import { gameViewKey, qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { QueryState } from "../../shared/ui/QueryState";
import { seatColorOf } from "./seatColor";

function ClueAttachment({ image, alt }: { image: ImageView; alt: string }) {
  const [failedKey, setFailedKey] = useState<string | null>(null);

  if (failedKey === image.key) return null;

  return (
    <figure className="fs-clue-attachment">
      <img
        src={mediaImageUrl(image.key, "medium")}
        alt={alt}
        width={image.width}
        height={image.height}
        loading="lazy"
        decoding="async"
        onError={() => { setFailedKey(image.key); }}
      />
    </figure>
  );
}

function toChatMessages(
  events: readonly GameEvent[],
  images: Readonly<Record<string, ImageView>>,
  mine: (event: GameEvent) => boolean,
  speakerOf: (event: GameEvent) => string,
  colorOf: (event: GameEvent) => string | undefined,
): ChatMessageItem[] {
  return events.map((event, index) => {
    if (event.kind === "reveal") {
      const attachment = tableImageOf(images, event.detail.image) ?? tableImageOf(images, event.detail.doc);
      const clueTitle = event.detail.knowledge_title?.trim() ?? "";

      return {
        kind: "reveal",
        id: event.id,
        title: event.detail.knowledge_title ?? undefined,
        text: event.text,
        attachment: attachment ? <ClueAttachment image={attachment} alt={clueTitle.length > 0 ? clueTitle : "线索附图"} /> : undefined,
      };
    }

    const isMine = mine(event);
    const prev = index > 0 ? events[index - 1] : undefined;
    const grouped = prev !== undefined && prev.kind !== "reveal" && prev.author_seat_id === event.author_seat_id && mine(prev) === isMine;

    return {
      kind: "message",
      id: event.id,
      sender: speakerOf(event),
      text: event.text,
      mine: isMine,
      grouped,
      seatColor: colorOf(event),
    };
  });
}

function WhisperEmptyState() {
  return (
    <EmptyState
      tone="quiet"
      icon="mail"
      title="静悄悄的。"
    />
  );
}

function WhisperInput({ game, seatId, placeholder }: { game: GameDetail; seatId?: string; placeholder: string }) {
  const client = useClient();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const key = useRef(crypto.randomUUID().replaceAll("-", ""));

  const send = useAction(() => client.POST(`/games/${game.id}/whispers`, { body: { seat_id: seatId, text: text.trim(), client_key: key.current } }), {
    invalidate: [qk.gamePrivate(game.id)],
    onSuccess: () => { setText(""); key.current = crypto.randomUUID().replaceAll("-", ""); void qc.invalidateQueries({ queryKey: qk.game(game.id) }); },
    onError: () => true,
  });

  return (
    <ChatComposerBar
      value={text}
      onChange={setText}
      onSubmit={() => { send.mutate(); }}
      inputLabel="私信内容"
      placeholder={placeholder}
      sendLabel="发送私信"
      privateTone
      loading={send.isPending}
      error={send.error ? <Banner tone="danger">{errorText(send.error)}</Banner> : undefined}
    />
  );
}

export function PlayerWhispers({ game }: { game: GameDetail }) {
  const events = useGamePrivate(game.id, gameViewKey(game));
  const live = game.status === "active";

  return (
    <div className="fs-chat">
      <QueryState q={events}>
        {(items) => (
          <ChatThreadView
            messages={toChatMessages(
              items,
              game.images,
              (event) => event.author_seat_id === game.my_seat_id,
              (event) => event.author_seat_id ? seatNameOf(game.seats, event.author_seat_id) : "GM",
              (event) => event.author_seat_id ? seatColorOf(game.seats, event.author_seat_id) : undefined,
            )}
            threadKey={`player:${game.id}`}
            emptyState={<WhisperEmptyState />}
          />
        )}
      </QueryState>
      {live ? <WhisperInput game={game} placeholder="私下告诉 GM…" /> : null}
    </div>
  );
}

export function GmWhispers({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const threads = useMemo(() => game.gm?.threads ?? [], [game.gm?.threads]);
  const privateEvents = useGamePrivate(game.id, gameViewKey(game));
  const others = useMemo(() => seats.filter((seat) => seat.role !== "gm"), [seats]);
  const [chosen, setChosen] = useState("");
  const seatId = chosen || (threads.find((thread) => thread.awaiting_gm)?.seat_id ?? threads.at(0)?.seat_id ?? others.at(0)?.seat_id ?? "");
  const thread = threads.find((item) => item.seat_id === seatId);
  const activeSeat = others.find((seat) => seat.seat_id === seatId);

  const peers = useMemo(
    () => others.map((seat) => ({
      id: seat.seat_id,
      name: seat.name,
      seatColor: seatColorOf(game.seats, seat.seat_id),
      awaiting: Boolean(threads.find((item) => item.seat_id === seat.seat_id)?.awaiting_gm),
    })),
    [game.seats, others, threads],
  );

  const privateData = privateEvents.data;

  const messages = useMemo(() => {
    const whispers = thread?.messages ?? [];
    const reveals = (privateData ?? []).filter((event) => event.kind === "reveal" && event.detail.shared.includes(seatId));

    return toChatMessages(
      reveals.length ? mergeEvents(whispers, reveals) : whispers,
      game.images,
      (event) => event.author_seat_id !== seatId,
      (event) => event.author_seat_id ? seatNameOf(game.seats, event.author_seat_id) : (activeSeat?.name ?? "玩家"),
      (event) => event.author_seat_id ? seatColorOf(game.seats, event.author_seat_id) : undefined,
    );
  }, [activeSeat?.name, game.images, game.seats, privateData, seatId, thread?.messages]);

  return (
    <div className="fs-chat">
      <ChatPeerSelector peers={peers} selectedId={seatId} onSelect={setChosen} />
      <ChatThreadView
        messages={messages}
        threadKey={`gm:${seatId}`}
        emptyState={<WhisperEmptyState />}
      />
      {game.status === "active" && game.me?.role === "gm" && seatId ? (
        <WhisperInput
          key={seatId}
          game={game}
          seatId={seatId}
          placeholder={`回复${activeSeat?.name ?? "这位玩家"}…`}
        />
      ) : null}
    </div>
  );
}
