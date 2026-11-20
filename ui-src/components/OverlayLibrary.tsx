import {useEffect, useRef, useState, type CSSProperties, type PointerEvent, type SyntheticEvent} from 'react';
import {api} from '../lib/api';
import {formatDuration, relativeTime} from '../lib/format';
import {playbackUrl} from '../lib/playback';
import {clipTitle, type Clip} from '../lib/types';
import {t} from '../lib/i18n';
import {ButtonGlyph, ControllerGlyph, type PadLayout} from './ControllerGlyph';
import {ReplayIcon, SkipIcon, type InputKind} from './LiveReplay';
import '../styles/overlay-library.css';

/** Event the overlay shell sends to this tab. `preventDefault()` on it means "handled, do not close the overlay". */
export const LIBRARY_EVENT = 'gloaming-library';

function Key({input, layout, button, keys}: {input: InputKind; layout: PadLayout; button: string; keys: string}) {
  return input === 'pad' ? <ButtonGlyph button={button} layout={layout}/> : <kbd className="hud-key">{keys}</kbd>;
}

/** Saved clips inside the replay overlay. Grid, then player. Driven by mouse, keyboard or pad. */
export function OverlayLibrary({input, layout, onExit, fullscreen = false, onToggleFullscreen}: {input: InputKind; layout: PadLayout; onExit: () => void; fullscreen?: boolean; onToggleFullscreen?: () => void}) {
  const [clips, setClips] = useState<Clip[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState<Clip | null>(null);
  const [muted, setMuted] = useState(false);
  const [paused, setPaused] = useState(true);
  const [position, setPosition] = useState(0);
  const [total, setTotal] = useState(0);
  const [hover, setHover] = useState<{pct: number; text: string}>();
  const scrubbing = useRef(false);
  const started = useRef('');
  const touched = useRef(false);
  const grid = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    let alive = true;
    api.clips()
      .then(list => {if (alive) setClips(list.filter(c => !c.unreadable).sort((a, b) => b.created_at.localeCompare(a.created_at)));})
      .catch(() => {if (alive) {setFailed(true); setClips([]);}});
    return () => {alive = false;};
  }, []);

  const columns = () => Math.max(1, (grid.current ? getComputedStyle(grid.current).gridTemplateColumns.split(' ').length : 1));
  const pointerNav = useRef(false);
  useEffect(() => {
    if (pointerNav.current) {pointerNav.current = false; return;}
    grid.current?.querySelector<HTMLElement>('[data-focused=true]')?.scrollIntoView({block: 'nearest'});
  }, [index, clips, playing]);

  // The first clip of a session can sit at 0:00 while the decoder warms up, looking started but frozen.
  // If nothing moved and the viewer has not touched play/pause, kick it once or twice.
  useEffect(() => {
    if (!playing) return;
    touched.current = false;
    const kick = () => {
      const el = video.current;
      if (!el || touched.current || el.currentTime > 0.05 || el.ended) return;
      if (el.paused) void el.play().catch(() => {});
      else {el.pause(); void el.play().catch(() => {});}
    };
    const timers = [setTimeout(kick, 900), setTimeout(kick, 2200)];
    return () => timers.forEach(clearTimeout);
  }, [playing?.slug]);

  // Reassigned every render so a fast second press never reads stale state.
  const handler = useRef<(event: Event) => void>(() => {});
  handler.current = (event: Event) => {
    const key = (event as CustomEvent<string>).detail;
    const list = clips ?? [];
    if (playing) {
      const el = video.current;
      if (key === 'BTN_EAST') {event.preventDefault(); setPlaying(null); return;}
      if (!el) return;
      if (key === 'BTN_SOUTH') {touched.current = true; if (el.paused) void el.play().catch(() => {}); else el.pause();}
      if (key === 'BTN_DPAD_LEFT') el.currentTime = Math.max(0, el.currentTime - 10);
      if (key === 'BTN_DPAD_RIGHT') el.currentTime = Math.min(el.duration || Infinity, el.currentTime + 10);
      if (key === 'BTN_TL') el.currentTime = Math.max(0, el.currentTime - 10);
      if (key === 'BTN_TR') el.currentTime = Math.min(el.duration || Infinity, el.currentTime + 10);
      if (key === 'BTN_TL2') el.currentTime = Math.max(0, el.currentTime - 30);
      if (key === 'BTN_TR2') el.currentTime = Math.min(el.duration || Infinity, el.currentTime + 30);
      if (key === 'BTN_THUMBL') setMuted(m => !m);
      if (key === 'BTN_DPAD_UP' || key === 'BTN_DPAD_DOWN') {
        const next = Math.max(0, Math.min(list.length - 1, index + (key === 'BTN_DPAD_UP' ? -1 : 1)));
        if (next !== index && list[next]) {setIndex(next); setPlaying(list[next]);}
      }
      return;
    }
    if (!list.length) return;
    const cols = columns();
    const move = (by: number) => setIndex(i => Math.max(0, Math.min(list.length - 1, i + by)));
    if (key === 'BTN_DPAD_LEFT') move(-1);
    if (key === 'BTN_DPAD_RIGHT') move(1);
    if (key === 'BTN_DPAD_UP') move(-cols);
    if (key === 'BTN_DPAD_DOWN') move(cols);
    if (key === 'BTN_TL' || key === 'BTN_TL2') move(-cols * 3);
    if (key === 'BTN_TR' || key === 'BTN_TR2') move(cols * 3);
    if (key === 'BTN_SELECT') setIndex(0);
    if (key === 'BTN_SOUTH' && list[index]) setPlaying(list[index]);
  };
  useEffect(() => {
    const forward = (event: Event) => handler.current(event);
    window.addEventListener(LIBRARY_EVENT, forward);
    return () => window.removeEventListener(LIBRARY_EVENT, forward);
  }, []);

  if (clips === null) return <div className="ol-page"><p className="ol-empty">{t('ui.loading')}</p></div>;

  if (playing) {
    const cursor = total > 0 ? Math.min(100, position / total * 100) : 0;
    const seekTo = (event: PointerEvent<HTMLDivElement>) => {
      const rect = event.currentTarget.getBoundingClientRect();
      const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)));
      return {fraction, time: fraction * total};
    };
    const scrub = (time: number) => {const el = video.current; if (el) {el.currentTime = time; setPosition(time);}};
    // A pad press is not a user gesture, so autoplay can be refused: start explicitly, and fall back to muted.
    const startPlayback = (e: SyntheticEvent<HTMLVideoElement>) => {
      const el = e.currentTarget;
      if (!el.paused || started.current === playing.slug) return;
      started.current = playing.slug;
      el.play().catch(() => {el.muted = true; setMuted(true); void el.play().catch(() => {});});
    };
    const togglePlay = () => {const el = video.current; if (!el) return; touched.current = true; if (el.paused) void el.play().catch(() => {}); else el.pause();};
    const ticks = total > 0 ? [0.25, 0.5, 0.75].map(f => f * total) : [];
    const key = (pad: 'south' | 'east' | 'dpad-up', keys: string) => input === 'pad' ? <ControllerGlyph name={pad} layout={layout}/> : <kbd>{keys}</kbd>;
    return <section className="replay-studio studio-player replay-lens" aria-label={t('ui.savedClips')}>
      <div className="replay-workspace"><div className="replay-monitor">
        <div className="replay-stage" data-controller="true">
          <video key={playing.slug} ref={video} className="live-replay-video" src={playbackUrl(playing)} autoPlay playsInline muted={muted}
            onClick={togglePlay} onPlay={() => setPaused(false)} onPause={() => setPaused(true)}
            onLoadedMetadata={e => setTotal(e.currentTarget.duration || 0)} onCanPlay={startPlayback} onDurationChange={e => setTotal(e.currentTarget.duration || 0)}
            onTimeUpdate={e => {if (!scrubbing.current) setPosition(e.currentTarget.currentTime);}}
            onVolumeChange={e => setMuted(e.currentTarget.muted)}/>
          <div className="replay-video-badge">{clipTitle(playing)}</div>
          <div className="controller-hud" data-input={input}>
            <div className="controller-top">
              <div className="controller-tools">
                <button type="button" className="replay-tool-shortcut" onMouseDown={e => e.preventDefault()} aria-label={muted ? t('ui.unmute') : t('ui.mute')} aria-pressed={muted} aria-keyshortcuts="M" title={`${muted ? t('ui.unmute') : t('ui.mute')} (${input === 'pad' ? t('ui.lrL3') : 'M'})`} onClick={() => setMuted(m => !m)}><ReplayIcon name={muted ? 'mute' : 'sound'}/><span className="replay-tool-key" aria-hidden="true">{input === 'pad' ? <ButtonGlyph button="BTN_THUMBL" layout={layout}/> : <kbd>M</kbd>}</span></button>
                <button type="button" className="replay-tool-shortcut" onMouseDown={e => e.preventDefault()} aria-label={fullscreen ? t('ui.exitFullscreen') : t('ui.fullscreen')} aria-pressed={fullscreen} aria-keyshortcuts="F" title={t('ui.lrToggleFullscreen', {key: input === 'pad' ? (layout === 'playstation' ? t('ui.options') : t('ui.menu')) : 'F'})} onClick={onToggleFullscreen}><ReplayIcon name="expand"/><span className="replay-tool-key" aria-hidden="true">{input === 'pad' ? <ButtonGlyph button="BTN_START" layout={layout}/> : <kbd>F</kbd>}</span></button>
                <button type="button" className="hud-close" aria-label={t('ui.close')} title={t('ui.closeEsc')} onClick={onExit}><svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
              </div>
            </div>
            <div className="controller-bottom">
              <div className="lab-context"><span>{formatDuration(position)} / {formatDuration(total)}</span><button type="button" onMouseDown={e => e.preventDefault()} onClick={() => setPlaying(null)}>‹ {t('ui.savedClips')}</button></div>
              <div className="controller-timeline" style={{'--cursor': `${cursor}%`} as CSSProperties}
                onPointerDown={e => {if (e.button !== 0 || !total) return; scrubbing.current = true; e.currentTarget.setPointerCapture(e.pointerId); scrub(seekTo(e).time);}}
                onPointerMove={e => {const {fraction, time} = seekTo(e); setHover({pct: fraction * 100, text: formatDuration(time)}); if (scrubbing.current) scrub(time);}}
                onPointerUp={() => {scrubbing.current = false;}} onPointerCancel={() => {scrubbing.current = false;}} onPointerLeave={() => setHover(undefined)}>
                {hover && total > 0 && <div className="controller-hover" style={{left: `${hover.pct}%`}}>{hover.text}</div>}
                <div className="controller-rail">
                  {ticks.map(tk => <span key={tk} className="controller-tick" style={{left: `${tk / total * 100}%`}}><em>{formatDuration(tk)}</em></span>)}
                  <div className="controller-thumb"/>
                </div>
              </div>
              <div className="lab-dock" aria-label={t('ui.replayControls')}>
                <button type="button" aria-label={t('ui.back10Seconds')} onMouseDown={e => e.preventDefault()} onClick={() => scrub(Math.max(0, position - 10))}><SkipIcon direction="back"/></button>
                <button type="button" className="lab-play" aria-label={paused ? t('ui.play') : t('ui.pause')} onMouseDown={e => e.preventDefault()} onClick={togglePlay}><ReplayIcon name={paused ? 'play' : 'pause'}/>{key('south', 'Space')}</button>
                <button type="button" aria-label={t('ui.forward10Seconds')} onMouseDown={e => e.preventDefault()} onClick={() => scrub(Math.min(total, position + 10))}><SkipIcon direction="forward"/></button>
                <span className="lab-divider"/>
                <button type="button" className="lab-trim" aria-label={t('ui.libraryPrevNext')} disabled={index <= 0} onMouseDown={e => e.preventDefault()} onClick={() => {const n = index - 1; if (clips[n]) {setIndex(n); setPlaying(clips[n]);}}}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7 5v14M19 5l-9 7 9 7z"/></svg><span>{index + 1} / {clips.length}</span>{key('dpad-up', '↑')}</button>
                <button type="button" className="lab-trim" aria-label={t('ui.libraryPrevNext')} disabled={index >= clips.length - 1} onMouseDown={e => e.preventDefault()} onClick={() => {const n = index + 1; if (clips[n]) {setIndex(n); setPlaying(clips[n]);}}}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M17 5v14M5 5l9 7-9 7z"/></svg>{input === 'pad' ? <ControllerGlyph name="dpad-down" layout={layout}/> : <kbd>↓</kbd>}</button>
              </div>
              <div className="lab-footnote">{input === 'pad'
                ? <><span className="lab-shortcut"><ControllerGlyph name="shoulders" layout={layout}/><span>±10s</span></span><span className="lab-shortcut"><ControllerGlyph name="triggers" layout={layout}/><span>±30s</span></span><span className="lab-shortcut"><ControllerGlyph name="dpad-h" layout={layout}/><span>±10s</span></span><span className="lab-shortcut"><ControllerGlyph name="east" layout={layout}/><span>{t('ui.back')}</span></span></>
                : <>
                  <span className="lab-seek-hints" aria-label={t('ui.seekShortcuts')}>
                    <span className="lab-seek-hint"><kbd aria-label={t('ui.leftArrow')}>←</kbd><span>{t('ui.back')}<strong>10s</strong></span></span>
                    <span className="lab-seek-hint"><kbd aria-label={t('ui.rightArrow')}>→</kbd><span>{t('ui.forward')}<strong>10s</strong></span></span>
                  </span>
                  <span className="lab-shortcut"><kbd>Shift</kbd><span>+ ← →</span><span>±30s</span></span>
                  <span className="lab-shortcut"><kbd>↑ ↓</kbd><span>{t('ui.libraryPrevNext')}</span></span>
                  <span className="lab-shortcut"><kbd>Esc</kbd><span>{t('ui.back')}</span></span>
                </>}</div>
            </div>
          </div>
        </div>
      </div></div>
    </section>;
  }

  return <div className="ol-page">
    <header className="ol-header"><span className="ol-count">{clips.length}</span><span className="ol-header-label">{t('ui.savedClips')}</span></header>
    {clips.length === 0
      ? <p className="ol-empty">{failed ? t('ui.libraryFailed') : t('ui.libraryEmpty')}</p>
      : <div ref={grid} className="ol-grid" role="listbox" aria-label={t('ui.savedClips')}>
        {clips.map((clip, i) =>
          <div key={clip.slug} role="option" aria-selected={i === index} data-focused={i === index || undefined} className="ol-card"
            onMouseEnter={() => {if (i !== index) {pointerNav.current = true; setIndex(i);}}} onClick={() => {setIndex(i); setPlaying(clip);}}>
            <div className="ol-thumb">
              <img src={clip.thumb_url} alt="" loading="lazy" draggable={false}/>
              {clip.duration != null && <span className="ol-duration">{formatDuration(clip.duration)}</span>}
              <span className="ol-play" aria-hidden="true"><ReplayIcon name="play"/></span>
              <div className="ol-meta"><strong>{clipTitle(clip)}</strong><span>{[clip.game, relativeTime(clip.created_at)].filter(Boolean).join(' · ')}</span></div>
            </div>
          </div>)}
      </div>}
    <div className="ol-footer">
      <span className="hud-hint">{input === 'pad' ? <ButtonGlyph button="BTN_DPAD_UP" layout={layout}/> : <kbd className="hud-key">← ↑ ↓ →</kbd>}<span>{t('ui.libraryMove')}</span></span>
      <span className="hud-hint"><Key input={input} layout={layout} button="BTN_SOUTH" keys="Enter"/><span>{t('ui.play')}</span></span>
      <span className="hud-hint"><Key input={input} layout={layout} button="BTN_TL" keys="J / L"/><span>{t('ui.libraryPage')}</span></span>
      <span className="hud-hint"><Key input={input} layout={layout} button="BTN_EAST" keys="Esc"/><span>{t('ui.backToGame')}</span></span>
    </div>
  </div>;
}
