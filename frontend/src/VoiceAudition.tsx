import {useEffect,useRef,useState,type FormEvent} from 'react';
import {styleLabels} from './SentenceEmotions';
import './voice-audition.css';

type Item = Record<string,any>;
type Api = (path:string,method?:string,body?:any)=>Promise<any>;
const styles=['alegria','tristeza','sorpresa','furia','miedo','calma','nostalgia','entusiasmo'];
const pilot='studio-expresion-16-pronunciacion-01';
const seconds=(value:number)=>value.toLocaleString('es-CO',{maximumFractionDigits:2})+' s';

function eligible(job:Item){
  const duration=job.result?.duration_seconds;
  return job.status==='completed'&&!job.audio_missing&&job.voice_snapshot?.origin==='reference_clone'
    &&job.voice_snapshot.status!=='revoked'&&typeof duration==='number'&&duration>0&&duration<=45;
}

function clipLabel(job:Item){
  const voice=job.voice_snapshot;
  const variant=voice.model?.includes('Q4')?'Q4':voice.model?.includes('Q8')?'Q8':'';
  const phrase=String(job.spoken_text||job.text||'').replace(/\s+/g,' ').trim();
  return [voice.name,variant,seconds(job.result.duration_seconds),phrase.slice(0,63)+(phrase.length>63?'…':'')].filter(Boolean).join(' · ');
}

// Reaching the end by dragging the play head is not a complete playback.
function completePlayback(audio:HTMLAudioElement){
  const duration=audio.duration;
  if(!Number.isFinite(duration)||duration<=0||!audio.ended)return false;
  const tolerance=Math.min(.055,duration*.02);
  let end=0;
  for(let i=0;i<audio.played.length;i++){
    if(audio.played.start(i)>end+tolerance)return false;
    end=Math.max(end,audio.played.end(i));
  }
  return end>=duration-tolerance;
}

function Player({name,src,mp3,done,onDone}:{name:string,src:string,mp3?:string,done:boolean,onDone:()=>void}){
  const [status,setStatus]=useState('');
  const player=useRef<HTMLAudioElement>(null);
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    const element=player.current;
    return ()=>{
      if(!element)return;
      element.pause();
      if(!element.isConnected){element.removeAttribute('src');element.load()}
    };
  },[]);
  return <article className="audition-player">
    <h3>{name}</h3>
    <audio controls preload="none" src={src} ref={player} aria-label={'Reproducir '+name}
      onWaiting={()=>setStatus('Preparando audio…')} onPlaying={()=>setStatus('En reproducción')}
      onPause={e=>{if(!e.currentTarget.ended)setStatus('En pausa')}} onError={()=>{setFailed(true);setStatus('El audio no está disponible. Revisa la conexión local.')}}
      onEnded={e=>{
        if(completePlayback(e.currentTarget)){onDone();setStatus('')}
        else setStatus('Reproduce desde el principio para valorar el audio.')
      }}/>
    <div className="audition-foot">
      <span className={failed?'error-text':'muted'} role="status">{status||(done?'Reproducción completa':'Sin escuchar')}</span>
      {failed&&<button type="button" className="quiet" onClick={()=>{setFailed(false);setStatus('');player.current?.load()}}>Reintentar</button>}
      <div className="actions">
        <a href={src} aria-label={'Descargar '+name+' en WAV'} download>WAV</a>
        {mp3&&<a href={mp3} aria-label={'Descargar '+name+' en MP3'} download>MP3</a>}
      </div>
    </div>
  </article>
}

function Review({api,path,settings,both,busy,setBusy}:{api:Api,path:string,settings:Item,both:boolean,busy:boolean,setBusy:(b:boolean)=>void}){
  const [naturalness,natural]=useState(''),[similarity,similar]=useState('');
  const [recognized,recognize]=useState(''),[notes,note]=useState(''),[confirmed,confirm]=useState(false);
  const [saved,save]=useState(false),[error,warn]=useState('');
  const ready=both&&confirmed&&!!naturalness&&!!similarity&&!!recognized.trim()&&!busy&&!saved;
  async function submit(event:FormEvent){
    event.preventDefault();
    if(!ready)return;
    setBusy(true);warn('');
    try{
      await api(path+'/interpretation-review','POST',{...settings,naturalness:Number(naturalness),
        similarity:Number(similarity),recognized_style:recognized.trim(),notes:notes.trim(),heard_confirmed:true});
      save(true);
    }catch(e){warn((e as Error).message)}
    finally{setBusy(false)}
  }
  const score=(title:string,value:string,set:(v:string)=>void)=><label className="field"><span>{title} · 1 a 10</span>
    <select required value={value} onChange={e=>set(e.target.value)}><option value="">Sin puntuar</option>
      {Array.from({length:10},(_,i)=><option key={i+1}>{i+1}</option>)}</select></label>;
  return <form className="audition-review" onSubmit={submit}>
    <h3>Tu valoración de B</h3>
    <p className="muted" role="status">{both?'Valora la emoción que escuchaste, aunque sea distinta a la elegida.':'Escucha A y B completos para habilitar la valoración.'}</p>
    <fieldset disabled={!both||busy||saved}>
      <div className="audition-grid">
        {score('Naturalidad',naturalness,natural)}
        {score('Parecido con mi voz',similarity,similar)}
      </div>
      <label className="field"><span>¿Qué emoción percibiste?</span>
        <input required value={recognized} onChange={e=>recognize(e.target.value)} maxLength={80} placeholder="Por ejemplo, calma o ninguna diferencia"/>
      </label>
      <label className="field"><span>Observaciones opcionales</span>
        <textarea rows={2} maxLength={1000} value={notes} onChange={e=>note(e.target.value)} placeholder="Palabras omitidas, pronunciación, pausas o cambios de timbre"/>
      </label>
      <label className="check"><input type="checkbox" checked={confirmed} onChange={e=>confirm(e.target.checked)}/>Confirmo que escuché ambos audios completos.</label>
      <div className="actions"><button className="primary" type="submit" disabled={!ready}>{busy?'Guardando…':saved?'Valoración guardada':'Guardar valoración'}</button></div>
    </fieldset>
    {error&&<p className="error-text" role="alert">{error}</p>}
    {saved&&<p role="status">Tu valoración quedó guardada localmente para esta versión.</p>}
  </form>
}

function AuditionClip({job,api,busy,setBusy}:{job:Item,api:Api,busy:boolean,setBusy:(b:boolean)=>void}){
  const [style,chooseStyle]=useState(styles[0]),[part,choosePart]=useState('');
  const [level,setLevel]=useState(75),[intensity,commit]=useState(75);
  const [heardA,listenA]=useState(false),[heardB,listenB]=useState('');
  const dragging=useRef(false);
  const path='/jobs/'+encodeURIComponent(job.id),source='/api/v1'+path;
  const parts:Item[]=job.speech_plan?.segments||[];
  const settings={style,intensity,...(part!==''?{segment_id:Number(part)}:{})};
  const file=(format:string)=>source+'/interpretation/'+style+'?intensity='+intensity+'&format='+format+(part!==''?'&segment_id='+part:'');
  const wav=file('wav');
  function settle(input:HTMLInputElement){
    dragging.current=false;
    commit(input.valueAsNumber);
    setLevel(input.valueAsNumber);
  }
  return <>
    <details className="audition-script"><summary>Texto de la toma · {seconds(job.result.duration_seconds)}</summary>
      <p>{job.spoken_text||job.text}</p>
    </details>
    <fieldset className="audition-options" disabled={busy}>
      <legend>Estilo de la versión B</legend>
      <div className="audition-styles">
        {styles.map(key=><button type="button" key={key} aria-pressed={key===style} onClick={()=>chooseStyle(key)}>{styleLabels[key]}</button>)}
      </div>
      <div className="audition-grid">
        <label className="field"><span>Intensidad de B <strong>{level} / 100</strong></span>
          <input type="range" min={1} max={100} step={1} value={level}
            onPointerDown={e=>{dragging.current=true;e.currentTarget.setPointerCapture(e.pointerId)}}
            onPointerUp={e=>settle(e.currentTarget)} onPointerCancel={()=>{dragging.current=false;setLevel(intensity)}}
            onChange={e=>{setLevel(e.target.valueAsNumber);if(!dragging.current)commit(e.target.valueAsNumber)}}
            onBlur={e=>settle(e.currentTarget)}/>
        </label>
        {parts.length>1&&<label className="field"><span>Aplicar el estilo a</span>
          <select value={part} onChange={e=>choosePart(e.target.value)}>
            <option value="">Toda la toma</option>
            {parts.map(p=><option key={p.seq} value={p.seq}>Fragmento {p.seq+1} · {p.text.slice(0,72)}</option>)}
          </select>
        </label>}
      </div>
    </fieldset>
    <div className="audition-grid">
      <Player name="A · Original del clon" src={source+'/audio'} mp3={source+'/audio.mp3'} done={heardA} onDone={()=>listenA(true)}/>
      <Player key={wav} name={'B · '+styleLabels[style]+' · '+intensity+' %'+(part!==''?' · Fragmento '+(Number(part)+1):'')}
        src={wav} mp3={file('mp3')} done={heardB===wav} onDone={()=>listenB(wav)}/>
    </div>
    <Review key={wav} api={api} path={path} settings={settings} busy={busy} setBusy={setBusy}
      both={heardA&&heardB===wav&&level===intensity}/>
  </>
}

export function VoiceAudition({jobs,api}:{jobs:Item[],api:Api}){
  // Keep A, B and the studio's bottom player from talking over one another.
  useEffect(()=>{
    function solo(event:Event){
      const active=event.target;
      if(!(active instanceof HTMLAudioElement)||active.paused)return;
      const group='.voice-audition audio, footer.player audio';
      if(!active.matches(group))return;
      document.querySelectorAll<HTMLAudioElement>(group).forEach(el=>{
        if(el!==active&&!el.paused)el.pause();
      });
    }
    document.addEventListener('play',solo,true);
    return ()=>document.removeEventListener('play',solo,true);
  },[]);
  const candidates=jobs.filter(eligible);
  const [id,choose]=useState(''),[busy,setBusy]=useState(false);
  const selected=candidates.find(j=>j.id===id)||candidates.find(j=>j.request_id===pilot)||candidates[0];
  return <section className="panel voice-audition">
    <div>
      <div className="eyebrow">ESCUCHA A/B · LOCAL</div>
      <h2>Compara tu voz</h2>
      <p>Escucha A y luego B. Cambia de estilo para comparar las ocho versiones de la misma toma. Cada una ajusta la entonación, el ritmo y el timbre en tu equipo, sin gastar intentos.</p>
      <p className="muted">Son efectos de voz. Para generar una actuación con tu propia interpretación, agrega una toma al banco de referencias emocionales.</p>
    </div>
    {!selected?<p className="note">Para comparar, elige o genera un audio de tu voz clonada de hasta 45 segundos. Aquí aparecerán los archivos completos disponibles en tu biblioteca.</p>:<>
      <label className="field"><span>Audio de la biblioteca · hasta 45 s</span>
        <select disabled={busy} value={selected.id} onChange={e=>choose(e.target.value)}>
          {candidates.map(j=><option key={j.id} value={j.id}>{clipLabel(j)}</option>)}
        </select>
      </label>
      <AuditionClip key={selected.id} job={selected} api={api} busy={busy} setBusy={setBusy}/>
    </>}
  </section>
}
