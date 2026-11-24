import type { GameDetail, SeatDetail } from "@fireside/api-client";
import { seatNameOf } from "@fireside/domain";
import { Banner, Button, TextArea } from "@fireside/ui";
import { useRef, useState } from "react";
import { useGameOoc } from "../../entities/play";
import { useClient } from "../../shared/api/client";
import { gameViewKey, qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { QueryState } from "../../shared/ui/QueryState";
import { MarkdownText } from "./KnowledgePanel";

export function DiscussionPanel({ game }: { game: GameDetail }) {
  const messages = useGameOoc(game.id, gameViewKey(game));
  const client = useClient();
  const key = useRef(crypto.randomUUID());
  const [message, setMessage] = useState("");
  const send = useAction(() => client.POST(`/games/${game.id}/posts`, {
    body: { kind: "ooc", speech: message.trim(), client_key: key.current },
  }), {
    invalidate: [qk.gameOoc(game.id)],
    onSuccess: () => { setMessage(""); key.current = crypto.randomUUID(); },
  });
  return <section className="fs-whisper" aria-label="场外讨论">
    <QueryState q={messages}>{items => <ul className="fs-whisper__list">{items.map(event =>
      <li className="fs-whisper__msg" key={event.id}><small>{event.author_seat_id ? seatNameOf(game.seats, event.author_seat_id) : "房主"}</small><p>{event.text}</p></li>)}</ul>}</QueryState>
    {game.status === "active" && <form className="fs-whisper__input" onSubmit={event => { event.preventDefault(); if (message.trim()) send.mutate(); }}>
      <TextArea rows={2} aria-label="场外消息" value={message} onChange={setMessage} />
      <Button type="submit" loading={send.isPending} disabled={!message.trim()}>发送</Button>
    </form>}
  </section>;
}

export function NotePanel({ game, seat }: { game: GameDetail; seat?: SeatDetail }) {
  const client = useClient();
  const [draft, setDraft] = useState<string | null>(null);
  const gm = game.seats.find(s => s.role === "gm");
  const id = seat?.seat_id ?? (game.gm ? gm?.id : undefined);
  const note = seat?.note ?? game.gm?.notes ?? "";
  const save = useAction(() => client.PUT(`/games/${game.id}/seats/${id ?? ""}/note`, { body: { markdown: draft } }),
    { invalidate: [qk.game(game.id)], onSuccess: () => { setDraft(null); } });
  if (!id) return null;
  return <section><h3 className="fs-col__title">{id === gm?.id ? "主持记录" : "自由笔记本"}</h3>
    {draft === null ? <>
      <MarkdownText text={note || "暂无笔记"} />
      {game.my_seat_id === id && game.status === "active" && <Button onClick={() => { setDraft(note); }}>编辑笔记</Button>}
    </> : <>
      <TextArea aria-label="笔记正文" rows={10} value={draft} onChange={setDraft} />
      {Boolean(save.error) && <Banner tone="danger">{errorText(save.error)}</Banner>}
      <Button onClick={() => { setDraft(null); }}>取消</Button>
      <Button variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存笔记</Button>
    </>}
  </section>;
}
