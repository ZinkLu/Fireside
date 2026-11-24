// glossary-exception: Seat assignments include model configuration.
import type { GameDetail, Lobby as LobbyData, LobbySeat, SeatOccupant } from "@fireside/api-client";
import { chooseOccupant, defaultSeatChoices, occupantLabels, seatPlans, seatRoleLabels, type SeatChoice } from "@fireside/domain";
import { Banner, Button, MotionCard, MotionReveal, Segmented, SurfaceTray, Tag, TextInput, ThemeScope } from "@fireside/ui";
import { useState, type CSSProperties, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useLobby } from "../entities/play";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { SeatAvatar } from "../features/table/CastList";
import "../shared/play.css";

const OCCUPANTS: readonly SeatOccupant[] = ["ai", "me", "open"];
const GM_OCCUPANTS: readonly SeatOccupant[] = ["ai", "me"];
const occupantOptions = (values: readonly SeatOccupant[]) => values.map((value) => ({ value, label: occupantLabels[value], you: value === "me" }));

/** Show the character, goal, controller and invitation status for each seat. */
function SeatCard({ no, name, label, summary, model, onModel, avatarRef, role, occupant, values, onChange }: {
  no: number; name: string; label: string; summary?: string; model: string; onModel: (value: string) => void; avatarRef: string | null; role: LobbySeat["role"];
  occupant: SeatOccupant; values: readonly SeatOccupant[]; onChange: (occupant: SeatOccupant) => void;
}) {
  const about = [label, summary].filter(Boolean).join(" · ");
  return <li className={`fs-seatcard fs-motion-card${occupant === "me" ? " is-you is-ember" : ""}`} style={no ? { "--seat": `var(--seat-${String(no)})` } as CSSProperties : undefined}>
    <SeatAvatar seat={{ name, avatar_ref: avatarRef, role }} size="lg" />
    <div className="fs-seatcard__who"><b>{name}{occupant === "me" ? <Tag tone="you">你</Tag> : null}</b>{about ? <small>{about}</small> : null}</div>
    {occupant === "ai" && <TextInput aria-label={`${name}的模型`} value={model} onChange={onModel} placeholder="默认模型" />}
    <Segmented aria-label={`${name}由谁来`} value={occupant} options={occupantOptions(values)} onChange={onChange} />
    {occupant === "open" ? <div className="fs-seatcard__state"><span className="fs-status is-wait"><i />开局后在「座位」里发邀请链接</span></div> : null}
  </li>;
}

function Check({ tone = "ok", children }: { tone?: "ok" | "warn" | "block"; children: ReactNode }) {
  return <li className={tone === "ok" ? undefined : `is-${tone}`}><Icon name={tone === "ok" ? "check" : "alert"} size={16} /><span>{children}</span></li>;
}

function Lobby({ versionId, lobby }: { versionId: string; lobby: LobbyData }) {
  const { title: moduleTitle, seats, seed, version } = lobby;
  const client = useClient();
  const nav = useNavigate();
  const [title, setTitle] = useState(moduleTitle);
  const [choices, setChoices] = useState<SeatChoice[]>(() => defaultSeatChoices(seats));
  const [models, setModels] = useState<Partial<Record<string, string>>>({});
  const [clientKey] = useState(() => crypto.randomUUID());
  const start = useAction(() => client.POST<GameDetail>(`/module-versions/${versionId}/games`, { body: { title: title.trim(), client_key: clientKey, seats: seatPlans(choices).map(s => ({...s, model_id:s.occupant === "ai" ? models[s.entity_id ?? "gm"]?.trim() ?? null : null})) } }), {
    invalidate: [qk.playLibrary()], onSuccess: (game) => { void nav(`/play/${game.id}`); }, onError: () => true,
  });
  const occupantOf = (entityId: string | null) => choices.find((choice) => choice.entity_id === entityId)?.occupant ?? "ai";
  const choose = (entityId: string | null, occupant: SeatOccupant) => { setChoices((current) => chooseOccupant(current, entityId, occupant)); };
  const players = seats.filter((seat) => seat.role === "player");
  const npcs = seats.filter((seat) => seat.role === "npc");
  const mine = choices.find((choice) => choice.occupant === "me");
  const mineName = mine ? mine.entity_id === null ? "GM" : seats.find((seat) => seat.entity_id === mine.entity_id)?.name ?? "" : null;
  const openSeats = choices.filter((choice) => choice.occupant === "open").length;
  const intro = seed.trim();
  const { theme } = useModuleTheme([version.module_id, versionId]);
  const card = (seat: LobbySeat, no: number) => <SeatCard key={seat.entity_id} no={no} name={seat.name} label={seatRoleLabels[seat.role]} summary={seat.summary} model={models[seat.entity_id] ?? ""} onModel={model => { setModels(prev => ({...prev, [seat.entity_id]:model})); }} avatarRef={seat.avatar_ref} role={seat.role} occupant={occupantOf(seat.entity_id)} values={OCCUPANTS} onChange={(occupant) => { choose(seat.entity_id, occupant); }} />;
  const summary = [`${String(players.length + 1)} 个`, mineName ? `你坐${mineName}` : "你还没选座位", openSeats ? `${String(openSeats)} 个留给朋友` : ""].filter(Boolean).join(" · ");
  return <ThemeScope theme={theme} className="fs-lobby-scope"><main className="fs-lobby">
    <MotionReveal variant="dramatic">
      <header className="fs-lobby__hero">
        <div className="fs-lobby__heroinner">
          <p className="fs-lobby__crumb">
            <Link to={APP_MODULES.play.to}>{APP_MODULES.play.label}</Link> / 开一局 · 版本 {version.number}
            <Tag tone="accent">{theme.name}</Tag>
          </p>
          <h1 className="fs-lobby__title">{moduleTitle}</h1>
          {intro ? <p className="fs-lobby__sub">{intro}</p> : null}
        </div>
      </header>
    </MotionReveal>
    <div className="fs-lobby__wrap">
      <MotionReveal variant="rise" delayIndex={1} className="fs-lobby__main">
        <section>
          <h2 className="fs-lobby__h">座位<small>{summary}</small></h2>
          <SurfaceTray density="compact">
            <ul className="fs-party fs-party--tray" aria-label="座位">
              <SeatCard no={0} name="GM" label="讲述与裁定" model={models.gm ?? ""} onModel={model => { setModels(prev => ({...prev, gm:model})); }} avatarRef={null} role="gm" occupant={occupantOf(null)} values={GM_OCCUPANTS} onChange={(occupant) => { choose(null, occupant); }} />
              {players.map((seat, index) => card(seat, index + 1))}
            </ul>
          </SurfaceTray>
        </section>
        {npcs.length ? <section>
          <h2 className="fs-lobby__h">NPC</h2>
          <SurfaceTray density="compact">
            <ul className="fs-party fs-party--tray" aria-label="NPC 座位">{npcs.map((seat, index) => card(seat, players.length + index + 1))}</ul>
          </SurfaceTray>
        </section> : null}
        <section>
          <h2 className="fs-lobby__h">桌规</h2>
          <SurfaceTray density="compact">
            <MotionCard interactive={false} className="fs-rules fs-rules--card">
              <div className="fs-rules__row"><label htmlFor="lobby-name">这一局的名字</label><div><TextInput id="lobby-name" value={title} onChange={setTitle} maxLength={200} disabled={start.isPending} /></div></div>
            </MotionCard>
          </SurfaceTray>
        </section>
      </MotionReveal>
      <MotionReveal variant="rise" delayIndex={2}>
        <SurfaceTray className="fs-lobby__side-tray">
          <aside className="fs-lobby__side fs-lobby__side--card" aria-label="开局前">
            <h2 className="fs-lobby__h fs-lobby__h--flush">开局前</h2>
            <ul className="fs-checklist">
              {mineName ? <Check>你坐{mineName}</Check> : <Check tone="warn">你没有坐下，会以房主身份旁观这一局。</Check>}
              {openSeats ? <Check tone="warn">{openSeats} 个座位留给朋友，开局后在「座位」里发邀请链接。</Check> : null}
              {!title.trim() ? <Check tone="block">给这一局起个名字。</Check> : null}
            </ul>
            {start.error ? <Banner tone="danger">{errorText(start.error)}</Banner> : null}
            <Button variant="primary" size="lg" className="fs-btn--block" disabled={!title.trim()} loading={start.isPending} onClick={() => { start.mutate(); }}>开始这一局</Button>
            <Link className="fs-btn fs-btn--ghost fs-btn--sm fs-lobby__back" to={APP_MODULES.play.to}>换一个模组</Link>
          </aside>
        </SurfaceTray>
      </MotionReveal>
    </div>
  </main></ThemeScope>;
}

export function LobbyPage() {
  const { versionId = "" } = useParams();
  const lobby = useLobby(versionId);
  return <QueryState q={lobby}>{(value) => <Lobby versionId={versionId} lobby={value} />}</QueryState>;
}
