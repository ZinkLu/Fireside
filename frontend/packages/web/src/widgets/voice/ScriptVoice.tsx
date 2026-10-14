// 稿纸配音（19-media.md §4.9）：每条旁白 / 台词 / 动作旁的播放与配音按钮、幕级连播与批量配音、正在播放的提示条。
// 一张稿纸一个播放器：同一时刻只放一句，连播时自动接下一句并高亮当前句。
import type { ScreenView, VoiceEnqueueResult, VoiceLine, VoiceMode, VoiceQuote } from "@fireside/api-client";
import { playbackQueue, voiceLineAction, voiceSummary } from "@fireside/domain";
import { Banner, Button, Dialog, RadioGroup, Toggle, useAudioQueue, type AudioQueueItem } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { useChannel, useChannelSettings } from "../../entities/channel";
import { useMoney } from "../../entities/money";
import { useVoiceLines, voiceKeys } from "../../entities/voice";
import { useClient } from "../../shared/api/client";
import { mediaCache } from "../../shared/api/mediaCache";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { useChannelScope } from "../../shared/view/channelScope";
import { ScriptVoiceContext, useScriptVoice, type ScriptVoice } from "./scriptVoiceContext";
import "./voice.css";


/** 为整张稿纸取配音状态并提供唯一的播放器；``speakerOf`` 给提示条显示是谁在说。 */
export function ScriptVoiceProvider({ screen, speakerOf, children }: { screen: ScreenView; speakerOf: (eventId: string) => string; children: ReactNode }) {
  const { channelId, viewMode } = useChannelScope();
  const c = useClient();
  const isAuthor = viewMode.kind === "author";
  const actIds = useMemo(() => screen.acts.map((block) => block.act.id), [screen.acts]);
  const lastEvent = screen.acts.at(-1)?.events.at(-1)?.id ?? "";
  const revision = `${String(screen.acts.reduce((sum, block) => sum + block.events.length, 0))}:${lastEvent}`;
  const linesQuery = useVoiceLines(channelId, actIds, revision);
  const lines = useMemo(() => new Map((linesQuery.data ?? []).map((line) => [line.event_id, line])), [linesQuery.data]);
  const byAct = useMemo(() => {
    const out = new Map<string, VoiceLine[]>();
    for (const line of linesQuery.data ?? []) out.set(line.act_id, [...(out.get(line.act_id) ?? []), line]);
    return out;
  }, [linesQuery.data]);
  const queue = useAudioQueue();
  const enqueue = useAction(
    (vars: { eventIds?: string[]; actIds?: string[]; mode: VoiceMode }) => c.POST<VoiceEnqueueResult>(`/channels/${channelId}/voice-lines`, { body: { event_ids: vars.eventIds ?? [], act_ids: vars.actIds ?? [], mode: vars.mode } }),
    { invalidate: [voiceKeys.lines(channelId)], successText: (res) => res.queued.length ? `已开始配音，共 ${String(res.queued.length)} 句` : "没有需要配音的内容" },
  );
  const value = useMemo<ScriptVoice>(() => {
    const source = (eventId: string): AudioQueueItem => ({
      id: eventId,
      load: async () => {
        const path = `/channels/${channelId}/voice-lines/${eventId}/audio`;
        const rev = lines.get(eventId)?.asset_id ?? "";
        if (!c.options.token) return { src: c.url(path, { v: rev }) };
        const lease = mediaCache.acquire(JSON.stringify([c.options.baseUrl, c.options.token, c.options.asSeat, path, rev]), (signal) => c.blob(path, { signal }));
        return { src: await lease.promise, release: lease.release };
      },
    });
    return {
      isAuthor,
      lines,
      byAct,
      queue,
      playLines: (eventIds) => { queue.play(eventIds.map(source)); },
      voice: (target, mode) => { enqueue.mutate({ ...target, mode }); },
      voicing: enqueue.isPending,
      speakerOf,
    };
  }, [isAuthor, lines, byAct, queue, enqueue, channelId, c, speakerOf]);
  return <ScriptVoiceContext value={value}>{children}<NowPlaying /></ScriptVoiceContext>;
}

function NowPlaying() {
  const voice = useScriptVoice();
  if (!voice) return null;
  const { queue } = voice;
  if (queue.error) return <div className="voice-now-playing" role="alert"><span>{queue.error}</span><Button className="button-ghost" onClick={queue.stop}>知道了</Button></div>;
  if (!queue.currentId) return null;
  return <div className="voice-now-playing" role="status" aria-live="polite">
    <Icon name="voice" size={16} />
    <span>{queue.loading ? "正在载入" : "正在播放"} · {voice.speakerOf(queue.currentId)}</span>
    <Button className="button-ghost" onClick={queue.stop}><Icon name="stop" size={14} />停止</Button>
  </div>;
}

const ACTION_LABEL = { voice: "配音", revoice: "重配", retry: "重试配音" } as const;

/** 一句话旁的配音控件：有配音就能播放；作者还能配音 / 重配 / 重试。没有配音条目（不配音的记录或看不见）时不渲染。 */
export function VoiceLineControl({ eventId }: { eventId: string }) {
  const voice = useScriptVoice();
  const ref = useRef<HTMLSpanElement>(null);
  const line = voice?.lines.get(eventId);
  const current = voice?.queue.currentId === eventId;
  useEffect(() => {
    if (current) ref.current?.closest(".script-event")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [current]);
  if (!voice || !line) return null;
  const action = voiceLineAction(line);
  const label = voice.speakerOf(eventId);
  return <span ref={ref} className="voice-line-control" data-state={current ? "playing" : action ?? "ready"}>
    {line.has_audio ? <Button className="button-ghost voice-line-play" aria-pressed={current} aria-label={current ? `停止播放${label}这句` : `播放${label}这句`} onClick={() => { if (current) voice.queue.stop(); else voice.playLines([eventId]); }}>
      <Icon name={current ? "stop" : "play"} size={13} />{line.duration_ms ? <small>{(line.duration_ms / 1000).toFixed(1)}″</small> : null}
    </Button> : null}
    {voice.isAuthor && action === "busy" ? <small className="voice-line-busy" role="status">{line.status === "running" ? "配音中…" : "排队中…"}</small> : null}
    {voice.isAuthor && action && action !== "busy" ? <Button className="button-ghost voice-line-action" disabled={voice.voicing} title={action === "retry" ? line.error?.message ?? "上次配音没有完成" : action === "revoice" ? "声线改过了，这句还是旧的声音" : "按字数计费"} onClick={() => { voice.voice({ eventIds: [eventId] }, "all"); }}>
      {action === "revoice" ? <span className="voice-line-stale" aria-hidden="true" /> : null}{ACTION_LABEL[action]}
    </Button> : null}
  </span>;
}

/** 幕标题旁：连播本幕；作者另有"配音…"打开批量配音。 */
export function ActVoiceActions({ actId, eventIds, playOnly = false }: { actId: string; eventIds: readonly string[]; playOnly?: boolean }) {
  const voice = useScriptVoice();
  const [open, setOpen] = useState(false);
  if (!voice) return null;
  const lines = voice.byAct.get(actId) ?? [];
  if (!lines.length) return null;
  const summary = voiceSummary(lines);
  const order = playbackQueue(eventIds, voice.lines);
  const playingHere = voice.queue.currentId !== null && order.includes(voice.queue.currentId);
  return <>
    {summary.voiced ? <Button className="button-ghost voice-act-button" aria-pressed={playingHere} aria-label={playingHere ? "停止连播" : "连播本幕"} onClick={() => { if (playingHere) voice.queue.stop(); else voice.playLines(order); }}>
      <Icon name={playingHere ? "stop" : "play"} size={14} /><span className="voice-act-text">{playingHere ? "停止连播" : "连播本幕"}</span>
    </Button> : null}
    {voice.isAuthor && !playOnly ? <Button className="button-ghost voice-act-button" aria-label={`配音 ${String(summary.voiced)}/${String(summary.total)}${summary.active ? " · 进行中" : ""}`} onClick={() => { setOpen(true); }}>
      <Icon name="voice" size={15} /><span className="voice-act-text">配音 {summary.voiced}/{summary.total}{summary.active ? " · 进行中" : ""}</span>
    </Button> : null}
    {open ? <ActVoiceDialog actId={actId} onClose={() => { setOpen(false); }} /> : null}
  </>;
}

const MODES: { value: VoiceMode; label: string }[] = [
  { value: "missing", label: "只配还没有配音的" },
  { value: "stale", label: "补齐，并重配声线改过的" },
  { value: "all", label: "全部重新配音" },
];

export function ActVoiceDialog({ actId, onClose }: { actId: string; onClose: () => void }) {
  const voice = useScriptVoice();
  const { channelId } = useChannelScope();
  const c = useClient();
  const { money } = useMoney();
  const channel = useChannel(channelId).data;
  const settings = useChannelSettings(channelId);
  const [mode, setMode] = useState<VoiceMode>("stale");
  const quote = useQuery({
    queryKey: [...voiceKeys.lines(channelId), "quote", actId, mode],
    queryFn: () => c.POST<VoiceQuote>(`/channels/${channelId}/voice-lines`, { body: { act_ids: [actId], mode, dry_run: true } }),
  });
  const cancel = useAction(() => c.POST<{ cancelled: number }>(`/channels/${channelId}/voice-lines/cancel`), {
    invalidate: [voiceKeys.lines(channelId)], successText: (res) => `已撤下 ${String(res.cancelled)} 句排队中的配音`,
  });
  const auto = useAction((next: boolean) => c.PUT(`/channels/${channelId}/settings`, { body: { ...settings.data, voice: { auto: next } } }), {
    invalidate: [qk.channelSettings(channelId), qk.channel(channelId)], successText: (res) => (res as { voice?: { auto?: boolean } }).voice?.auto ? "之后的新内容会自动配音" : "已关闭自动配音",
  });
  if (!voice) return null;
  const summary = voiceSummary(voice.byAct.get(actId) ?? []);
  const q = quote.data;
  const cost = q ? q.cost_unknown ? "价格未知" : `约 ${money(q.total_usd_micros)}` : undefined;
  return <Dialog open onClose={onClose} title="为本幕配音" footer={<div className="toolbar">
    {summary.active ? <Button loading={cancel.isPending} onClick={() => { cancel.mutate(); }}>撤下排队中的</Button> : null}
    <Button className="button-primary" disabled={!q?.lines} cost={cost} loading={voice.voicing} onClick={() => { voice.voice({ actIds: [actId] }, mode); onClose(); }}>{q?.lines ? `开始配音（${String(q.lines)} 句）` : "没有需要配音的"}</Button>
  </div>}>
    <div className="voice-act-summary">
      <p>本幕有 {summary.total} 句会配音：旁白与动作由旁白声线念，台词由说话的人念；内心独白、幕前指令与桌外不配音。</p>
      <ul>
        <li>已配音 {summary.voiced} 句</li>
        <li>还没配音 {summary.missing} 句</li>
        {summary.stale ? <li>声线改过、还是旧声音 {summary.stale} 句</li> : null}
        {summary.active ? <li>正在配音 {summary.active} 句</li> : null}
        {summary.failed ? <li>上次没有完成 {summary.failed} 句</li> : null}
      </ul>
    </div>
    <RadioGroup aria-label="配音范围" value={mode} options={MODES} onChange={setMode} />
    <p className="world-muted" role="status">{quote.isFetching && !q ? "正在估算花费…" : q ? `${String(q.lines)} 句，共 ${String(q.characters)} 字，${cost ?? ""}。按字数计费。` : null}</p>
    {quote.isError ? <Banner tone="danger">{errorText(quote.error)}</Banner> : null}
    {settings.data ? <Toggle checked={settings.data.voice?.auto ?? false} disabled={auto.isPending} onChange={(next) => { auto.mutate(next); }} label="新内容自动配音" description="之后落到稿纸上的旁白、台词与动作会自动配音，按字数计费。" /> : null}
    {channel ? <p><Link to={`/worlds/${channel.world_id}?tab=voices`}>调整旁白与人物的声线</Link></p> : null}
  </Dialog>;
}
