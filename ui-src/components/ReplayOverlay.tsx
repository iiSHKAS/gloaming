import {useEffect, useRef, useState} from 'react';
import {LiveReplay, ReplayIcon, keyAction, type InputKind} from './LiveReplay';
import {OverlayLibrary, LIBRARY_EVENT} from './OverlayLibrary';
import {ButtonGlyph} from './ControllerGlyph';
import type {PadLayout} from './ControllerGlyph';
import '../styles/replay-overlay.css';
import '../styles/replay-lens.css';
import '../styles/overlay-library.css';
import {t} from '../lib/i18n';

/** Saved-clips tab: arrows move, Enter plays, the rest match the controller. */
const LIBRARY_KEY_ACTIONS: Record<string, string> = {
  ArrowLeft: 'BTN_DPAD_LEFT', ArrowRight: 'BTN_DPAD_RIGHT', ArrowUp: 'BTN_DPAD_UP', ArrowDown: 'BTN_DPAD_DOWN',
  ' ': 'BTN_SOUTH', Enter: 'BTN_SOUTH', k: 'BTN_SOUTH', j: 'BTN_TL', l: 'BTN_TR', m: 'BTN_THUMBL', f: 'BTN_START', Home: 'BTN_SELECT',
};
type Tab = 'live' | 'library';

/** One replay overlay for mouse, keyboard and controller. The picture fills the panel and the HUD adapts to whichever you used last. */
export function ReplayOverlay() {
  const [fullscreen,setFullscreen]=useState(false);
  const fullscreenRef=useRef(false);
  const page=useRef<HTMLElement>(null);
  const toggleFullscreen=()=>{
    const next=!fullscreenRef.current;
    fullscreenRef.current=next;
    setFullscreen(next);
    // The desktop host already covers the monitor, except on native GNOME.
    // Its bridge can resize that window without browser user-activation rules.
    const host=window as unknown as {webkit?:{messageHandlers?:{gloamingReplayFullscreen?:{postMessage:(message:string)=>void}}}};
    host.webkit?.messageHandlers?.gloamingReplayFullscreen?.postMessage(next?'enter':'exit');
  };
  const windowed=new URLSearchParams(location.search).get('windowed')==='1';
  const [compact,setCompact]=useState(false);
  useEffect(()=>{
    const measure=()=>setCompact(window.innerWidth*(windowed?1:.8)<760);
    measure();window.addEventListener('resize',measure);return()=>window.removeEventListener('resize',measure);
  },[windowed]);
  // Fullscreen: the HUD fades after a few idle seconds so it never sits on the picture.
  const [idle,setIdle]=useState(false);
  useEffect(()=>{
    let timer:ReturnType<typeof setTimeout>;
    const wake=()=>{setIdle(false);clearTimeout(timer);timer=setTimeout(()=>setIdle(true),3000);};
    wake();
    const events=['pointermove','pointerdown','keydown','gloaming-library','gloaming-controller'];
    events.forEach(e=>window.addEventListener(e,wake,true));
    return()=>{clearTimeout(timer);events.forEach(e=>window.removeEventListener(e,wake,true));};
  },[]);
  const [tab,setTabState]=useState<Tab>('live');
  const tabRef=useRef<Tab>('live');
  const setTab=(next:Tab)=>{tabRef.current=next;setTabState(next);};
  const toggleTab=()=>setTab(tabRef.current==='live'?'library':'live');
  /** Send a button to whichever tab is showing. R3 flips tabs, and Menu is fullscreen everywhere. */
  const route=(button:string)=>{
    if(button==='BTN_THUMBR'){toggleTab();return;}
    if(tabRef.current==='library'){
      if(button==='BTN_START'){toggleFullscreen();return;}
      window.dispatchEvent(new CustomEvent(LIBRARY_EVENT,{detail:button}));
      return;
    }
    window.dispatchEvent(new CustomEvent('gloaming-controller',{detail:button}));
  };
  const [layout,setLayout]=useState<PadLayout>('xbox');
  const [input,setInput]=useState<InputKind>(new URLSearchParams(location.search).get('controller')==='1'?'pad':'keyboard');
  const close = (reason = 'close') => {
    const host = window as unknown as {webkit?: {messageHandlers?: {gloamingOverlay?: {postMessage: (message: string) => void}}}};
    host.webkit?.messageHandlers?.gloamingOverlay?.postMessage(reason);
  };
  /** Back: leave fullscreen, then cancel trimming, then close. Same for Esc, B/○ and the on-screen chip. */
  const back=(reason:string)=>{
    if(fullscreenRef.current){toggleFullscreen();return;}
    if(document.fullscreenElement){void document.exitFullscreen();return;}
    const eventName=tabRef.current==='library'?LIBRARY_EVENT:'gloaming-controller';
    if(window.dispatchEvent(new CustomEvent(eventName,{detail:'BTN_EAST',cancelable:true})))close(reason);
  };
  useEffect(() => {
    document.documentElement.classList.add('replay-overlay-host');
    const key = (event: KeyboardEvent) => {
      if(event.metaKey||event.ctrlKey||event.altKey)return;
      setInput('keyboard');
      if((event.target as HTMLElement)?.closest('input:not([type=range]),select') || ((event.target as HTMLElement)?.closest('button') && [' ','Enter'].includes(event.key)))return;
      if(event.key==='Tab'){event.preventDefault();toggleTab();return;}
      if(event.key==='1'||event.key==='2'){event.preventDefault();setTab(event.key==='1'?'live':'library');return;}
      if(event.key === 'Escape' || event.key === 'Backspace') {
        event.preventDefault();
        back(`${event.key} key in page`);
        return;
      }
      const library=tabRef.current==='library';
      const button=library
        ?event.shiftKey&&(event.key==='ArrowLeft'||event.key==='ArrowRight')
        ?(event.key==='ArrowLeft'?'BTN_TL2':'BTN_TR2')
        :LIBRARY_KEY_ACTIONS[event.key.length===1?event.key.toLowerCase():event.key]
        :keyAction(event);
      if(button){
        event.preventDefault();
        if(event.repeat&&!['BTN_TL','BTN_TR','BTN_TL2','BTN_TR2',...(library?['BTN_DPAD_LEFT','BTN_DPAD_RIGHT','BTN_DPAD_UP','BTN_DPAD_DOWN']:[])].includes(button))return;
        route(button);
      }
    };
    const pointer=()=>{setInput('keyboard');if(!document.activeElement||document.activeElement===document.body)page.current?.focus({preventScroll:true});};
    window.focus();
    page.current?.focus({preventScroll:true});
    window.addEventListener('keydown',key,true);
    window.addEventListener('pointerdown',pointer,true);
    return () => {window.removeEventListener('keydown',key,true);window.removeEventListener('pointerdown',pointer,true);document.documentElement.classList.remove('replay-overlay-host');};
  }, []);
  useEffect(()=>{
    let alive=true;
    let socket:WebSocket;
    let retry:ReturnType<typeof setTimeout>;
    const held=new Map<string,{since:number;last:number}>();
    const dispatch=(button:string)=>{
      if(button==='BTN_EAST')back('controller B/○ button');
      else route(button);
    };
    const connect=()=>{
      socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/api/controller/events`);
      socket.onmessage=event=>{
        const data=JSON.parse(event.data) as {button?:string;down?:boolean;reset?:boolean;layout?:PadLayout};
        if(data.layout)setLayout(data.layout);
        if(data.reset){held.clear();return;}
        if(!data.button)return;
        if(data.down){setInput('pad');held.set(data.button,{since:performance.now(),last:performance.now()});dispatch(data.button);}
        else {held.delete(data.button);window.dispatchEvent(new CustomEvent('gloaming-controller-release',{detail:data.button}));}
      };
      socket.onclose=()=>{
        held.clear();
        // Keyboard and mouse keep working without the pad connection, so stay quiet unless a pad was in use.
        if(alive)retry=setTimeout(connect,1000);
      };
    };
    connect();
    const repeat=setInterval(()=>{
      const now=performance.now();
      for(const [key,value] of held){
        const repeating=['BTN_DPAD_LEFT','BTN_DPAD_RIGHT','BTN_TL','BTN_TR','BTN_TL2','BTN_TR2',...(tabRef.current==='library'?['BTN_DPAD_UP','BTN_DPAD_DOWN']:[])];
        if(!repeating.includes(key))continue;
        if(now-value.since>220&&now-value.last>=100){dispatch(key);value.last=now;}
      }
    },40);
    return()=>{alive=false;clearTimeout(retry);clearInterval(repeat);held.clear();socket.close();};
  },[]);
  return <main ref={page} tabIndex={-1} className="replay-overlay-page replay-lens-page" data-controller="true" data-input={input} data-fullscreen={fullscreen || undefined} data-tab={tab} data-windowed={windowed||undefined} data-compact={compact||undefined} data-idle={idle||undefined} onClick={event=>{if(event.target===event.currentTarget)close('click outside the panel');}}>
    <section className="overlay-floating-panel" aria-label={t('ui.replay')}>
      <header className="ov-header">
        <div className="ov-title"><span className="overlay-brand-mark"/><strong>{t('ui.replay')}</strong></div>
        <nav className="ov-tabs" role="tablist" aria-label={t('ui.replay')}>
          {([['live','1',t('ui.liveReplay')],['library','2',t('ui.savedClips')]] as const).map(([id,num,label])=>
            <button key={id} type="button" role="tab" className="overlay-tab" aria-selected={tab===id} aria-keyshortcuts={num} tabIndex={tab===id?0:-1}
              onMouseDown={e=>e.preventDefault()} onClick={()=>setTab(id)}>
              <ReplayIcon name={id==='live'?'play':'clip'}/>
              <span>{label}</span>
              {input==='pad'?(tab!==id?<ButtonGlyph button="BTN_THUMBR" layout={layout}/>:null):<kbd className="hud-key" aria-hidden="true">{num}</kbd>}
            </button>)}
        </nav>
        <button type="button" className="ov-close" aria-label={t('ui.close')} title={t('ui.closeEsc')} onMouseDown={e=>e.preventDefault()} onClick={()=>back('close button')}><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
      </header>
      <div className="overlay-tab-body">
        {tab==='live'
          ?<LiveReplay fullscreen={fullscreen} onToggleFullscreen={toggleFullscreen} lens studio compact controllerMode layout={layout} input={input} onExit={()=>back('close button')}/>
          :<OverlayLibrary fullscreen={fullscreen} onToggleFullscreen={toggleFullscreen} input={input} layout={layout} onExit={()=>back('close button')}/>}
      </div>
    </section>
  </main>;
}
