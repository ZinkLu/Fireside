// glossary-exception: Seat assignments include model configuration.
import type { GameDetail, InviteOut, SeatOccupant, SeatPublic } from "@fireside/api-client";
import { occupantLabels, seatRoleLabels } from "@fireside/domain";
import { Banner, Button, Menu, SurfaceTray, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { useNotify } from "../../shared/ui/notice";
import { SeatAvatar } from "./CastList";
import { seatColorOf } from "./seatColor";

const OCCUPANT_LABEL: Readonly<Record<SeatOccupant, string>> = { ai: "交给 AI", me: "我来坐", open: "空出来" };
const seatOccupants = (seat: SeatPublic): SeatOccupant[] => seat.role === "gm" ? ["ai", "me"] : ["ai", "me", "open"];

function occupantText(seat: SeatPublic) {
  if (seat.waiting_for_player) return "等朋友入座";
  return seat.occupant_kind === "ai" ? occupantLabels.ai : seat.occupant_name || "朋友";
}

function SeatRow({ game, seat }: { game: GameDetail; seat: SeatPublic }) {
  const client = useClient();
  const qc = useQueryClient();
  const notify = useNotify();
  const [link, setLink] = useState("");
  const assign = useAction((occupant: SeatOccupant) => client.PUT<GameDetail>(`/games/${game.id}/seats/${seat.id}/occupant`, { body: { occupant } }), {
    onSuccess: (updated) => { qc.setQueryData(qk.game(game.id), updated); }, successText: "已换人", onError: () => true,
  });
  const invite = useAction(() => client.POST<InviteOut>(`/games/${game.id}/seats/${seat.id}/invites`, { body: {} }), {
    onSuccess: (out) => { setLink(new URL(new URL(out.url, window.location.origin).pathname, window.location.origin).href); }, onError: () => true,
  });
  const error = assign.error ?? invite.error;
  const [model, setModel] = useState(seat.model_id ?? "");
  const updateModel = useAction(() => client.PUT(`/games/${game.id}/seats/${seat.id}/model`, {body: {model_id: model.trim() || null}}),
    {invalidate: [qk.game(game.id)]});
  const live = game.status === "active";
  const copy = () => { void navigator.clipboard.writeText(link).then(() => { notify("已复制邀请链接", "success"); }); };
  return <li className="fs-seat table-seat">
    <SeatAvatar seat={seat} color={seatColorOf(game.seats, seat.id)} />
    <div className="fs-seat__who"><b>{seat.name}</b><small>{seatRoleLabels[seat.role]} · {occupantText(seat)}</small></div>
    {live && seat.occupant_kind === "ai" && <form onSubmit={event => { event.preventDefault(); updateModel.mutate(); }}>
      <TextInput aria-label={`${seat.name}的模型`} value={model} onChange={setModel} placeholder="默认模型" />
      <Button type="submit" size="sm" disabled={model === (seat.model_id ?? "")} loading={updateModel.isPending}>保存模型</Button>
    </form>}
    <div className="fs-seat__pick">
      {live && seat.role !== "gm" ? <Button size="sm" loading={invite.isPending} onClick={() => { invite.mutate(); }}>邀请朋友</Button> : null}
      {live ? <Menu label={`${seat.name}由谁来`} items={seatOccupants(seat).map((occupant) => ({ key: occupant, label: OCCUPANT_LABEL[occupant], onSelect: () => { assign.mutate(occupant); } }))} /> : null}
    </div>
    {link ? <div className="fs-seat__state fs-invite"><TextInput aria-label="邀请链接" value={link} readOnly onChange={() => undefined} /><Button size="sm" onClick={copy}>复制</Button></div> : null}
    {error ? <div className="fs-seat__state"><Banner tone="danger">{errorText(error)}</Banner></div> : null}
  </li>;
}

/** Knowledge, notes and state stay with the seat on handoff. */
export function SeatsPanel({ game }: { game: GameDetail }) {
  return <div className="seats-panel">
    <SurfaceTray density="compact"><ul className="fs-seats">{game.seats.map((seat) => <SeatRow key={seat.id} game={game} seat={seat} />)}</ul></SurfaceTray>
  </div>;
}
