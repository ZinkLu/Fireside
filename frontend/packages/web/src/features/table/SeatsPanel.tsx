// glossary-exception: Seat assignments include model configuration.
import type { GameDetail, InviteOut, SeatOccupant, SeatPublic } from "@fireside/api-client";
import { occupantLabels, seatRoleLabels } from "@fireside/domain";
import { ActionRow, Banner, Button, Icon, Menu, SeatCard, SeatList, Tag, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { useNotify } from "../../shared/ui/notice";
import { SeatAvatar } from "./CastList";
import { seatColorOf } from "./seatColor";

const seatOccupants = (seat: SeatPublic): SeatOccupant[] => seat.role === "gm" ? ["ai", "me"] : ["ai", "me", "open"];

const occupantMenuLabel = (seat: SeatPublic, occupant: SeatOccupant) =>
  occupant === "ai" ? "交给 AI" : occupant === "open" ? "留给朋友" : seat.role === "gm" ? "由我担任" : "由我扮演";

function occupantText(seat: SeatPublic) {
  if (seat.waiting_for_player) return "等朋友入座";

  return seat.occupant_kind === "ai" ? occupantLabels.ai : seat.occupant_name || "朋友";
}

function SeatRow({ game, seat }: { game: GameDetail; seat: SeatPublic }) {
  const client = useClient();
  const qc = useQueryClient();
  const notify = useNotify();
  const [link, setLink] = useState("");
  const [editingModel, setEditingModel] = useState(false);

  const assign = useAction((occupant: SeatOccupant) => client.PUT<GameDetail>(`/games/${game.id}/seats/${seat.id}/occupant`, { body: { occupant } }), {
    onSuccess: (updated) => { qc.setQueryData(qk.game(game.id), updated); },
    successText: "已换人",
    onError: () => true,
  });

  const invite = useAction(() => client.POST<InviteOut>(`/games/${game.id}/seats/${seat.id}/invites`, { body: {} }), {
    onSuccess: (out) => { setLink(new URL(new URL(out.url, window.location.origin).pathname, window.location.origin).href); },
    onError: () => true,
  });

  const [model, setModel] = useState(seat.model_id ?? "");

  const updateModel = useAction(() => client.PUT(`/games/${game.id}/seats/${seat.id}/model`, { body: { model_id: model.trim() || null } }), {
    invalidate: [qk.game(game.id)],
    successText: "已更新模型",
    onSuccess: () => { setEditingModel(false); },
    onError: () => true,
  });

  const error = assign.error ?? invite.error ?? updateModel.error;
  const live = game.status === "active";
  const mine = seat.id === game.my_seat_id;
  const color = seatColorOf(game.seats, seat.id);
  const copy = () => { void navigator.clipboard.writeText(link).then(() => { notify("已复制邀请链接", "success"); }); };

  const secondaryItems: ReactNode[] = [];

  if (live && seat.occupant_kind === "ai") {
    secondaryItems.push(
      editingModel ? (
        <form
          key="model-form"
          className="fs-seat-inline-form"
          onSubmit={(event) => { event.preventDefault(); updateModel.mutate(); }}
        >
          <TextInput
            aria-label={`${seat.name}的模型`}
            value={model}
            onChange={setModel}
            placeholder="留空用默认模型"
            className="fs-input--mono"
          />
          <Button type="submit" size="sm" variant="primary" disabled={model === (seat.model_id ?? "")} loading={updateModel.isPending}>保存模型</Button>
          <Button size="sm" variant="ghost" onClick={() => { setModel(seat.model_id ?? ""); setEditingModel(false); }}>取消</Button>
        </form>
      ) : (
        <ActionRow key="model-summary" align="between">
          <span className="fs-seat-meta-label">
            <Icon name="sliders" size={13} />
            <span>{seat.model_id ? `模型：${seat.model_id}` : "默认模型"}</span>
          </span>
          <Button size="sm" variant="ghost" onClick={() => { setEditingModel(true); }}>
            {seat.model_id ? "修改" : "指定模型"}
          </Button>
        </ActionRow>
      ),
    );
  }

  if (link) {
    secondaryItems.push(
      <div key="invite" className="fs-invite">
        <TextInput aria-label="邀请链接" value={link} readOnly onChange={() => undefined} />
        <Button size="sm" onClick={copy}>复制</Button>
      </div>,
    );
  }

  if (error) {
    secondaryItems.push(<Banner key="error" tone="danger">{errorText(error)}</Banner>);
  }

  return (
    <SeatCard
      compact
      className="table-seat"
      seatColor={color}
      highlight={mine}
      avatar={<SeatAvatar seat={seat} images={game.images} color={color} />}
      name={seat.name}
      badge={mine ? <Tag tone="you">你</Tag> : null}
      subtitle={`${seatRoleLabels[seat.role]} · ${occupantText(seat)}`}
      control={
        live ? (
          <>
            {seat.role !== "gm" ? <Button size="sm" loading={invite.isPending} onClick={() => { invite.mutate(); }}>邀请朋友</Button> : null}
            <Menu label={`${seat.name}由谁来`} items={seatOccupants(seat).map((occupant) => ({ key: occupant, label: occupantMenuLabel(seat, occupant), onSelect: () => { assign.mutate(occupant); } }))} />
          </>
        ) : undefined
      }
      secondary={secondaryItems.length ? <>{secondaryItems}</> : undefined}
    />
  );
}

/** Knowledge, notes and state stay with the seat on handoff. */
export function SeatsPanel({ game }: { game: GameDetail }) {
  return (
    <SeatList aria-label="座位列表">
      {game.seats.map((seat) => <SeatRow key={seat.id} game={game} seat={seat} />)}
    </SeatList>
  );
}
