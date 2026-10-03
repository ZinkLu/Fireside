import { useRef, useState } from "react";
import { RangeInput } from "./RangeInput";
import "../styles/controls.css";

export interface AudioPlayerProps {
  src: string;
  label: string;
  preload?: "none" | "metadata";
  onError?: () => void;
}

function audioTime(value: number): string {
  const seconds = Math.max(0, Math.floor(value));
  return `${String(Math.floor(seconds / 60))}:${String(seconds % 60).padStart(2, "0")}`;
}

function Player({ src, label, preload = "metadata", onError }: AudioPlayerProps) {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const syncDuration = () => { const seconds = audio.current?.duration; setDuration(seconds !== undefined && Number.isFinite(seconds) ? seconds : 0); };
  return <div className="fs-audio-player" role="group" aria-label={label}>
    <audio ref={audio} hidden src={src} preload={preload} onLoadedMetadata={syncDuration} onDurationChange={syncDuration} onTimeUpdate={() => { setTime(audio.current?.currentTime ?? 0); }} onPlay={() => { setPlaying(true); setError(false); }} onPause={() => { setPlaying(false); }} onEnded={() => { setPlaying(false); }} onWaiting={() => { setWaiting(true); }} onCanPlay={() => { setWaiting(false); }} onError={() => { setError(true); setPlaying(false); setWaiting(false); onError?.(); }} onVolumeChange={() => { if (audio.current) { setVolume(audio.current.volume); setMuted(audio.current.muted); } }} />
    <button type="button" className="fs-audio-play" aria-label={`${playing ? "暂停" : "播放"}${label}`} onClick={() => {
      const element = audio.current;
      if (!element) return;
      if (playing) element.pause();
      else { setError(false); void element.play().catch(() => { setError(true); setPlaying(false); setWaiting(false); }); }
    }}><svg viewBox="0 0 20 20" width="18" height="18" fill="currentColor" aria-hidden="true">{playing ? <path d="M5 4h3v12H5zm7 0h3v12h-3z" /> : <path d="m6 3 11 7-11 7z" />}</svg></button>
    <div className="fs-audio-progress"><div className="fs-audio-meta"><span>{label}</span><span>{audioTime(time)} / {duration ? audioTime(duration) : "—:—"}</span></div><RangeInput aria-label={`${label}播放进度`} aria-valuetext={`${audioTime(time)}，总时长 ${audioTime(duration)}`} min={0} max={duration || 1} step={0.1} value={time} disabled={!duration} onChange={(next) => { if (audio.current) { audio.current.currentTime = next; setTime(next); } }} /></div>
    <div className="fs-audio-volume"><button type="button" aria-label={muted ? `取消静音${label}` : `静音${label}`} aria-pressed={muted} onClick={() => { if (audio.current) audio.current.muted = !muted; }}><svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 7h3l4-4v14l-4-4H3z" />{muted || volume === 0 ? <path d="m13 7 5 6m0-6-5 6" /> : <path d="M13 7a5 5 0 0 1 0 6m2-9a9 9 0 0 1 0 12" />}</svg></button><RangeInput aria-label={`${label}音量`} aria-valuetext={`${String(Math.round((muted ? 0 : volume) * 100))}%`} min={0} max={1} step={0.05} value={muted ? 0 : volume} onChange={(next) => { if (audio.current) { audio.current.volume = next; audio.current.muted = false; } }} /></div>
    {error ? <span className="fs-audio-status" role="alert">暂时无法播放，请重试。</span> : waiting ? <span className="fs-audio-status" role="status">正在缓冲…</span> : null}
  </div>;
}

/** Reset playback state when the source changes; unmounting also stops playback. */
export function AudioPlayer(props: AudioPlayerProps) {
  return <Player key={props.src} {...props} />;
}
