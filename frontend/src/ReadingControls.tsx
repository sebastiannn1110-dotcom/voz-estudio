import {useCallback,useEffect,useState} from 'react';
import {blindExpectedText,fragmentOccurrences,originalSegmentRange} from './readingFragments';
import {SentenceEmotions,insertEmotion,removeEmotion} from './SentenceEmotions';
import {StyleReferenceBank} from './StyleReferenceBank';
type Item=Record<string,any>;
type Api=(path:string,method?:string,body?:any)=>Promise<any>;
type Override={start:number;end:number;original:string;replacement:string};
export const readingDefaults:Item={reading_mode:'natural',locale:'es-CO',number_format:'es-CO',date_order:'DMY',time_format:'12',commands_enabled:false,style:'neutral',apply_dictionary:true};

function FragmentEditor({text,range,onApply,label,disabled=false}:{text:string;range?:{start:number;end:number};onApply:(value:Override)=>void;label:string;disabled?:boolean}){
  const [source,setSource]=useState(''),[replacement,setReplacement]=useState(''),[choice,setChoice]=useState('');
  const chars=Array.from(text), matches=fragmentOccurrences(text,source,range);
  const selected=matches.length===1?matches[0]:matches.find(m=>String(m.start)===choice);
  function apply(){
    if(!selected || !replacement.trim())return;
    onApply({...selected,original:source,replacement});
  }
  return <>
    <label className="field"><span>Fragmento original</span><input value={source} maxLength={500} onChange={e=>{setSource(e.target.value);setChoice('')}}/></label>
    {source&&!matches.length&&<p role="status">El fragmento no aparece en el texto seleccionado.</p>}
    {matches.length>1&&<label className="field"><span>Aparición que deseas corregir</span><select value={choice} onChange={e=>setChoice(e.target.value)}>
      <option value="">Seleccionar aparición</option>
      {matches.map((m,i)=><option key={m.start} value={m.start}>{i+1}. {chars.slice(Math.max(0,m.start-18),Math.min(chars.length,m.end+18)).join('')}</option>)}
    </select></label>}
    <label className="field"><span>Lectura deseada</span><input value={replacement} maxLength={500} onChange={e=>setReplacement(e.target.value)}/></label>
    <button type="button" className="secondary" disabled={!selected||!replacement.trim()||disabled} onClick={apply}>{label}</button>
  </>;
}

export function SpokenPreview({plan}:{plan:Item}){
  const chars=Array.from<string>(plan.spoken_text);
  return <p className="speech-preview" aria-label="Texto hablado">{plan.mapping.map((m:Item,i:number)=>{
    const value=chars.slice(m.spoken_start,m.spoken_end).join('');
    if(!value)return null;
    if(m.kind==='unchanged')return value;
    const original=Array.from<string>(plan.original_text).slice(m.original_start,m.original_end).join('');
    return <mark key={i} className={m.kind==='dictionary'||m.kind==='explicit_fragment_override'?'custom-reading':undefined} title={original}>{value}</mark>;
  })}</p>;
}

export function ReadingControls({api,text,voiceId,settings,jobSettings,onChange,onPlan,onText,selection,onSelect}:{api:Api;text:string;voiceId:string;settings:Item;jobSettings:Item;onChange:(s:Item)=>void;onPlan:(p:Item|null)=>void;onText:(s:string)=>void;selection:number;onSelect:(s:number)=>void}){
  const [result,setResult]=useState<{key:string;revision:number;plan:Item}|null>(null),[failure,setFailure]=useState<{key:string;revision:number;message:string}|null>(null),[notice,setNotice]=useState('');
  const [bankRevision,setBankRevision]=useState(0),[bankBusyVoice,setBankBusyVoice]=useState<string|null>(null);
  const bankBusy=bankBusyVoice===voiceId;
  const key=JSON.stringify({text,voice_id:voiceId,settings:jobSettings});
  const plan=!bankBusy&&result?.key===key&&result.revision===bankRevision?result.plan:null, error=failure?.key===key&&failure.revision===bankRevision?failure.message:'';
  const invalidateBank=useCallback(()=>{setResult(null);setFailure(null);onPlan(null);setBankRevision(revision=>revision+1)},[onPlan]);
  useEffect(()=>{
    let active=true;
    onPlan(null);
    if(!text.trim()||!voiceId||bankBusy)return;
    const timer=setTimeout(async()=>{
      try{
        const plan=await api('/speech/preview','POST',JSON.parse(key));
        if(active){setResult({key,revision:bankRevision,plan});setFailure(null);onPlan({...plan,previewKey:key});}
      }catch(e){if(active){setResult(null);setFailure({key,revision:bankRevision,message:(e as Error).message});}}
    },250);
    return ()=>{active=false;clearTimeout(timer)};
  },[api,key,onPlan,bankRevision,bankBusy]);
  function change(k:string,v:any){onPlan(null);onChange({...settings,[k]:v});setNotice('')}
  async function save(){
    const shared=Object.fromEntries(Object.keys(readingDefaults).map(k=>[k,settings[k]??readingDefaults[k]]));
    try{await api('/studio/reading-settings','PUT',shared);setNotice('Ajustes de lectura guardados solo para este estudio.')}
    catch(e){setNotice((e as Error).message)}
  }
  const corrections:Override[]=settings.reading_overrides||[];
  return <section className="panel reading-controls">
    <h2>Texto que se leerá</h2>
    {!text.trim()&&<p className="muted">Escribe el texto que deseas escuchar.</p>}
    {text.trim()&&voiceId&&!plan&&!error&&<p role="status">Preparando la lectura…</p>}
    {error&&<p role="alert" className="error-text">{error}</p>}
    {plan&&<>
      <SpokenPreview plan={plan}/>
      <SentenceEmotions sentences={plan.sentences??[]} enabled={jobSettings.interpret_quoted_emotions}
        selection={selection} onSelect={onSelect}
        onInsert={(sentence,style,intensity)=>onText(insertEmotion(text,sentence,style,intensity))}
        onRemove={sentence=>onText(removeEmotion(text,sentence))}/>
      {plan.generation_blockers?.map((blocker:Item,i:number)=><p role="status" className="note" key={blocker.code+'-'+i}>{blocker.message}</p>)}
      {plan.transformations.some((t:Item)=>t.replacement)&&<details><summary>Ver expansiones y pronunciaciones</summary><ul>{plan.transformations.filter((t:Item)=>t.replacement).map((t:Item)=><li key={t.start}>«{t.original}» → «{t.replacement}»{t.rule==='dictionary'?' · diccionario':t.rule==='explicit_fragment_override'?' · corrección':''}</li>)}</ul></details>}
      {plan.ambiguities.map((a:Item)=><label key={a.id} className="field ambiguity"><span>Interpretación de «{a.original}»</span><select value={a.selected??''} onChange={e=>change('ambiguity_choices',{...(settings.ambiguity_choices||{}),[a.id]:e.target.value||null})}><option value="">Elige una lectura</option>{a.choices.map((o:Item)=><option key={o.id} value={o.id}>{o.label}</option>)}</select></label>)}
      {plan.ambiguities.some((a:Item)=>!a.resolved)&&<p role="status">Elige una interpretación para habilitar la generación.</p>}
      {plan.warnings.map((w:string)=><p key={w} className="note">{w}</p>)}
      <details><summary>Plan de síntesis · {plan.segments.length} fragmentos</summary><ol>{plan.segments.map((s:Item)=><li key={s.seq}><span className="original-fragment">{s.text}</span>{!!s.pause_before_ms&&<small>Pausa inicial de {s.pause_before_ms} ms</small>}{!!s.pause_after_ms&&<small>Pausa posterior de {s.pause_after_ms} ms</small>}</li>)}</ol>
      {!plan.sentences?.length&&<p>Estilo solicitado · {plan.settings?.style==='neutral'?'Neutro':plan.settings?.style}</p>}
      {plan.capabilities?.emotion_control===false&&<p className="muted">Este motor no dispone de control emocional por instrucciones. El banco indica si esta voz admite referencias interpretadas.</p>}</details>
    </>}
    <details><summary>Corregir la lectura de un fragmento</summary>
      <FragmentEditor key={text} text={text} label="Aplicar corrección a la vista previa" onApply={correction=>change('reading_overrides',[...corrections.filter(c=>c.start!==correction.start||c.end!==correction.end),correction])}/>
      {corrections.map((c,i)=><p key={c.start}>«{c.original}» → «{c.replacement}» <button type="button" className="quiet" onClick={()=>change('reading_overrides',corrections.filter((_,n)=>n!==i))}>Quitar corrección {i+1}</button></p>)}
    </details>
    <StyleReferenceBank key={voiceId} api={api} voiceId={voiceId} onChanged={invalidateBank} onBusyChange={busy=>setBankBusyVoice(previous=>busy?voiceId:previous===voiceId?null:previous)}/>
    <details><summary>Ajustes avanzados de lectura · {settings.locale||'es-CO'}</summary>
      <div className="two-column">
        <label className="field"><span>Modo de lectura</span><select value={settings.reading_mode||'natural'} onChange={e=>change('reading_mode',e.target.value)}><option value="natural">Lectura natural</option><option value="literal">Lectura literal</option></select></label>
        <label className="field"><span>Región de lectura</span><select value={settings.locale||'es-CO'} onChange={e=>change('locale',e.target.value)}><option value="es-CO">Español · Colombia (es-CO)</option><option value="es-ES">Español · España</option><option value="es-MX">Español · México</option><option value="en-US">Inglés · sin expansión española</option></select></label>
        <label className="field"><span>Separadores numéricos</span><select value={settings.number_format||'es-CO'} onChange={e=>change('number_format',e.target.value)}><option value="es-CO">1.234,56 · miles con punto</option><option value="en-US">1,234.56 · miles con coma</option><option value="auto">Preguntar si es ambiguo</option></select></label>
        <label className="field"><span>Orden de fechas</span><select value={settings.date_order||'DMY'} onChange={e=>change('date_order',e.target.value)}><option value="DMY">Día / mes / año</option><option value="MDY">Mes / día / año</option></select></label>
        <label className="field"><span>Lectura de horas</span><select value={settings.time_format||'12'} onChange={e=>change('time_format',e.target.value)}><option value="12">12 horas · tres y media de la tarde</option><option value="24">24 horas · quince treinta</option></select></label>
      </div>
      <label className="check"><input type="checkbox" checked={!!settings.commands_enabled} onChange={e=>change('commands_enabled',e.target.checked)}/>Interpretar «Lee con…» y «Dilo con…» al inicio</label>
      <p className="muted">Usa [pausa=500ms] para pedir silencio. El modo literal conserva las grafías y delega la pronunciación de los símbolos en el motor.</p>
      <button type="button" className="secondary" onClick={save}>Guardar lectura para este estudio</button>{notice&&<p role="status">{notice}</p>}
    </details>
  </section>;
}

export function SegmentRevision({job,disabled,onSubmit}:{job:Item;disabled:boolean;onSubmit:(id:number,correction:Override)=>void}){
  const [id,setId]=useState(0);
  const plan=job.speech_plan;
  if(!job.can_revise_segments||!plan?.segments?.length)return null;
  const segment=plan.segments[id], range=segment&&originalSegmentRange(segment,plan.mapping);
  return <section className="panel reading-controls"><details id="segment-revision"><summary>Regenerar un fragmento del audio seleccionado</summary>
    <label className="field"><span>Fragmento que deseas regenerar</span><select value={id} onChange={e=>setId(Number(e.target.value))}>{plan.segments.map((s:Item)=><option key={s.seq} value={s.seq}>{s.seq+1}. {s.text.slice(0,90)}</option>)}</select></label>
    {range&&<><p className="original-fragment">{Array.from<string>(plan.original_text).slice(range.start,range.end).join('')}</p>
      <FragmentEditor key={id} text={plan.original_text} range={range} disabled={disabled} label="Generar versión con esta corrección" onApply={c=>onSubmit(id,c)}/></>}
    <p className="muted">La nueva versión consume las llamadas de este fragmento y reutiliza el audio de los demás. El original sigue en el historial.</p>
  </details></section>;
}

export function ComparisonPanel({api,jobs}:{api:Api;jobs:Item[]}){
  const [a,A]=useState(''),[b,B]=useState(''),[listener,L]=useState(''),[heard,H]=useState(false),[errors,E]=useState(''),[style,S]=useState(''),[scores,C]=useState<Item>({}),[notice,N]=useState(''),[busy,setBusy]=useState(false);
  const candidates=jobs.filter(j=>j.status==='completed'&&!j.audio_missing);
  const selected=[candidates.find(j=>j.id===a),candidates.find(j=>j.id===b)];
  function changePair(i:number,id:string){(i?B:A)(id);H(false);C({});S('');E('');N('')}
  async function save(){
    if(busy)return;
    setBusy(true);
    try{await api('/evaluation/comparisons','POST',{before_job_id:a,after_job_id:b,listener_id:listener,heard_confirmed:heard,word_errors:errors,recognized_style:style||null,...scores});N('Comparación guardada.');H(false)}
    catch(e){N((e as Error).message)}
    finally{setBusy(false)}
  }
  return <section className="panel"><h2>Comparar antes y después</h2><p>Escucha ambos WAV y puntúa solo las dimensiones que puedas valorar. La etiqueta del estilo permanece oculta.</p>
    <div className="two-column">{[a,b].map((id,i)=><div key={i}>
      <label className="field"><span>{i?'Después · B':'Antes · A'}</span><select value={id} onChange={e=>changePair(i,e.target.value)}><option value="">Seleccionar audio</option>{candidates.map((j,n)=><option key={j.id} value={j.id}>Clip {n+1} · {new Date(j.created_at).toLocaleString('es-CO')}</option>)}</select></label>
      {selected[i]&&<><audio controls preload="metadata" aria-label={'Audio '+(i?'B':'A')} src={'/api/v1/jobs/'+id+'/audio'}/><p>Texto esperado</p><p className="original-fragment">{blindExpectedText(selected[i]!)}</p></>}
    </div>)}</div>
    {a&&b&&selected[0]?.voice_id!==selected[1]?.voice_id&&<p className="note">Los clips utilizan voces diferentes.</p>}
    {a&&b&&selected[0]?.text!==selected[1]?.text&&<p className="note">Los textos originales de estos clips son diferentes.</p>}
    <label className="field"><span>Pseudónimo del oyente</span><input value={listener} onChange={e=>L(e.target.value)} maxLength={64}/></label>
    <label className="field"><span>Palabra o instante del problema en A o B</span><textarea value={errors} onChange={e=>E(e.target.value)} placeholder="Indica el clip, la palabra o el segundo y qué escuchaste." maxLength={2000}/></label>
    <label className="field"><span>Emoción o estilo percibido en B</span><input value={style} onChange={e=>S(e.target.value)} placeholder="Pendiente" maxLength={100}/></label>
    <div className="rating-grid">{[['pronunciation','Pronunciación de B'],['naturalness','Naturalidad de B'],['pauses','Pausas de B'],['intonation','Entonación de B'],['emotion_clarity','Claridad de la emoción percibida en B'],['similarity','Semejanza de B con mi voz']].map(([key,label])=><label className="field" key={key}><span>{label}</span><select disabled={key==='similarity'&&selected[1]?.voice_snapshot?.origin!=='reference_clone'} value={scores[key]??''} onChange={e=>C({...scores,[key]:e.target.value?+e.target.value:null})}><option value="">Pendiente</option>{[1,2,3,4,5].map(v=><option key={v}>{v}</option>)}</select></label>)}</div>
    <label className="field"><span>Naturalidad de B · escala de 1 a 10 (opcional)</span><select value={scores.naturalness_10??''} onChange={e=>C({...scores,naturalness_10:e.target.value?Number(e.target.value):null})}><option value="">Pendiente</option>{Array.from({length:10},(_,i)=>i+1).map(value=><option key={value} value={value}>{value}</option>)}</select></label>
    <p className="muted">La escala de 1 a 10 se guarda aparte de las puntuaciones históricas de 1 a 5.</p>
    <label className="check"><input type="checkbox" checked={heard} onChange={e=>H(e.target.checked)}/>Confirmo que escuché A y B completos</label>
    <button className="secondary" disabled={!selected[0]||!selected[1]||a===b||!listener.trim()||!heard||busy} onClick={save}>Guardar comparación humana</button>{notice&&<p role="status">{notice}</p>}
  </section>;
}
