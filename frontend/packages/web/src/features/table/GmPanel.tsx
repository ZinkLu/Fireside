import type { GameDetail, GamePace, SeatDetail } from "@fireside/api-client";
import { paceLabels, seatRoleLabels } from "@fireside/domain";
import { Banner, Button, Dialog, Checkbox, Field, Menu, Select, Segmented, SurfaceTray, TextArea, TextInput } from "@fireside/ui";
import { NotePanel } from "./SeatPanels";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { ConfirmButton } from "../../shared/ui/ConfirmButton";
import { GmTools } from "./GmTools";
import { SeatAvatar } from "./CastList";
import { useGameAction } from "./api";
import { KnowledgePanel, MarkdownText } from "./KnowledgePanel";
import { SeatCardView, StateList } from "./CardPanel";
import { seatColorOf } from "./seatColor";

interface SeatDialog { kind: "reveal" | "roll" | "state" | "view"; seat: SeatDetail }

function RevealDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail; onClose: () => void }) {
  const client = useClient();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const reveal = useAction(() => client.POST(`/games/${game.id}/reveals`, { body: { seat_id: seat.seat_id, title: title.trim(), text: text.trim() } }), {
    invalidate: [qk.gameKnowledge(game.id, seat.seat_id), qk.gamePrivate(game.id), qk.game(game.id)], successText: "已透露", onSuccess: onClose, onError: () => true,
  });
  return <Dialog open onClose={onClose} title={`透露给${seat.name}`} footer={<Button variant="primary" disabled={!title.trim() || !text.trim()} loading={reveal.isPending} onClick={() => { reveal.mutate(); }}>透露</Button>}>
    <Field label="标题"><TextInput autoFocus value={title} onChange={setTitle} maxLength={80} /></Field>
    <Field label="内容"><TextArea value={text} onChange={setText} rows={5} maxLength={2000} /></Field>
    {reveal.error ? <Banner tone="danger">{errorText(reveal.error)}</Banner> : null}
  </Dialog>;
}

function RollDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [target, setTarget] = useState("");
  const [formula, setFormula] = useState("");
  const [comparator, setComparator] = useState<">=" | "<=" | ">" | "<">(">=");
  const request = useGameAction<undefined>(game.id, "roll-requests", () => ({
    seat_id: seat.seat_id,
    reason: reason.trim(),
    target: target.trim() === "" ? null : Number(target),
    comparator,
    formula: formula.trim(),
  }), { onDone: onClose });
  return <Dialog open onClose={onClose} title={`请${seat.name}掷骰`} footer={<Button variant="primary" disabled={!formula.trim() || !reason.trim()} loading={request.isPending} onClick={() => { request.mutate(undefined); }}>发出请求</Button>}>
    <Field label="为了什么"><TextInput autoFocus value={reason} onChange={setReason} maxLength={200} placeholder="例如：撬开侧门" /></Field>
    <Field label="骰式"><TextInput value={formula} onChange={setFormula} placeholder="2d20kh1+5" /></Field>
    <Field label="门槛（可选）"><TextInput type="number" value={target} onChange={setTarget} /></Field>
    {target.trim() ? <Field label="成功条件"><Select aria-label="成功条件" value={comparator} onChange={setComparator}
      options={[{ value: ">=", label: "达到或高于门槛" }, { value: "<=", label: "达到或低于门槛" }, { value: ">", label: "高于门槛" }, { value: "<", label: "低于门槛" }]} /></Field> : null}
    {request.error ? <Banner tone="danger">{errorText(request.error)}</Banner> : null}
  </Dialog>;
}

function parseStateValue(raw: string): unknown {
  if (!raw.trim()) return null;
  try { return JSON.parse(raw) as unknown; } catch { return raw; }
}

function StateDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail | null; onClose: () => void }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const write = useGameAction<undefined>(game.id, "state", () => ({ seat_id: seat?.seat_id ?? null, key: key.trim(), value: parseStateValue(value) }), { onDone: onClose });
  return <Dialog open onClose={onClose} title={seat ? `记录${seat.name}的状态` : "记录这一局的状态"} footer={<Button variant="primary" disabled={!key.trim()} loading={write.isPending} onClick={() => { write.mutate(undefined); }}>记录</Button>}>
    <Field label="名称"><TextInput autoFocus value={key} onChange={setKey} maxLength={80} placeholder="体力" /></Field>
    <Field label="现在的值" hint="留空清除"><TextInput value={value} onChange={setValue} maxLength={500} placeholder="7" /></Field>
    {write.error ? <Banner tone="danger">{errorText(write.error)}</Banner> : null}
  </Dialog>;
}

function SeatRow({ game, seat, onOpen }: { game: GameDetail; seat: SeatDetail; onOpen: (dialog: SeatDialog) => void }) {
  const live = game.status === "active" && game.me?.role === "gm";
  const pub = game.seats.find((item) => item.id === seat.seat_id);
  const call = useGameAction<undefined>(game.id, "call", () => ({ seat_ids: [seat.seat_id] }));
  const away = !pub?.scene_group;
  const error = call.error;
  return <li className={`fs-seat${away ? " is-away" : ""}`}>
    <SeatAvatar seat={{ name: seat.name, avatar_ref: pub?.avatar_ref ?? null, role: seat.role }} color={seatColorOf(game.seats, seat.seat_id)} away={away} />
    <div className="fs-seat__who"><b>{seat.name}</b><small>{seatRoleLabels[seat.role]} · {away ? "不在场" : "在场"}</small></div>
    <div className="fs-seat__pick">
      {live ? <Button size="sm" loading={call.isPending} onClick={() => { call.mutate(undefined); }}>点名</Button> : null}
      <Menu label={`${seat.name}的操作`} items={[
        { key: "view", label: "查看人物文档和我所知", onSelect: () => { onOpen({ kind: "view", seat }); } },
        ...(live ? [
          { key: "roll", label: "请这位掷骰", onSelect: () => { onOpen({ kind: "roll", seat }); } },
          { key: "reveal", label: "透露信息", onSelect: () => { onOpen({ kind: "reveal", seat }); } },
          { key: "state", label: "记录状态", onSelect: () => { onOpen({ kind: "state", seat }); } },
        ] : []),
      ]} />
    </div>
    {error ? <div className="fs-seat__state"><Banner tone="danger">{errorText(error)}</Banner></div> : null}
  </li>;
}

function SceneForm({ game }: { game: GameDetail }) {
  const [group, setGroup] = useState(game.scene_group ?? "main");
  const [members, setMembers] = useState<string[] | null>(null);
  const [title, setTitle] = useState("");
  const [time, setTime] = useState("");
  const save = useGameAction<undefined>(game.id, "scene", () => ({ group: group.trim(), title: title.trim() || undefined, time: time.trim() || undefined, members: members ?? undefined }));
  const selected = members ?? game.seats.filter(seat => seat.role !== "gm" && seat.scene_group === group).map(seat => seat.id);
  return <div className="fs-scene">
    <Field label="分队"><TextInput value={group} onChange={value => { setGroup(value); setMembers(null); }} /></Field>
    {game.seats.filter(seat => seat.role !== "gm").map(seat => <Checkbox key={seat.id} label={seat.name} checked={selected.includes(seat.id)} onChange={checked => { setMembers(checked ? [...selected, seat.id] : selected.filter(id => id !== seat.id)); }} />)}
    <Field label="场景名"><TextInput value={title} onChange={setTitle} maxLength={120} /></Field>
    <Field label="时间"><TextInput value={time} onChange={setTime} maxLength={120} /></Field>
    {<Button size="sm" disabled={!group.trim()} loading={save.isPending} onClick={() => { save.mutate(undefined); }}>更新场景</Button>}
    {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
  </div>;
}

/** GM controls for pacing, scenes, notes, plans, seats and state. */
export function GmPanel({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const [dialog, setDialog] = useState<SeatDialog | null>(null);
  const [gameState, setGameState] = useState(false);
  const live = game.status === "active" && game.me?.role === "gm";
  const client = useClient();
  const [plan, setPlan] = useState<string | null>(null);
  const savePlan = useAction(() => client.PUT(`/games/${game.id}/gm-notes`, {body:{plan}}),
    {invalidate:[qk.game(game.id)], onSuccess:() => { setPlan(null); }});
  const gm = game.seats.find(seat => seat.role === "gm");
  const takeover = useAction(() => client.PUT(`/games/${game.id}/seats/${gm?.id ?? ""}/occupant`, {body:{occupant:"me"}}),
    {invalidate:[qk.game(game.id)]});
  const pace = useGameAction<GamePace>(game.id, "pace", (value) => ({ pace: value }));
  const end = useGameAction<undefined>(game.id, "end", () => ({}), { successText: "这一局结束了" });
  const others = seats.filter((seat) => seat.role !== "gm");
  const close = () => { setDialog(null); };
  return <div className="gm-panel">
    {game.status === "active" && game.my_seat_id === null && gm && <Button loading={takeover.isPending} onClick={() => { takeover.mutate(); }}>接管 GM 座位</Button>}
    {live ? <section><h3 className="fs-col__title">发言节奏</h3><Segmented aria-label="发言节奏" value={game.pace} options={(Object.keys(paceLabels) as GamePace[]).map((value) => ({ value, label: paceLabels[value] }))} onChange={(value) => { pace.mutate(value); }} />{pace.error ? <Banner tone="danger">{errorText(pace.error)}</Banner> : null}</section> : null}
    {live ? <section><h3 className="fs-col__title">场景</h3><SceneForm key={`${game.scene_title}:${game.scene_time}`} game={game} /></section> : null}
    {live ? <GmTools game={game} /> : null}
    <section><h3 className="fs-col__title">本局计划</h3>{plan === null ? <>
      <MarkdownText text={game.gm?.plan.trim() ? game.gm.plan : "暂无本局计划"} />
      {live && <Button onClick={() => { setPlan(game.gm?.plan ?? ""); }}>编辑计划</Button>}
    </> : <><TextArea aria-label="计划正文" value={plan} onChange={setPlan} rows={7} />
      <Button onClick={() => { setPlan(null); }}>取消</Button>
      <Button loading={savePlan.isPending} onClick={() => { savePlan.mutate(); }}>保存计划</Button></>}</section>
    <NotePanel game={game} seat={seats.find(seat => seat.role === "gm")} />
    <section><h3 className="fs-col__title">座位</h3><SurfaceTray density="compact"><ul className="fs-seats">{others.map((seat) => <SeatRow key={seat.seat_id} game={game} seat={seat} onOpen={setDialog} />)}</ul></SurfaceTray></section>
    <section><div className="gm-panel__head"><h3 className="fs-col__title">这一局的状态</h3>{live ? <Button variant="ghost" size="sm" onClick={() => { setGameState(true); }}>记一项</Button> : null}</div><StateList items={game.gm?.game_state ?? []} /></section>
    {live ? <section className="gm-end"><ConfirmButton variant="danger" confirmation="结束后这一局只能回看，不能再继续。" confirmedLabel="结束这一局" onConfirm={() => { end.mutate(undefined); }}>结束这一局</ConfirmButton>{end.error ? <Banner tone="danger">{errorText(end.error)}</Banner> : null}</section> : null}
    {dialog?.kind === "reveal" ? <RevealDialog game={game} seat={dialog.seat} onClose={close} /> : null}
    {dialog?.kind === "roll" ? <RollDialog game={game} seat={dialog.seat} onClose={close} /> : null}
    {dialog?.kind === "state" ? <StateDialog game={game} seat={dialog.seat} onClose={close} /> : null}
    {dialog?.kind === "view" ? <Dialog open onClose={close} title={dialog.seat.name}><SeatCardView gameId={game.id} seat={dialog.seat} seatColor={seatColorOf(game.seats, dialog.seat.seat_id)} avatarRef={game.seats.find((seat) => seat.id === dialog.seat.seat_id)?.avatar_ref ?? null} /><h3 className="fs-col__title">我所知</h3><KnowledgePanel game={game} seatId={dialog.seat.seat_id} /><NotePanel game={game} seat={dialog.seat} /></Dialog> : null}
    {gameState ? <StateDialog game={game} seat={null} onClose={() => { setGameState(false); }} /> : null}
  </div>;
}
