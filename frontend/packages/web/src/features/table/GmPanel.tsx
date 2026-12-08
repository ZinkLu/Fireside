import type { GameDetail, GamePace, SeatDetail } from "@fireside/api-client";
import { paceLabels, type JsonValue } from "@fireside/domain";
import {
  ActionRow,
  Banner,
  Button,
  Checkbox,
  Collapsible,
  Dialog,
  EmptyState,
  Field,
  Menu,
  PanelSection,
  SeatCard,
  SeatList,
  Segmented,
  Select,
  TextArea,
  TextInput,
} from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useGameBook } from "../../entities/play";
import { useClient } from "../../shared/api/client";
import { tableImageOf } from "../../shared/api/mediaImage";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { ConfirmButton } from "../../shared/ui/ConfirmButton";
import { useGameAction } from "./api";
import { SeatCardView, StateList } from "./CardPanel";
import { SeatAvatar } from "./CastList";
import { GmTools } from "./GmTools";
import { GM_PERSONA_MAX_LENGTH, GM_PERSONA_PLACEHOLDER } from "./GmPersonaDialog";
import { KnowledgePanel, MarkdownText } from "./KnowledgePanel";
import { seatColorOf } from "./seatColor";
import { NotePanel } from "./SeatPanels";
import { activeBodyImageSelector, bookDocumentOptions, documentImageChoices } from "./tableVisuals";

interface SeatDialog { kind: "reveal" | "roll" | "state" | "view"; seat: SeatDetail }

/** Give a clue to one seat, or with no seat lay it on the table for everyone in the scene. */
function RevealDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail | null; onClose: () => void }) {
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

  const reveal = useAction(() => client.POST(`/games/${game.id}/reveals`, {
    body: {
      seats: seat ? [seat.seat_id] : [],
      title: title.trim(),
      text: text.trim(),
      doc: doc || null,
      image: doc && effectiveImage ? effectiveImage : null,
      client_key: key,
    },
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

  return (
    <Dialog open onClose={onClose} title={`请${seat.name}掷骰`} footer={<Button variant="primary" disabled={!formula.trim() || !reason.trim()} loading={request.isPending} onClick={() => { request.mutate(undefined); }}>发出请求</Button>}>
      <Field label="为了什么"><TextInput autoFocus value={reason} onChange={setReason} maxLength={200} placeholder="例如：撬开侧门" /></Field>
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

/** Decode free-form state input: empty clears, JSON literals keep their type, anything else stays text. */
function parseStateValue(raw: string): JsonValue {
  if (!raw.trim()) return null;

  try {
    // SAFETY: JSON.parse returns exactly the JSON encoding of the author's input, which the state endpoint stores verbatim.
    return JSON.parse(raw) as JsonValue;
  } catch {
    return raw;
  }
}

function StateDialog({ game, seat, onClose }: { game: GameDetail; seat: SeatDetail | null; onClose: () => void }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const write = useGameAction<undefined>(game.id, "state", () => ({ seat_id: seat?.seat_id ?? null, key: key.trim(), value: parseStateValue(value) }), { onDone: onClose });

  return (
    <Dialog open onClose={onClose} title={seat ? `记录${seat.name}的状态` : "记录本局状态"} footer={<Button variant="primary" disabled={!key.trim()} loading={write.isPending} onClick={() => { write.mutate(undefined); }}>记录</Button>}>
      <Field label="名称"><TextInput autoFocus value={key} onChange={setKey} maxLength={80} placeholder="体力" /></Field>
      <Field label="现在的值" hint="留空清除"><TextInput value={value} onChange={setValue} maxLength={500} placeholder="7" /></Field>
      {write.error ? <Banner tone="danger">{errorText(write.error)}</Banner> : null}
    </Dialog>
  );
}

function GmSeatRow({ game, seat, onOpen }: { game: GameDetail; seat: SeatDetail; onOpen: (dialog: SeatDialog) => void }) {
  const live = game.status === "active" && game.me?.role === "gm";
  const pub = game.seats.find((item) => item.id === seat.seat_id);
  const call = useGameAction<undefined>(game.id, "call", () => ({ seat_ids: [seat.seat_id] }));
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

interface SceneUpdateBody {
  title?: string;
  time?: string;
  members?: string[];
  place?: string | null;
  image?: string | null;
}

function SceneForm({ game }: { game: GameDetail }) {
  const book = useGameBook(game, true);
  const [members, setMembers] = useState<string[] | null>(null);
  const [title, setTitle] = useState("");
  const [time, setTime] = useState("");
  const [place, setPlace] = useState<string>(game.scene_place ?? "");
  const [imageOverride, setImageOverride] = useState<string | null>(null);

  const placeOptions = useMemo(
    () => [{ value: "", label: "不指定地点" }, ...bookDocumentOptions(book.data)],
    [book.data],
  );

  const selectedEntry = useMemo(
    () => book.data?.entries.find((entry) => entry.id === place),
    [book.data, place],
  );

  const imageChoices = useMemo(() => {
    const choices = documentImageChoices(selectedEntry);

    if (!choices.length) return [];

    if (choices[0]?.value === "") return choices;

    return [{ value: "", label: "不指定配图", assetId: null }, ...choices];
  }, [selectedEntry]);

  const initialImageSelector = useMemo(
    () => (place === (game.scene_place ?? "") ? activeBodyImageSelector(selectedEntry, game.scene_image) : ""),
    [place, game.scene_place, game.scene_image, selectedEntry],
  );

  const imageSelector = imageOverride ?? initialImageSelector;
  const nextPlace = place || null;
  const placeChanged = nextPlace !== game.scene_place;
  const imageChanged = imageSelector !== initialImageSelector;

  const save = useGameAction<undefined>(game.id, "scene", () => {
    const body: SceneUpdateBody = {
      title: title.trim() || undefined,
      time: time.trim() || undefined,
      members: members ?? undefined,
    };

    if (placeChanged) body.place = nextPlace;

    if (imageChanged || (placeChanged && imageSelector)) body.image = imageSelector || null;

    return body;
  }, {
    // The returned table is the new baseline: unsaved edits are gone and presence follows the seats again.
    onDone: () => {
      setMembers(null);
      setTitle("");
      setTime("");
      setImageOverride(null);
    },
  });

  const selected = members ?? game.seats.filter((seat) => seat.role !== "gm" && seat.on_scene).map((seat) => seat.id);

  return (
    <div className="gm-scene-form">
      <div className="gm-scene-members">
        {game.seats.filter((seat) => seat.role !== "gm").map((seat) => (
          <Checkbox
            key={seat.id}
            label={seat.name}
            checked={selected.includes(seat.id)}
            onChange={(checked) => { setMembers(checked ? [...selected, seat.id] : selected.filter((id) => id !== seat.id)); }}
          />
        ))}
      </div>
      <Field label="场景名"><TextInput value={title} onChange={setTitle} maxLength={120} placeholder={game.scene_title} /></Field>
      <Field label="时间"><TextInput value={time} onChange={setTime} maxLength={120} placeholder={game.scene_time || undefined} /></Field>
      {placeOptions.length > 1 ? (
        <Field label="场景地点">
          <Select aria-label="场景地点" value={place} onChange={(next) => { setPlace(next); setImageOverride(""); }} options={placeOptions} />
        </Field>
      ) : null}
      {place && imageChoices.length > 1 ? (
        <Field label="场景配图（可选）">
          <Select
            aria-label="场景配图（可选）"
            value={imageSelector}
            onChange={setImageOverride}
            options={imageChoices.map(({ value, label }) => ({ value, label }))}
          />
        </Field>
      ) : null}
      <ActionRow align="end">
        <Button size="sm" loading={save.isPending} onClick={() => { save.mutate(undefined); }}>更新场景</Button>
      </ActionRow>
      {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
    </div>
  );
}

function DirectorRequestDialog({ game, onClose }: { game: GameDetail; onClose: () => void }) {
  const [key] = useState(() => crypto.randomUUID());
  const [instruction, setInstruction] = useState("");

  const ask = useGameAction<undefined>(game.id, "director-requests", () => ({ instruction: instruction.trim(), client_key: key }), {
    onDone: onClose,
    successText: "幕后开始准备了",
  });

  return (
    <Dialog open onClose={onClose} title="请幕后准备" footer={<Button variant="primary" disabled={!instruction.trim()} loading={ask.isPending} onClick={() => { ask.mutate(undefined); }}>交给幕后</Button>}>
      <Field label="要准备什么" hint="幕后读完资料后更新简报，只给你参考，不会改动牌桌。">
        <TextArea autoFocus value={instruction} onChange={setInstruction} rows={4} maxLength={2000} placeholder="例如：玩家绕开了码头，替我铺好去磨坊的路" />
      </Field>
      {ask.error ? <Banner tone="danger">{errorText(ask.error)}</Banner> : null}
    </Dialog>
  );
}

/** The one GM voice the table and its backstage share; the owner, from any seat, or the GM may tune it. */
export function GmPersonaSection({ game, editable }: { game: GameDetail; editable: boolean }) {
  const client = useClient();
  const qc = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const persona = game.gm_persona?.trim() ?? "";

  const save = useAction(() => client.PUT<GameDetail>(`/games/${game.id}/gm-persona`, { body: { persona: (draft ?? "").trim() } }), {
    onSuccess: (detail) => { qc.setQueryData(qk.game(game.id), detail); setDraft(null); },
    onError: () => true,
  });

  return (
    <PanelSection
      title="GM 风格"
      actions={editable && draft === null ? <Button variant="ghost" size="sm" onClick={() => { setDraft(persona); }}>调整风格</Button> : undefined}
    >
      {draft === null ? (
        persona ? (
          <div className="fs-note-card"><MarkdownText text={persona} /></div>
        ) : (
          <p className="fs-field__hint">沿用默认的主持风格。</p>
        )
      ) : (
        <>
          <TextArea aria-label="GM 风格" value={draft} onChange={setDraft} rows={5} maxLength={GM_PERSONA_MAX_LENGTH} placeholder={GM_PERSONA_PLACEHOLDER} />
          <ActionRow align="end">
            <Button size="sm" onClick={() => { setDraft(null); }}>取消</Button>
            <Button size="sm" variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存风格</Button>
          </ActionRow>
          {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
        </>
      )}
    </PanelSection>
  );
}

/** The backstage brief: written only by the Director, read here; a human GM may ask it to prepare. */
export function DirectorBriefSection({ game, onAsk }: { game: GameDetail; onAsk?: () => void }) {
  const brief = game.gm?.director_brief.trim() ?? "";

  return (
    <PanelSection
      title="幕后简报"
      meta={game.working_phase === "preparing" ? "正在更新…" : undefined}
      actions={onAsk ? <Button variant="ghost" size="sm" onClick={onAsk}>请幕后准备</Button> : undefined}
    >
      {brief ? (
        <div className="fs-note-card"><MarkdownText text={brief} /></div>
      ) : (
        <EmptyState tone="quiet" icon="quill" title="幕后还在读模组，简报稍后送到。" />
      )}
    </PanelSection>
  );
}

/** Shared table state, then the live attributes of unseated documents that changed at this table. */
export function TableStates({ game }: { game: GameDetail }) {
  const shared = game.gm?.game_state ?? [];
  const documents = game.gm?.documents ?? [];

  return (
    <>
      {shared.length > 0 || documents.length === 0 ? <StateList items={shared} /> : null}
      {documents.length > 0 ? (
        <div className="fs-panel-stack">
          {documents.map((doc) => (
            <div key={doc.doc_key} className="fs-sheet__section">
              <h4>{doc.name}</h4>
              <StateList items={doc.state} />
            </div>
          ))}
        </div>
      ) : null}
    </>
  );
}

/** GM controls for pacing, scenes, notes, the backstage brief, seats and state. */
export function GmPanel({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const [dialog, setDialog] = useState<SeatDialog | null>(null);
  const [gameState, setGameState] = useState(false);
  const [publicClue, setPublicClue] = useState(false);
  const [asking, setAsking] = useState(false);
  const live = game.status === "active" && game.me?.role === "gm";
  const client = useClient();

  const gm = game.seats.find((seat) => seat.role === "gm");

  const takeover = useAction(() => client.PUT(`/games/${game.id}/seats/${gm?.id ?? ""}/occupant`, { body: { occupant: "me" } }), {
    invalidate: [qk.game(game.id)],
  });

  const pace = useGameAction<GamePace>(game.id, "pace", (value) => ({ pace: value }));
  const end = useGameAction<undefined>(game.id, "end", () => ({}), { successText: "这一局结束了" });
  const others = seats.filter((seat) => seat.role !== "gm");
  const close = () => { setDialog(null); };

  // SAFETY: Object.keys enumerates exactly the keys of the exhaustive `paceLabels: Readonly<Record<GamePace, string>>` contract from @fireside/domain.
  return (
    <div className="fs-panel-stack">
      {game.status === "active" && game.my_seat_id === null && gm ? (
        <Button variant="primary" loading={takeover.isPending} onClick={() => { takeover.mutate(); }}>接管 GM 座位</Button>
      ) : null}

      {live ? (
        <PanelSection title="发言节奏">
          <Segmented
            block
            aria-label="发言节奏"
            value={game.pace}
            options={(Object.keys(paceLabels) as GamePace[]).map((value) => ({ value, label: paceLabels[value] }))}
            onChange={(value) => { pace.mutate(value); }}
          />
          {pace.error ? <Banner tone="danger">{errorText(pace.error)}</Banner> : null}
        </PanelSection>
      ) : null}

      {live ? <GmTools game={game} /> : null}

      {live ? (
        <PanelSection title="场景与在场人物">
          <Collapsible summary={game.scene_title ? `切换场景 · ${game.scene_title}` : "切换场景"}>
            <SceneForm key={`${game.scene_title}:${game.scene_time}:${game.scene_place ?? ""}:${game.scene_image ?? ""}`} game={game} />
          </Collapsible>
        </PanelSection>
      ) : null}

      <PanelSection
        title="座位"
        meta={others.length}
        actions={live ? <Button variant="ghost" size="sm" onClick={() => { setPublicClue(true); }}>公开线索</Button> : undefined}
      >
        <SeatList>
          {others.map((seat) => <GmSeatRow key={seat.seat_id} game={game} seat={seat} onOpen={setDialog} />)}
        </SeatList>
      </PanelSection>

      <DirectorBriefSection game={game} onAsk={live ? () => { setAsking(true); } : undefined} />

      <GmPersonaSection game={game} editable={live} />

      <PanelSection
        title="本局状态"
        actions={live ? <Button variant="ghost" size="sm" onClick={() => { setGameState(true); }}>添加状态</Button> : undefined}
      >
        <TableStates game={game} />
      </PanelSection>

      {live ? (
        <PanelSection>
          <ActionRow>
            <ConfirmButton variant="danger" size="sm" confirmation="结束后这一局只能回看，不能再继续。" confirmedLabel="结束这一局" onConfirm={() => { end.mutate(undefined); }}>
              结束这一局
            </ConfirmButton>
          </ActionRow>
          {end.error ? <Banner tone="danger">{errorText(end.error)}</Banner> : null}
        </PanelSection>
      ) : null}

      {dialog?.kind === "reveal" ? <RevealDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {dialog?.kind === "roll" ? <RollDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {dialog?.kind === "state" ? <StateDialog game={game} seat={dialog.seat} onClose={close} /> : null}
      {dialog?.kind === "view" ? (
        <Dialog open onClose={close} title={dialog.seat.name}>
          <div className="fs-panel-stack">
            <SeatCardView seat={dialog.seat} seatColor={seatColorOf(game.seats, dialog.seat.seat_id)} image={tableImageOf(game.images, dialog.seat.entity_id)} />
            <PanelSection title="GM 透露">
              <KnowledgePanel game={game} seatId={dialog.seat.seat_id} />
            </PanelSection>
            <NotePanel game={game} seat={dialog.seat} />
          </div>
        </Dialog>
      ) : null}
      {gameState ? <StateDialog game={game} seat={null} onClose={() => { setGameState(false); }} /> : null}
      {publicClue ? <RevealDialog game={game} seat={null} onClose={() => { setPublicClue(false); }} /> : null}
      {asking ? <DirectorRequestDialog game={game} onClose={() => { setAsking(false); }} /> : null}
    </div>
  );
}
