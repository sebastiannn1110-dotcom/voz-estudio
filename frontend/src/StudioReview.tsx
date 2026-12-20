import {useState,useEffect} from 'react';
type Item=Record<string,any>;
type Api=(path:string,method?:string,body?:any)=>Promise<any>;
const fmt=(v:unknown,suffix:string)=>typeof v==='number'?v.toLocaleString('es-CO',{maximumFractionDigits:2})+suffix:'sin medir';

export function Readiness({api,voice,parts,cache,short=true,switchVariant,onBalance}:{api:Api,voice?:Item,parts:number,cache:boolean,short?:boolean,switchVariant?:()=>void,onBalance?:(b:Item)=>void}){
 const [state,set]=useState<Item>();
 const [approving,wait]=useState(false),[grantError,report]=useState(''),[amount,enter]=useState('554');
 const [version,reload]=useState(0);
 useEffect(()=>{
  let live=true;
  set(undefined);
  if(!voice?.id)return;
  const update=()=>api('/voices/'+voice.id+'/readiness?details=true&short='+short).then(v=>{if(live)set(v)}).catch(e=>{if(live)set({message:e.message})});
  void update();
  const timer=setInterval(update,8000);
  return ()=>{live=false;clearInterval(timer)};
 },[api,voice?.id,short,version]);
 if(!state)return null;
 const additional=Number(amount);
 const fits=Number.isInteger(additional)&&additional>0&&additional<=state.extension_left;
 async function authorize(){
   if(!state||approving||!fits)return;
   const previous=state.attempts_limit;
   if(!window.confirm('¿Autorizas '+additional+' intentos adicionales para síntesis y reconocimiento locales? El límite pasará de '+previous+' a '+(previous+additional)+'. Se conserva el historial. Sin coste externo. Esta acción no genera audio.'))return;
   wait(true);report('');
   try{
     const result=await api('/studio/budget/authorize','POST',{confirmed:true,previous_limit:previous,additional});
     onBalance?.(result);
     enter(String(Math.min(554,Math.max(1,state.extension_left-additional))));
   }catch(e){report((e as Error).message)}
   finally{reload(k=>k+1);wait(false)}
 }
 return <div className="studio-state" role="status">
   {state.compact_cpu&&<small>Q4 compacto · Frases cortas con tu voz. Las tomas se usan si caben completas en el contexto del motor.</small>}
   {state.ram_total_bytes>0&&<small>{state.device} · {state.cpu_cores} núcleos · {fmt(state.ram_available_bytes/2**30,' GiB')} de RAM libre · {fmt(state.disk_free_bytes/2**30,' GiB')} en disco</small>}
   {state.message&&<p>{state.message}</p>}
   {switchVariant&&<div><button className="secondary" type="button" onClick={switchVariant}>Usar {voice?.model?.includes('Q8')?'Q4':'Q8'} con mi misma muestra</button>
    <small style={{display:'block',marginTop:6}}>Solo cambia la variante. Cada una usa su propio banco de referencias.</small></div>}
   {state.attempts_limit>0&&<small>{state.attempts_used}/{state.attempts_limit} intentos reservados · {state.attempts_left} disponibles. {parts>0?'Este texto requiere al menos '+parts+' sin caché.':''}</small>}
   {(parts>state.attempts_left||state.attempts_left===0)&&<div className="grant-box">
    <strong>{state.attempts_left===0?'Sin intentos disponibles':'Faltan intentos para todo el texto'}</strong>
    <p>{cache?'Una copia en caché se puede reutilizar sin gastar intentos. ':''}La síntesis y el reconocimiento comparten el saldo. Cada fragmento consume al menos un intento. Ampliar conserva tu historial y cuesta $0.</p>
    {state.extension_left>0?<div className="actions">
      <label>Intentos adicionales (1–{state.extension_left}) <input type="number" min="1" max={state.extension_left} value={amount} onChange={e=>enter(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')e.preventDefault()}} disabled={approving}/></label>
      <button type="button" className="primary" disabled={approving||!fits} onClick={authorize}>{approving?'Guardando…':'Autorizar más intentos'}</button>
    </div>:<p>Se alcanzó el límite de esta ronda. Puedes escuchar y descargar tu biblioteca.</p>}
   </div>}
   {grantError&&<p role="alert" className="error-text">{grantError}</p>}
 </div>
}

export function StudioReview({api,job,edit}:{api:Api,job:Item,edit:()=>void}){
 const [info,set]=useState<Item>(),[part,choose]=useState(''),[report,review]=useState<Item>(),[busy,wait]=useState(false),[error,warn]=useState('');
 const path='/jobs/'+job.id;
 const source='/api/v1'+path;
 const segments=job.speech_plan?.segments||[];
 async function check(){
   wait(true);warn('');review(undefined);
   try{review(await api(path+'/verify','POST',{segment_id:part===''?null:Number(part)}))}
   catch(e){warn((e as Error).message)}finally{wait(false)}
 }
 async function analyze(){
   wait(true);warn('');
   try{set(await api(path+'/analysis'))}catch(e){warn((e as Error).message)}finally{wait(false)}
 }
 const audio=info?.output;
 return <section className="panel studio-review">
   <div className="panel-heading"><h2>Revisar la grabación</h2><div className="actions"><a className="secondary" href={source+'/audio'} download>WAV completo</a><a className="secondary" href={source+'/audio.mp3'} download>Descargar MP3</a></div></div>
   <p>{job.voice_snapshot?.name} · {fmt(job.result?.duration_seconds,' s')} · {new Date(job.created_at).toLocaleString('es-CO')}</p>
   <label className="field"><span>Audio que quieres comprobar</span>
    <select disabled={busy} value={part} onChange={e=>{choose(e.target.value);review(undefined);warn('')}}>
     <option value="">Audio completo</option>
     {!!job.result?.chunks?.length&&segments.map((s:Item)=><option key={s.seq} value={s.seq}>Fragmento {s.seq+1} · {s.text.slice(0,85)}</option>)}
    </select>
   </label>
   {part!==''&&<audio controls preload="none" key={part} src={source+'/segments/'+part+'/audio'}/>}
   <div className="actions">
    <button type="button" className="secondary" disabled={busy} onClick={analyze}>Medir audio completo</button>
    <button type="button" className="secondary" disabled={busy} onClick={check}>Verificar palabras · hasta 1 intento</button>
    {job.can_revise_segments&&<button type="button" className="secondary" disabled={busy} onClick={edit}>Corregir y regenerar un fragmento</button>}
   </div>
   <small>El análisis acústico es local y no usa intentos. La transcripción revisa hasta 90 s y reutiliza resultados guardados.</small>
   {busy&&<p role="status">Procesando en este equipo…</p>}
   {error&&<p className="error-text" role="alert">{error}</p>}
   {audio&&<div className="acoustic-result">
     <p>Nivel RMS {fmt(audio.level.rms_dbfs,' dBFS')} · Pico {fmt(audio.level.peak_dbfs,' dBFS')} · Muestras al límite {fmt(audio.clipping.fraction*100,'%')} · Pausas {audio.pauses.count} · Frecuencia fundamental mediana {fmt(audio.pitch.median_hz,' Hz')}</p>
     <small>Estas medidas no acreditan identidad ni emoción. Usa la comparación A/B para registrar tu escucha.</small>
   </div>}
   {report&&<div className="acoustic-result">
    <p><strong>Texto esperado</strong><br/>{report.expected}</p><p><strong>Transcripción local</strong><br/>{report.transcript}</p>
    <p>Errores de palabra estimados · {fmt(100*report.wer,'%')} {report.reused?'· revisión guardada':''}</p>
    <ul>{report.differences.map((d:Item,i:number)=><li key={i}>Posición {d.position} · posible {d.kind} · {d.expected||'∅'} → {d.heard||'∅'}</li>)}</ul>
    <small>El reconocimiento también puede equivocarse. Confirma las diferencias escuchando el audio.</small>
   </div>}
 </section>
}
