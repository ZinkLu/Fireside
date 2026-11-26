import type { GameDetail, GameEvent, SeatDetail } from "@fireside/api-client";
import { Banner, Button, EmptyState, Icon, Select, TextArea } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useGamePrivate } from "../../entities/play";
import { useClient } from "../../shared/api/client";
import { gameViewKey, qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { QueryState } from "../../shared/ui/QueryState";

function Thread({ messages, mine }: { messages: readonly GameEvent[]; mine: (event: GameEvent) => boolean }) {
  if (!messages.length) {
    return (
      <EmptyState
        tone="quiet"
        icon="mail"
        title="还没有悄悄话。"
        hint="私下递给 GM 的消息，或者 GM 悄悄告诉你的事会留在这里。"
      />
    );
  }

  return (
    <ul className="fs-whisper__list">
      {messages.map((event) => (
        event.kind === "reveal" ? (
          <li key={event.id} className="fs-whisper__reveal">
            <small><Icon name="eye" size={14} />GM 透露{event.detail.knowledge_title ? `：${event.detail.knowledge_title}` : ""}</small>
            <p>{event.text}</p>
          </li>
        ) : (
          <li key={event.id} className={`fs-whisper__msg${mine(event) ? " is-mine" : ""}`}>
            <p>{event.text}</p>
          </li>
        )
      ))}
    </ul>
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
    <form className="fs-whisper__input" onSubmit={(event) => {
      event.preventDefault();

      if (text.trim()) send.mutate();
    }}>
      {send.error ? <Banner tone="danger">{errorText(send.error)}</Banner> : null}
      <TextArea aria-label="私信内容" rows={2} value={text} onChange={setText} maxLength={2000} placeholder={placeholder} />
      <Button variant="primary" size="sm" type="submit" disabled={!text.trim()} loading={send.isPending}>发送</Button>
    </form>
  );
}

export function PlayerWhispers({ game }: { game: GameDetail }) {
  const events = useGamePrivate(game.id, gameViewKey(game));
  const live = game.status === "active";

  return (
    <div className="fs-whisper">
      <QueryState q={events}>{(items) => <Thread messages={items} mine={(event) => event.author_seat_id === game.my_seat_id} />}</QueryState>
      {live ? <WhisperInput game={game} placeholder="私下问 GM，或者告诉 GM 你的打算" /> : null}
    </div>
  );
}

export function GmWhispers({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const threads = game.gm?.threads ?? [];
  const others = seats.filter((seat) => seat.role !== "gm");
  const [chosen, setChosen] = useState("");
  const seatId = chosen || (threads.find((thread) => thread.awaiting_gm)?.seat_id ?? threads.at(0)?.seat_id ?? others.at(0)?.seat_id ?? "");
  const thread = threads.find((item) => item.seat_id === seatId);
  const label = (seat: SeatDetail) => `${seat.name}${threads.find((item) => item.seat_id === seat.seat_id)?.awaiting_gm ? " · 等回复" : ""}`;

  return (
    <div className="fs-whisper">
      <div className="fs-whisper__head"><Icon name="mail" size={16} />私信</div>
      <Select aria-label="和谁的私信" value={seatId} options={others.map((seat) => ({ value: seat.seat_id, label: label(seat) }))} onChange={setChosen} />
      <Thread messages={thread?.messages ?? []} mine={(event) => event.author_seat_id !== seatId} />
      {game.status === "active" && game.me?.role === "gm" && seatId ? (
        <WhisperInput key={seatId} game={game} seatId={seatId} placeholder="回复这位玩家，只有对方看得到" />
      ) : null}
    </div>
  );
}
