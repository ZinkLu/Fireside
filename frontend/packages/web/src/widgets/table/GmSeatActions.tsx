import { parseAttributeValue } from "@fireside/domain/json";
import { callSeats, requestRoll, updateState, reveal as revealClue, useGameBook } from "@/entities/play";
import type { GameDetail, SeatDetail } from "@fireside/api-client";
import {
  Banner,
  Button,
  Dialog,
  Field,
  Menu,
  Select,
  TextArea,
  TextInput,
} from "@fireside/ui";
import { SeatCard } from "@fireside/play-ui";
import { useMemo, useState } from "react";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { useGameAction } from "./api";
import { SeatAvatar, seatColorOf } from "@/features/cast";
import { bookDocumentOptions, documentImageChoices } from "./tableVisuals";

export interface SeatDialog { kind: "reveal" | "roll" | "state" | "view"; seat: SeatDetail }

/** Give a clue to one seat, or with no seat lay it on the table for everyone in the scene. */
export function RevealDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail | null; onClose: () => void }) {
  const client = useClient();
  const [key] = useState(() => crypto.randomUUID());
  const book = useGameBook(game, true);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [doc, setDoc] = useState("");
  const [imageSelector, setImageSelector] = useState("");

  const docOptions = useMemo(
    () => [{ value: "", label: "不附图" }, ...bookDocumentOptions(book.data)],
    [book.data],
  );

  const selectedEntry = useMemo(
    () => book.data?.entries.find((entry) => entry.id === doc),
    [book.data, doc],
  );

  const imageChoices = useMemo(() => documentImageChoices(selectedEntry), [selectedEntry]);

  const effectiveImage = imageChoices.some((choice) => choice.value === imageSelector)
    ? imageSelector
    : (imageChoices.at(0)?.value ?? "");

  const reveal = useAction(() => revealClue(client, game.id, {
      seats: seat ? [seat.seat_id] : [],
      title: title.trim(),
      text: text.trim(),
      doc: doc || null,
      image: doc && effectiveImage ? effectiveImage : null,
      client_key: key,
    }), {
    invalidate: [qk.gamePrivate(game.id), qk.gameEvents(game.id), qk.game(game.id)],
    successText: seat ? "已透露" : "线索已公开",
    onSuccess: onClose,
    onError: () => true,
  });

  return (
    <Dialog open onClose={onClose} title={seat ? `透露给${seat.name}` : "公开一条线索"} footer={<Button variant="primary" disabled={!title.trim() || (!text.trim() && !doc)} loading={reveal.isPending} onClick={() => { reveal.mutate(); }}>{seat ? "透露" : "公开给在场的人"}</Button>}>
      <Field label="标题"><TextInput autoFocus value={title} onChange={setTitle} maxLength={80} /></Field>
      <Field label="内容"><TextArea value={text} onChange={setText} rows={5} maxLength={2000} /></Field>
      {docOptions.length > 1 ? (
        <Field label="附带资料图（可选）">
          <Select aria-label="附带资料图（可选）" value={doc} onChange={(next) => { setDoc(next); setImageSelector(""); }} options={docOptions} />
        </Field>
      ) : null}
      {doc && imageChoices.length > 0 ? (
        <Field label="文档内图片">
          <Select
            aria-label="文档内图片"
            value={effectiveImage}
            onChange={setImageSelector}
            options={imageChoices.map(({ value, label }) => ({ value, label }))}
          />
        </Field>
      ) : null}
      {reveal.error ? <Banner tone="danger">{errorText(reveal.error)}</Banner> : null}
    </Dialog>
  );
}

export function RollDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [target, setTarget] = useState("");
  const [formula, setFormula] = useState("");
  const [comparator, setComparator] = useState<">=" | "<=" | ">" | "<">(">=");

  const request = useGameAction<undefined>(game.id, (client) => requestRoll(client, game.id, {
    seat_id: seat.seat_id,
    reason: reason.trim(),
    target: target.trim() === "" ? null : Number(target),
    comparator,
    formula: formula.trim(), basis: "",
  }), { onDone: onClose });

  return (
    <Dialog open onClose={onClose} title={`请${seat.name}掷骰`} footer={<Button variant="primary" disabled={!formula.trim()} loading={request.isPending} onClick={() => { request.mutate(undefined); }}>发出请求</Button>}>
      <Field label="为了什么（可选）" hint="在场的人都能看到，只写要判定的事。"><TextInput autoFocus value={reason} onChange={setReason} maxLength={200} placeholder="能否撬开侧门" /></Field>
      <Field label="骰式"><TextInput value={formula} onChange={setFormula} placeholder="2d20kh1+5" /></Field>
      <Field label="门槛（可选）"><TextInput type="number" value={target} onChange={setTarget} /></Field>
      {target.trim() ? (
        <Field label="成功条件">
          <Select
            aria-label="成功条件"
            value={comparator}
            onChange={setComparator}
            options={[{ value: ">=", label: "达到或高于门槛" }, { value: "<=", label: "达到或低于门槛" }, { value: ">", label: "高于门槛" }, { value: "<", label: "低于门槛" }]}
          />
        </Field>
      ) : null}
      {request.error ? <Banner tone="danger">{errorText(request.error)}</Banner> : null}
    </Dialog>
  );
}

export function StateDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail; onClose: () => void }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const write = useGameAction<undefined>(game.id, (client) => updateState(client, game.id, { seat_id: seat.seat_id, key: key.trim(), value: value.trim() ? parseAttributeValue(value) : null }), { onDone: onClose });

  return (
    <Dialog open onClose={onClose} title={`记录${seat.name}的状态`} footer={<Button variant="primary" disabled={!key.trim()} loading={write.isPending} onClick={() => { write.mutate(undefined); }}>记录</Button>}>
      <Field label="名称"><TextInput autoFocus value={key} onChange={setKey} maxLength={80} placeholder="体力" /></Field>
      <Field label="现在的值" hint="留空清除"><TextInput value={value} onChange={setValue} maxLength={500} placeholder="7" /></Field>
      {write.error ? <Banner tone="danger">{errorText(write.error)}</Banner> : null}
    </Dialog>
  );
}

export function GmSeatRow({ game, seat, onOpen }: { game: GameDetail; seat: SeatDetail; onOpen: (dialog: SeatDialog) => void }) {
  const live = game.status === "active" && game.me?.role === "gm";
  const pub = game.seats.find((item) => item.id === seat.seat_id);
  const call = useGameAction<undefined>(game.id, (client) => callSeats(client, game.id, { seat_ids: [seat.seat_id] }));
  const away = !pub?.on_scene;
  const color = seatColorOf(game.seats, seat.seat_id);

  return (
    <SeatCard
      compact
      seatColor={color}
      dimmed={away}
      avatar={<SeatAvatar seat={{ name: seat.name, entity_id: seat.entity_id, role: seat.role }} images={game.images} color={color} away={away} />}
      name={seat.name}
      subtitle={away ? "不在场" : undefined}
      control={
        <>
          {live ? (
            <Button
              size="sm"
              loading={call.isPending}
              disabledReason={away ? "不在场，先在「场景与在场人物」里加入场景再点名" : undefined}
              onClick={() => { call.mutate(undefined); }}
            >
              点名
            </Button>
          ) : null}
          <Menu
            label={`${seat.name}的操作`}
            items={[
              { key: "view", label: "查看人物文档和线索", onSelect: () => { onOpen({ kind: "view", seat }); } },
              ...(live ? [
                { key: "roll", label: "请掷骰", onSelect: () => { onOpen({ kind: "roll", seat }); } },
                { key: "reveal", label: "透露信息", onSelect: () => { onOpen({ kind: "reveal", seat }); } },
                { key: "state", label: "记录状态", onSelect: () => { onOpen({ kind: "state", seat }); } },
              ] : []),
            ]}
          />
        </>
      }
      secondary={call.error ? <Banner tone="danger">{errorText(call.error)}</Banner> : undefined}
    />
  );
}
