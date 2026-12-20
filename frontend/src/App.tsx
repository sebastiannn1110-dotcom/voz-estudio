import {useEffect,useRef,useState,FormEvent,cloneElement,isValidElement} from 'react';
import './style.css';
import {api,ConnectionError,readStudio,type StudioConnection} from './studioConnection';
import './style-references.css';
import './studio-review.css';
import './studio-drafts.css';
import {useStudioDraft} from './useStudioDraft';
import {type Draft} from './studioDrafts';
import {StudioReview,Readiness} from './StudioReview';
import {styleLabels} from './SentenceEmotions';
import {Waveform,EvaluationPanel,EnginesPanel,PronunciationEditor} from './StudioExtras';
import {ReadingControls,ComparisonPanel,SegmentRevision,readingDefaults} from './ReadingControls';
import {SentencePlayer} from './SentencePlayer';
import {availableAudio} from './readingFragments';
import {EmotionExamples,type Sentence} from './SentenceEmotions';
import {useAudioProbe} from './useAudioProbe';
type Item=Record<string,any>;
function savedTheme(){
 try{return localStorage.getItem('avs-theme')||'dark'}catch{return 'dark'}
}
import {VoiceAudition} from './VoiceAudition';
const titles=['Texto a voz','Biblioteca','Clonar voz','Historial','Estadísticas','Conexión local','Ajustes','Inicio','Proyectos','Motores','Escucha de emociones'];
const navigation=[7,0,10,1,2,8,3,4,9,5,6];
const icons=['◉','▦','♩','▤','▥','⌘','⚙','⌂','▢','◈','♫'];
const terminal=(j:Item)=>['completed','failed','cancelled'].includes(j.status);
const names:Item={queued:'En cola',running:'Generando',completed:'Completado',failed:'Error',cancelled:'Cancelado',available:'Disponible',preparing:'Preparando',revoked:'Revocada',PASS:'Verificado',FAIL:'No cumple',BLOCKED:'Bloqueado',NOT_RUN:'Sin ejecutar'};
function Field({label,children}:any){return <label className="field"><span>{label}</span>{isValidElement(children)?cloneElement(children as any,{'aria-label':label}):children}</label>}
const show=(n:any,suffix='')=>typeof n==='number'?n.toLocaleString('es-CO',{maximumFractionDigits:2})+suffix:'Sin medir';
function wavFile(buffer:AudioBuffer){
 const count=buffer.length, bytes=new ArrayBuffer(44+count*2), view=new DataView(bytes);
 const put=(p:number,s:string)=>{for(let i=0;i<s.length;i++)view.setUint8(p+i,s.charCodeAt(i))};
 put(0,'RIFF');view.setUint32(4,36+count*2,true);put(8,'WAVE');put(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,buffer.sampleRate,true);view.setUint32(28,buffer.sampleRate*2,true);view.setUint16(32,2,true);view.setUint16(34,16,true);put(36,'data');view.setUint32(40,count*2,true);
 for(let i=0;i<count;i++){let v=0;for(let c=0;c<buffer.numberOfChannels;c++)v+=buffer.getChannelData(c)[i]/buffer.numberOfChannels;view.setInt16(44+2*i,Math.max(-1,Math.min(1,v))*32767,true)}
 return new File([bytes],'microfono.wav',{type:'audio/wav'});
}
export default function App(){
 const [section,S]=useState(location.search.includes('audition=1')?10:location.search.includes('studio=1')?0:7),[connection,setConnection]=useState<StudioConnection>('starting'),[token,T]=useState(''),[error,E]=useState(''),[busy,B]=useState(false),[notice,N]=useState('');
 const auth=connection==='online',sessionLoaded=useRef(false);
 const [voices,V]=useState<Item[]>([]),[engines,G]=useState<Item[]>([]),[jobs,J]=useState<Item[]>([]),[health,H]=useState<Item>({}),[metrics,M]=useState<Item>({}),[settings,SS]=useState<Item>({retention_days:30});
 const [text,X]=useState(''),[voiceId,VI]=useState(''),[profile,P]=useState('studio'),[speed,SP]=useState(1),[project,PR]=useState(''),[query,Q]=useState(''),[archived,AR]=useState(false);
 const [selectedRequest,SEL]=useState<Item|null>(null),[current,C]=useState(''),[playState,PS]=useState('Sin audio seleccionado'),[playing,PLAY]=useState(false);
 const [cloneName,CN]=useState(''),[cloneEngine,CE]=useState('qwen'),[sample,SA]=useState<Item|null>(null),[transcript,TR]=useState(''),[basis,BS]=useState('self'),[scope,SC]=useState(''),[consent,CO]=useState(false),[recording,REC]=useState(false);
 const [devices,D]=useState<MediaDeviceInfo[]>([]),[sink,SK]=useState(''),[edit,EDIT]=useState<Item|null>(null),[projects,PJ]=useState<Item[]>([]);
 const audio=useRef<HTMLAudioElement>(null), recorder=useRef<MediaRecorder|null>(null),stream=useRef<MediaStream|null>(null),timer=useRef<number|undefined>(undefined),sendAt=useRef(new Map<string,number>());
 const [theme,THEME]=useState(savedTheme),[language,LANG]=useState('es'),[mode,MODE]=useState('complete'),[pause,PAUSE]=useState(.15),[normalize,NORM]=useState(false),[cache,CACHE]=useState(false),[dictionary,DICT]=useState<Item[]>([]),[applyDictionary,APPLY]=useState(true),[autoPlay,AUTO]=useState(false),[audioFile,setAudioFile]=useState<{id:string;url:string;blob:Blob}>(),[filterLanguage,FILTER]=useState(''),[favorites,FAVS]=useState(false),[trimStart,TS]=useState(0),[trimEnd,TE]=useState(3),[trimNormalize,TN]=useState(false),[budget,BUDGET]=useState<Item>({});
 const [reading,READING]=useState<Item>(readingDefaults),[readingPlan,PLAN]=useState<Item|null>(null);
 const quoted=true;
 const [sentenceIndex,setSentenceIndex]=useState(0);
 const [variation,setVariation]=useState<number>();
 const restoringVoice=useRef<string|null>(null);
 function restoreDraft(d:Draft,library=voices,folders=projects){
   const found=library.find(v=>v.id===d.voiceId&&!v.archived&&v.status!=='revoked');
   const target=folders.some(p=>p.id===d.project)?d.project:'';
   restoringVoice.current=found?.id||'';
   X(d.text);PLAN(null);VI(restoringVoice.current!);PR(target);P(d.profile);
   LANG(d.language);SP(d.speed);PAUSE(d.pause);MODE(d.mode);
   NORM(d.normalize);CACHE(d.cache);APPLY(d.applyDictionary);setVariation(d.variation);
   READING({...readingDefaults,...d.reading});setSentenceIndex(d.sentenceIndex);
   if(!found)N('La voz del borrador ya no está disponible. Elige una voz antes de generar.');
   else if(d.project&&!target)N('El proyecto del borrador ya no está disponible. Puedes elegir otro.');
 }
 const drafts=useStudioDraft(auth,{text,voiceId,project,sentenceIndex,profile,language,mode,speed,pause,variation,
   normalize,cache,applyDictionary,reading},restoreDraft,()=>{changeText('');setSentenceIndex(0)});
 const selected=auth?availableAudio(selectedRequest?.id,jobs)??null:null;
 const audioSrc=audioFile?.id===selected?.id?audioFile?.url:undefined;
 const playerEpoch=useRef(0),stopped=useRef(false);
 const probe=useAudioProbe(audio,(event,elapsed)=>telemetry(event,selected,elapsed));
 useEffect(()=>{const native=(event:Event)=>{if(!(event.target instanceof HTMLAudioElement))return;document.querySelectorAll('audio').forEach(a=>{if(a!==event.target)a.pause()});window.dispatchEvent(new CustomEvent('avs-player-owner',{detail:'native'}))};const owner=(event:Event)=>{if((event as CustomEvent).detail==='sentence')document.querySelectorAll('audio').forEach(a=>a.pause())};document.addEventListener('play',native,true);window.addEventListener('avs-player-owner',owner);return()=>{document.removeEventListener('play',native,true);window.removeEventListener('avs-player-owner',owner)}},[]);
 useEffect(()=>{document.documentElement.dataset.theme=theme;try{localStorage.setItem('avs-theme',theme)}catch{/* Storage may be disabled. */}},[theme]);
 const voice=voices.find(v=>v.id===voiceId), engine=engines.find(e=>e.id===voice?.engine_id), active=jobs.find(j=>j.id===current);
 const jobSettings={...reading,...(variation!==undefined?{variation}:{}),interpret_quoted_emotions:quoted,emotion_fallback:'reject',apply_dictionary:applyDictionary,profile,language,speed:engine?.speed&&(mode==='complete'||engine.id==='piper')?speed:1,delivery_mode:mode,pause_seconds:pause,normalize,use_cache:cache,pronunciations:applyDictionary?dictionary:[]};
 const previewKey=JSON.stringify({text,voice_id:voiceId,settings:jobSettings});
 const ready=!!readingPlan?.ready && readingPlan.previewKey===previewKey;
 const pendingEmotion=readingPlan?.previewKey===previewKey && !!readingPlan?.generation_blockers?.some((b:Item)=>b.code==='unsupported_style') && !readingPlan?.ambiguities?.some((a:Item)=>!a.resolved);
 const available=voices.filter(v=>!v.archived&&v.status!=='revoked');
 const otherVariant=voice?.engine_id==='qwen_cpp'&&voice.origin==='reference_clone'&&voice.sample_id
  ?available.find(v=>v.status==='available'&&v.engine_id===voice.engine_id&&v.origin===voice.origin&&v.sample_id===voice.sample_id
    &&v.model===(voice.model==='qwen-talker-0.6b-base-Q8_0.gguf'?'qwen-talker-0.6b-base-Q4_K_M.gguf':voice.model==='qwen-talker-0.6b-base-Q4_K_M.gguf'?'qwen-talker-0.6b-base-Q8_0.gguf':null))
  :undefined;
 function disconnected(e:unknown){
   if(!(e instanceof ConnectionError))return;
   T('');setConnection(e.state);
 }
 async function action(fn:()=>Promise<any>){B(true);E('');N('');try{return await fn()}catch(e){disconnected(e);E((e as Error).message)}finally{B(false)}}
 async function refresh(){
   const {voices:v,engines:e,jobs:j,health:h,metrics:m,settings:s,projects:p}=await readStudio();
   V(v);G(e);J(j);H(h);M(m);SS(s);PJ(p);
   if(!sessionLoaded.current){
     sessionLoaded.current=true;
     if(!drafts.resume(d=>restoreDraft(d,v,p))){
       const defaults=await api('/studio/reading-settings').catch(()=>null);
       if(defaults){READING(defaults.settings);APPLY(defaults.settings.apply_dictionary)}
       VI(old=>old||(location.search.includes('studio=1')&&v.find((x:Item)=>x.origin==='reference_clone'&&x.status==='available'&&!x.archived&&x.model?.includes('Q8'))?.id)||v.find((x:Item)=>x.is_default)?.id||v[0]?.id||'')
     }
   }
   setConnection('online');
   api('/budget').then(BUDGET).catch(()=>{});
   api('/pronunciations').then(r=>DICT(r.entries)).catch(()=>{});
 }
 async function reconnect(){
   try {await refresh()}
   catch(e){setConnection(e instanceof ConnectionError?e.state:'offline');throw e}
 }
 useEffect(()=>{reconnect().catch(()=>{});return()=>{stream.current?.getTracks().forEach(t=>t.stop());window.clearTimeout(timer.current)}},[]);
 useEffect(()=>{
   if(!auth)return;
   let live=true,pending=false;
   const poll=async()=>{
     if(pending)return;
     pending=true;
     try {const next=await api('/jobs');if(live)J(next)}
     catch(e){if(live){disconnected(e);E((e as Error).message)}}
     finally{pending=false}
   };
   const id=window.setInterval(poll,current&&active&&!terminal(active)?450:6000);
   return()=>{live=false;window.clearInterval(id)};
 },[auth,current,active?.status]);
 useEffect(()=>{if(active?.status==='completed'){telemetry('generation_received',active);if(!['sentence','progressive'].includes(active.settings?.delivery_mode))SEL(active)}},[active?.status,active?.id]);
 const lastVoice=useRef<Item|undefined>(undefined);
 useEffect(()=>{
  const previous=lastVoice.current;
  lastVoice.current=voice;
  const restored=restoringVoice.current;
  restoringVoice.current=null;
  if(restored===voiceId)return;
  if(voice?.engine_id==='qwen_cpp'&&previous?.engine_id==='qwen_cpp'&&voice.sample_id&&voice.sample_id===previous.sample_id){
   if(!voice.languages?.includes(language))LANG(voice.languages?.[0]||'es');
   return;
  }
  SP(1);P(voice?.engine_id==='piper'?'fast':'conversation');PAUSE(voice?.engine_id==='piper'?.15:0);
  LANG(voice?.languages?.[0]||'es');if(voice?.engine_id!=='piper')MODE('complete');
 },[voiceId,voice?.engine_id]);
 useEffect(()=>{if(mode!=='complete'){NORM(false);CACHE(false);if(voice?.engine_id!=='piper')SP(1)}},[mode]);
 useEffect(()=>{if(sample){TS(0);TE(Math.min(30,sample.duration_seconds))}},[sample?.id]);
 useEffect(()=>{const controller=new AbortController();const turn=++playerEpoch.current;let url:string|undefined;audio.current?.pause();probe.reset();PLAY(false);if(!selected){setAudioFile(undefined);return()=>controller.abort()}PS('Recibiendo audio');void(async()=>{try{const r=await fetch('/api/v1/jobs/'+selected.id+'/audio',{signal:controller.signal});if(!r.ok)throw Error('Audio no disponible');const reader=r.body!.getReader(),parts:Uint8Array[]=[];let size=0;while(true){const chunk=await reader.read();if(chunk.done)break;if(!parts.length)telemetry('first_byte',selected);size+=chunk.value.length;if(size>128*1024*1024)throw Error('El audio supera el límite');parts.push(chunk.value)}if(turn!==playerEpoch.current)return;const blob=new Blob(parts as BlobPart[],{type:'audio/wav'});url=URL.createObjectURL(blob);setAudioFile({id:selected.id,url,blob});PS('Listo para reproducir')}catch(e){if(!controller.signal.aborted){E((e as Error).message);PS('Error')}}})();return()=>{controller.abort();if(url)URL.revokeObjectURL(url)}},[selected?.id]);
 useEffect(()=>{
   if(!auth)return;
   let live=true;
   const id=window.setInterval(()=>api('/health').then(h=>{if(live)H(h)}).catch(e=>{if(live)disconnected(e)}),5000);
   return()=>{live=false;window.clearInterval(id)};
 },[auth]);
 function telemetry(event:string,job:Item|null=selected,elapsed?:number){if(!job)return;void api('/playback-events','POST',{job_id:job.id,event,origin:'studio',client_elapsed_ms:elapsed??(sendAt.current.has(job.id)?performance.now()-sendAt.current.get(job.id)!:null)}).catch(()=>{})}
 function stop(){window.dispatchEvent(new CustomEvent('avs-player-owner',{detail:'native'}));stopped.current=true;probe.markStop();audio.current?.pause();if(audio.current)audio.current.currentTime=0;PLAY(false);PS('Detenido');telemetry('stopped')}
 function changeText(value:string){
  X(value);PLAN(null);READING(s=>({...s,ambiguity_choices:{},reading_overrides:[]}));
 }
 function trackJob(job:Item,start:number){
  sendAt.current.set(job.id,start);J(old=>[job,...old.filter(item=>item.id!==job.id)]);C(job.id);
 }
 async function generate(e:FormEvent,neutral=false,effects=false){
  e.preventDefault();
  if(((neutral||effects)?!pendingEmotion:!ready)||busy||active&&!terminal(active))return;
  stop();void probe.resume();SEL(null);
  await action(async()=>{
   const start=performance.now();
   const settings=effects?{...jobSettings,emotion_fallback:'effects',delivery_mode:'complete'}:neutral?{...jobSettings,emotion_fallback:'neutral'}:jobSettings;
   const job=await api('/jobs','POST',{text,voice_id:voiceId,project_id:project||null,settings,request_id:crypto.randomUUID()});
   trackJob(job,start);
  });
 }
 async function previewSentence(){
   const sentence=readingPlan?.sentences?.[sentenceIndex];
   if(!sentence?.effective_style||!readingPlan||readingPlan.previewKey!==previewKey||busy)return;
   await action(async()=>{
     const spoken=Array.from<string>(readingPlan.spoken_text).slice(sentence.spoken_start,sentence.spoken_end).join('').trim();
     const intensity=sentence.effective_intensity;
     const sampleText=intensity?'[emocion='+sentence.effective_style+' intensidad='+intensity+']'+spoken+'[/emocion]':spoken;
     const options={...jobSettings,delivery_mode:'complete',style:sentence.effective_style,reading_mode:'literal',apply_dictionary:false,
       pronunciations:[],reading_overrides:[],ambiguity_choices:{},commands_enabled:false};
     const sample={text:sampleText,voice_id:voiceId,settings:options};
     const check=await api('/speech/preview','POST',sample);
     if(!check.ready||check.spoken_text.trim()!==spoken||check.segments.some((p:Item)=>p.style!==sentence.effective_style||p.intensity!==intensity))
       throw Error('La lectura aislada cambiaría la oración. Verifica el texto y sus etiquetas antes de generar.');
     stop();void probe.resume();SEL(null);
     const start=performance.now();
     const job=await api('/jobs','POST',{...sample,request_id:crypto.randomUUID(),project_id:project||null});
     trackJob(job,start);
   });
 }
 function followSentence(editor:HTMLTextAreaElement){
  const start=Array.from(editor.value.slice(0,editor.selectionStart)).length;
  const end=Array.from(editor.value.slice(0,editor.selectionEnd)).length;
  const sentence=readingPlan?.sentences?.find((s:Sentence)=>s.original_start<=start&&end<=s.original_end);
  if(sentence)setSentenceIndex(sentence.seq);
 }
 function openRevision(){
   const details=document.querySelector<HTMLDetailsElement>('#segment-revision');
   if(details){details.open=true;details.scrollIntoView({block:'center'});details.querySelector('summary')?.focus()}
 }
 async function revise(segmentId:number,correction:Item){
  if(!selected?.can_revise_segments||busy||active&&!terminal(active))return;
  const parent=selected;
  await action(async()=>{
   const start=performance.now();
   const job=await api('/jobs/'+parent.id+'/revisions','POST',{segment_id:segmentId,reading_overrides:[correction],request_id:crypto.randomUUID()});
   stop();SEL(null);trackJob(job,start);
  });
 }
 async function regenerate(){
  if(!selected)return;
  const previous=selected;stop();SEL(null);
  await action(async()=>{
   const start=performance.now();
   const job=await api('/jobs','POST',{text:previous.text,voice_id:previous.voice_id,project_id:previous.project_id,settings:{...previous.settings,use_cache:false},request_id:crypto.randomUUID()});
   trackJob(job,start);changeText(previous.text);VI(previous.voice_id);MODE(previous.settings.delivery_mode||'complete');S(0);
  });
 }
 async function patch(v:Item,b:Item){await api('/voices/'+v.id,'PATCH',b);V(await api('/voices'))}
 async function upload(f:File){await action(async()=>{const fd=new FormData();fd.append('file',f);SA(await api('/samples','POST',fd))})}
 async function record(){await action(async()=>{stream.current=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:false,autoGainControl:false}});const r=new MediaRecorder(stream.current);recorder.current=r;const chunks:Blob[]=[];r.ondataavailable=e=>chunks.push(e.data);r.onstop=async()=>{window.clearTimeout(timer.current);stream.current?.getTracks().forEach(t=>t.stop());REC(false);try{const ac=new AudioContext();const decoded=await ac.decodeAudioData(await new Blob(chunks).arrayBuffer());await ac.close();await upload(wavFile(decoded))}catch(e){E('No se pudo convertir la grabación. Suba un WAV de 3–60 segundos.')}};r.start();REC(true);timer.current=window.setTimeout(()=>{if(r.state==='recording')r.stop()},45000)})}
 const explanations=['Escribe, elige una voz y escucha.','Voces con identidad y procedencia claras.','Una muestra autorizada es el punto de partida.','Cada generación conserva su texto y configuración.','Evidencias reales, con sus límites a la vista.','El servicio de voz, al alcance de tu asistente.','Tu instalación y tus datos, bajo control.','Tu espacio para crear, escuchar y revisar.','Organiza tus ideas y sus audios.','Modelos instalados y recursos observados.','Escucha una frase y compara sus interpretaciones.'];
 return <div className="shell"><aside inert={!auth} className="sidebar"><a href="#" className="brand" onClick={()=>S(0)}><span className="brand-icon">V</span><span>VOZ IA<small>ESTUDIO</small></span></a><p className="nav-label">ESPACIO DE TRABAJO</p><nav>{navigation.map(i=><button key={titles[i]} className={section===i?'nav active':'nav'} onClick={()=>S(i)} aria-current={section===i?'page':undefined}><span aria-hidden="true">{icons[i]}</span>{titles[i]}</button>)}</nav><div className="sidebar-bottom"><span className={auth?'dot online':'dot'}/><span>{auth?'Estudio conectado':connection==='offline'?'Sin conexión':connection==='login'?'Sin sesión':'Conectando…'}<small>Instalación personal · local</small></span></div></aside>
 <main inert={!auth}><header className="topbar"><span>Estudio <span className="slash">/</span> {titles[section]}</span><div className="actions"><button className="quiet" aria-label="Cambiar tema" onClick={()=>THEME(theme==='dark'?'light':'dark')}>{theme==='dark'?'Modo claro':'Modo oscuro'}</button><button className="quiet" onClick={()=>action(refresh)}>Actualizar</button></div></header><div className="workspace"><div className="heading"><div><div className="eyebrow">TU ESPACIO DE VOZ</div><h1>{titles[section]}</h1><p>{explanations[section]}</p></div><span className="badge">LOCAL</span></div>
 {error&&<div role="alert" className="alert error">{error}<button className="quiet" onClick={()=>E('')}>Cerrar</button></div>}{notice&&<div role="status" className="alert">{notice}</div>}
 {section===7&&<><section className="panel welcome"><div className="eyebrow">CREA CON TU PROPIA PLATAFORMA</div><h2>Una idea. Muchas voces.</h2><p>Escribe en español o inglés, elige una voz local y convierte tu texto en audio.</p><div className="actions"><button className="primary" onClick={()=>S(0)}>Crear un audio</button><button className="secondary" onClick={()=>S(1)}>Explorar voces</button></div></section><div className="metric-grid">{[['Voces instaladas',voices.filter(v=>v.status==='available'&&!v.archived).length],['Audios guardados',jobs.filter(j=>j.status==='completed'&&!j.audio_missing).length],['Proyectos',projects.length],['Intentos disponibles',budget.development_remaining??'Sin consultar']].map(([label,value])=><div className="panel metric" key={label}><span>{label}</span><strong>{value}</strong></div>)}</div><p className="note">La calidad premium y la semejanza requieren evaluación humana. Aquí se muestran datos observados, sin puntuaciones inventadas.</p></>}
 {section===8&&<section className="panel"><h2>Tus proyectos</h2><button className="primary" onClick={()=>{const name=prompt('Nombre del proyecto');if(name)action(async()=>{await api('/projects','POST',{name});await refresh()})}}>Nuevo proyecto</button><div className="project-grid">{projects.map(p=><article key={p.id}><h3>{p.name}</h3><p>{jobs.filter(j=>j.project_id===p.id).length} generaciones</p><button className="secondary" onClick={()=>{PR(p.id);S(0)}}>Crear audio en este proyecto</button><button className="quiet" onClick={()=>{Q(p.name);S(3)}}>Ver historial del proyecto</button></article>)}</div></section>}
 {section===9&&<EnginesPanel api={api} health={health} engines={engines} onRefresh={refresh}/>}
 {section===0&&drafts.bar}
 {auth&&section===10&&<VoiceAudition jobs={jobs} api={api}/>}
 {(section===3)&&selected&&<StudioReview api={api} key={selected.id} job={selected} edit={()=>{S(0);requestAnimationFrame(openRevision)}}/>}
 {section===0&&<><form className="studio" onSubmit={generate}><section className="panel editor"><div className="panel-heading"><h2>Tu texto</h2><span className="muted">{language==='en'?'Inglés':'Español'} · {voice?.engine_id}</span></div><label className="sr-only" htmlFor="text">Texto para convertir en voz</label><div className="script-options"><span className="muted">Las etiquetas de emoción se excluyen de la lectura.</span><EmotionExamples/></div><textarea id="text" className="script" onSelect={e=>followSentence(e.currentTarget)} placeholder="Escribe algo que merezca ser escuchado…" value={text} onChange={e=>changeText(e.target.value)} maxLength={5000} required/><div className="editor-meta"><span>{text.trim()?text.trim().split(/\s+/).length:0} palabras · {text.length}/5000 caracteres</span><button className="quiet" type="button" onClick={()=>changeText('')}>Limpiar</button></div><Readiness api={api} onBalance={value=>{BUDGET(old=>({...old,...value}));N('Saldo actualizado. Elige cómo generar tu audio.')}} switchVariant={otherVariant?()=>{PLAN(null);VI(otherVariant.id)}:undefined} short={readingPlan?.compact_cpu} voice={voice} parts={readingPlan?.segments?.length||0} cache={cache}/>
 {readingPlan?.previewKey===previewKey&&readingPlan?.sentences?.length>0&&<div className="preview-line">
 <label className="field"><span>Previsualización por oración</span><select value={sentenceIndex} onChange={e=>setSentenceIndex(Number(e.target.value))}>{readingPlan.sentences.map((s:Item)=><option key={s.seq} value={s.seq}>{s.seq+1}. {s.text?.slice(0,75)}</option>)}</select></label>
 <button type="button" className="secondary" disabled={busy||!!active&&!terminal(active)||!readingPlan.sentences[sentenceIndex]?.effective_style||readingPlan.ambiguities.some((a:Item)=>!a.resolved)} onClick={previewSentence}>Generar solo esta oración</button>
 <small>Guarda un clip en el historial y reserva los intentos de la oración.</small></div>}
 <div className="generate-bar"><div><strong>{voice?.name||'Selecciona una voz'}</strong><small>WAV nativo · {mode==='progressive'?'audio progresivo':mode==='sentence'?'generación por frases':'archivo completo'}</small></div><button className="primary" disabled={busy||!voiceId||!ready||!!active&&!terminal(active)}>Generar voz</button>{pendingEmotion&&<div className="neutral-choice"><strong>Faltan referencias para las emociones de tu texto.</strong>
 <p>{voice?.engine_id==='piper'?'Esta voz de catálogo solo sintetiza en neutro. ':''}Puedes aplicar efectos de entonación, ritmo y timbre a las oraciones etiquetadas. Se conserva la voz elegida y se genera un archivo completo. Los efectos no equivalen a una actuación grabada.</p>
 <div className="actions">
 {['piper','qwen_cpp'].includes(voice?.engine_id)&&<button type="button" className="primary" disabled={busy||!!active&&!terminal(active)} onClick={e=>void generate(e,false,true)}>Generar con efectos locales</button>}
 {voice?.engine_id==='piper'&&voices.filter(v=>v.origin==='reference_clone'&&v.status==='available'&&!v.archived&&v.engine_id==='qwen_cpp'&&v.model?.includes('Q4')).map(v=><button key={v.id} type="button" className="secondary" onClick={()=>{PLAN(null);VI(v.id);if(profile==='fast')P('conversation');MODE('complete')}}>Usar mi clon Q4 · {v.name}</button>)}
 </div><button type="button" className="secondary" disabled={busy||!!active&&!terminal(active)} onClick={e=>void generate(e,true)}>Generar esta vez en neutro</button></div>}</div>{active&&<div className="job-progress" role="status"><span>{names[active.status]}</span>{!terminal(active)&&<button type="button" className="secondary" onClick={()=>action(async()=>{stop();await api('/jobs/'+active.id+'/cancel','POST');await refresh()})}>Cancelar generación</button>}{active.error&&<p className="error-text">{active.error.message}</p>}</div>}</section>
 <aside className="panel controls"><h2>Voz e idioma</h2><Field label="Motor"><select value={voice?.engine_id||''} onChange={e=>{const next=available.find(v=>v.engine_id===e.target.value);if(next)VI(next.id)}}>{engines.filter(e=>e.available).map(e=><option key={e.id} value={e.id} disabled={!available.some(v=>v.engine_id===e.id)}>{e.name}</option>)}</select></Field><Field label="Voz"><select value={voiceId} onChange={e=>VI(e.target.value)}>{!voiceId&&<option value="" disabled>Selecciona una voz</option>}{available.map(v=><option key={v.id} value={v.id}>{v.name}</option>)}</select></Field><div className="voice-mini"><span className="avatar">{voice?.name?.[0]||'a'}</span><div><strong>{voice?.name||'Sin voz instalada'}</strong><small>{voice?.accent_declared||'Acento sin declarar'}</small></div></div><Field label="Idioma"><select value={language} onChange={e=>LANG(e.target.value)}>{(voice?.languages||['es']).map((l:string)=><option key={l} value={l}>{l==='en'?'Inglés':'Español'}</option>)}</select></Field><Field label="Estilo narrativo"><select value={reading.style} onChange={e=>{PLAN(null);READING({...reading,style:e.target.value})}}>{Object.entries(styleLabels).map(([key,label])=><option value={key} key={key}>{label}</option>)}</select></Field>
 <Field label={'Naturalidad · variación '+(variation?.toFixed(2)??'del motor')}><input type="range" min=".1" max="1" step=".05" value={variation??.7} onChange={e=>setVariation(+e.target.value)}/></Field>
 <small>Controla la variación de la síntesis. Escucha el resultado para valorar su naturalidad.</small>
 {variation!==undefined&&<button className="quiet" type="button" onClick={()=>setVariation(undefined)}>Restaurar variación</button>}
 <details className="engine-settings"><summary>Ajustes avanzados de generación</summary><Field label="Perfil"><select value={profile} onChange={e=>P(e.target.value)}><option value="fast" disabled={voice?.engine_id!=='piper'}>Rápido · Piper</option><option value="premium" disabled={!voice?.premium_verified}>Premium · pendiente de evaluación</option><option value="conversation">Conversación · voz seleccionada</option><option value="studio">Estudio · configuración manual</option></select></Field>
 <Field label="Entrega"><select value={mode} onChange={e=>MODE(e.target.value)}><option value="complete">Archivo completo</option><option value="sentence" disabled={voice?.engine_id!=='piper'}>Generación por frases</option><option value="progressive" disabled={voice?.engine_id!=='qwen_cpp'}>Audio progresivo · Qwen GGUF</option></select></Field><Field label={'Velocidad · '+speed.toFixed(2)+'×'}><input type="range" min={engine?.id==='piper'?.5:.8} max={engine?.id==='piper'?2:1.25} step=".05" value={speed} disabled={!engine?.speed||mode!=='complete'&&engine?.id!=='piper'} onChange={e=>SP(+e.target.value)}/></Field><Field label="Proyecto"><select value={project} onChange={e=>PR(e.target.value)}><option value="">Sin proyecto</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></Field><Field label={'Pausa entre frases · '+pause.toFixed(2)+' s'}><input type="range" min="0" max="1" step=".05" value={pause} disabled={!engine?.pauses} onChange={e=>PAUSE(+e.target.value)}/></Field><label className="check"><input type="checkbox" checked={normalize} disabled={mode!=='complete'} onChange={e=>NORM(e.target.checked)}/>Normalizar volumen · conserva original</label><label className="check"><input type="checkbox" checked={cache} disabled={mode!=='complete'} onChange={e=>CACHE(e.target.checked)}/>Reutilizar caché privada</label><label className="check"><input type="checkbox" checked={applyDictionary} onChange={e=>APPLY(e.target.checked)}/>Aplicar diccionario guardado</label><p className="note">Qwen ajusta la velocidad en archivo completo y mantiene el tono. La entrega progresiva usa el ritmo original. </p></details></aside></form>{active&&!active.audio_missing&&!['failed','cancelled'].includes(active.status)&&['sentence','progressive'].includes(active.settings?.delivery_mode)&&<SentencePlayer key={active.id} job={active} requestStart={sendAt.current.get(active.id)||performance.now()} api={api}/>}{selected&&<StudioReview api={api} key={selected.id} job={selected} edit={openRevision}/>}<ReadingControls api={api} text={text} voiceId={voiceId} settings={{...reading,apply_dictionary:applyDictionary}} jobSettings={jobSettings} onChange={r=>{READING(r);APPLY(r.apply_dictionary)}} onPlan={PLAN} onText={changeText} selection={sentenceIndex} onSelect={setSentenceIndex}/>{selected&&<SegmentRevision key={selected.id} job={selected} disabled={busy||!!active&&!terminal(active)} onSubmit={revise}/>}<Waveform src={audioSrc} blob={audioSrc?audioFile?.blob:undefined}/></>}
 {section===1&&<><div className="toolbar"><input aria-label="Buscar voces" placeholder="Buscar nombre, motor o etiqueta…" value={query} onChange={e=>Q(e.target.value)}/><label className="field compact"><span>Idioma de las voces</span><select value={filterLanguage} onChange={e=>FILTER(e.target.value)}><option value="">Todos los idiomas</option><option value="es">Español</option><option value="en">Inglés</option></select></label><label className="check"><input type="checkbox" checked={favorites} onChange={e=>FAVS(e.target.checked)}/>Solo favoritas</label><label className="check"><input type="checkbox" checked={archived} onChange={e=>AR(e.target.checked)}/>Ver archivadas</label><button className="primary" onClick={()=>S(2)}>Crear voz</button></div><div className="voice-grid">{voices.filter(v=>(archived||!v.archived)&&(!filterLanguage||v.languages.includes(filterLanguage))&&(!favorites||v.favorite)&&[v.name,v.engine_id,...v.tags].join(' ').toLowerCase().includes(query.toLowerCase())).map(v=><article className="panel voice-card" key={v.id}><div className="voice-top"><span className="avatar">{v.name[0]}</span><button className={'favorite '+(v.favorite?'chosen':'')} aria-label={v.favorite?'Quitar favorito':'Marcar favorito'} onClick={()=>action(()=>patch(v,{favorite:!v.favorite}))}>{v.favorite?'★':'☆'}</button></div><h2>{v.name}</h2><p className="muted">{v.engine_id} · {names[v.status]}</p><p className="muted">{v.description||'Voz preconfigurada local'}</p><details><summary>Identidad y licencia</summary><small>ID: {v.id}<br/>Modelo: {v.model}<br/>Versión: {v.version}<br/>{v.permissions?.license||'Consulte la ficha de procedencia'}<br/>Origen: {v.origin}</small></details><div className="tags">{[...(v.is_default?['Predeterminada']:[]),...v.tags].map((t:string)=><span className="tag" key={t}>{t}</span>)}</div><p className="muted">{v.accent_declared||'Acento declarado pendiente'}<br/>Acento evaluado: {v.accent_evaluated||'pendiente'}</p><div className="actions"><button className="secondary" disabled={v.archived||v.status==='revoked'} onClick={()=>{VI(v.id);S(0)}}>Usar voz</button><button className="quiet" onClick={()=>EDIT({...v,tagsText:v.tags.join(', ')})}>Editar</button>{v.preview_job_id&&<button className="quiet" onClick={()=>SEL(jobs.find(j=>j.id===v.preview_job_id)||null)}>Escuchar muestra</button>}</div><div className="actions"><button className="quiet" onClick={()=>action(()=>patch(v,{archived:!v.archived}))}>{v.archived?'Restaurar':'Archivar'}</button>{!v.is_default&&<button className="quiet" disabled={v.archived||v.status==='revoked'} onClick={()=>action(()=>patch(v,{is_default:true}))}>Predeterminada</button>}{v.origin!=='preset'&&<button className="danger" onClick={()=>{if(confirm('¿Revocar esta voz y eliminar sus muestras y audios derivados?'))action(async()=>{const result=await api('/voices/'+v.id+'/revoke','POST');if(result.affected_voice_ids?.includes(selected?.voice_id)){stop();SEL(null)}await refresh();N(result.external_copies_notice||'Voz revocada.')})}}>Revocar</button>}</div></article>)}</div></>}
 {section===2&&<div className="two-column"><section className="panel"><h2>La muestra original</h2><p className="muted">Graba tu voz natural en una habitación silenciosa, sin música ni efectos y con distintas entonaciones. Una sola persona, de 3 a 60 segundos. WAV, FLAC u Ogg; máximo 20 MB.</p><div className="upload"><span className="record-icon">♩</span><h3>{sample?'Muestra recibida':'Empieza con tu voz'}</h3><label className="secondary file-button">Seleccionar archivo<input type="file" accept=".wav,.flac,.ogg" disabled={busy||recording} onChange={e=>{if(e.target.files?.[0])upload(e.target.files[0])}}/></label><button className={recording?'danger':'quiet'} disabled={busy&&!recording} onClick={()=>recording?recorder.current?.stop():record()}>{recording?'Detener grabación':'Grabar con micrófono'}</button><small>La grabación se convierte a WAV sin filtros de limpieza.</small></div>{sample&&<div><audio controls aria-label="Muestra seleccionada" src={'/api/v1/samples/'+sample.id+'/audio'}/><details><summary>Escuchar original sin procesar</summary><audio controls src={'/api/v1/samples/'+sample.id+'/original'}/></details><Waveform src={'/api/v1/samples/'+sample.id+'/audio'}/><div className="two-column"><Field label="Inicio del fragmento (s)"><input type="number" min="0" step=".1" value={trimStart} onChange={e=>TS(+e.target.value)}/></Field><Field label="Fin del fragmento (s)"><input type="number" min="3" step=".1" value={trimEnd} onChange={e=>TE(+e.target.value)}/></Field></div><label className="check"><input type="checkbox" checked={trimNormalize} onChange={e=>TN(e.target.checked)}/>Normalizar fragmento sin sobrescribir el original</label><button className="secondary" onClick={()=>action(async()=>{SA(await api('/samples/'+sample.id+'/process','POST',{start_seconds:trimStart,end_seconds:trimEnd,normalize:trimNormalize}))})}>Usar fragmento seleccionado</button><p>{show(sample.duration_seconds,' s')} · {sample.sample_rate} Hz</p>{sample.warnings?.map((w:string)=><p className="note" key={w}>{w}</p>)}<button className="quiet" onClick={()=>action(async()=>{await api('/samples/'+sample.id,'DELETE');SA(null)})}>Eliminar muestra</button></div>}<p className="note">Para usar solo las características de la voz, deja la transcripción vacía. Si la completas, debe coincidir exactamente con el fragmento seleccionado.</p><Field label="Transcripción exacta (opcional)"><textarea value={transcript} onChange={e=>TR(e.target.value)} rows={4}/></Field></section><form className="panel" onSubmit={e=>{e.preventDefault();action(async()=>{await api('/voices','POST',{name:cloneName,engine_id:cloneEngine,sample_id:sample?.id,transcript,consent:{basis,scope,confirmed:consent}});await refresh();S(1);N('Referencia creada. Genere una frase nueva para verificarla.');SA(null);CO(false)})}}><h2>Identidad y autorización</h2><Field label="Nombre de la voz"><input value={cloneName} onChange={e=>CN(e.target.value)} required maxLength={80}/></Field><Field label="Motor de clonación"><select value={cloneEngine} onChange={e=>CE(e.target.value)}>{engines.filter(e=>e.cloning).map(e=><option key={e.id} value={e.id}>{e.name}{e.available?'':' · Falta instalar'}</option>)}</select></Field><p className="note">La transcripción activa el modo ICL; sin ella se usa solo la identidad vocal. La primera generación se vigila según recursos disponibles. Guardar la referencia no acredita calidad ni semejanza.</p><Field label="Titular de la voz"><select value={basis} onChange={e=>BS(e.target.value)}><option value="self">Es mi propia voz</option><option value="authorized">Tengo autorización del titular</option></select></Field><Field label="Alcance y límites del permiso"><textarea rows={3} value={scope} onChange={e=>SC(e.target.value)} required/></Field><label className="check consent"><input type="checkbox" checked={consent} onChange={e=>CO(e.target.checked)} required/>Confirmo el permiso y sé que puedo revocar la voz y eliminar sus derivados.</label><button className="primary full" disabled={busy||!sample||!consent||!engines.find(e=>e.id===cloneEngine)?.available}>Crear referencia de voz</button></form></div>}
 {section===3&&<><div className="toolbar"><input aria-label="Buscar historial" placeholder="Buscar texto o proyecto…" value={query} onChange={e=>Q(e.target.value)}/><button className="secondary" onClick={()=>{const name=prompt('Nombre del proyecto');if(name)action(async()=>{await api('/projects','POST',{name});PJ(await api('/projects'))})}}>Nuevo proyecto</button></div><div className="project-list">{projects.map(p=><span className="tag" key={p.id}>{p.name}<button className="quiet" aria-label={'Eliminar proyecto '+p.name} onClick={()=>action(async()=>{await api('/projects/'+p.id,'DELETE');await refresh()})}>×</button></span>)}</div><div className="panel history">{jobs.filter(j=>(j.text+' '+(projects.find(p=>p.id===j.project_id)?.name||'')).toLowerCase().includes(query.toLowerCase())).map(j=><article key={j.id}><span className="history-icon">◉</span><div className="history-text"><h3>{j.text}</h3>{j.revision&&<small>Revisión del audio {j.revision.parent_job_id.slice(0,8)} ? fragmento {j.revision.segment_id+1} regenerado ? {j.revision.reused_segments.length} reutilizados</small>}<small>{j.voice_snapshot?.name} · {new Date(j.created_at).toLocaleString('es-CO')} · {names[j.status]}</small>{j.result&&<small>{show(j.result.duration_seconds,' s de audio')} · {show(j.result.generation_ms,' ms generación')} · coste sin medir</small>}{j.error&&<p className="error-text">{j.error.message}</p>}{j.audio_missing&&<p className="error-text">Archivo ausente</p>}</div><div className="actions">{j.status==='completed'&&!j.audio_missing&&<button className="secondary" onClick={()=>{SEL(j);requestAnimationFrame(()=>document.querySelector('.studio-review')?.scrollIntoView({block:'start'}))}}>Escuchar</button>}{j.can_revise_segments&&<button className="quiet" onClick={()=>{SEL(j);S(0);requestAnimationFrame(()=>{const details=document.querySelector<HTMLDetailsElement>('#segment-revision');if(details){details.open=true;details.querySelector('summary')?.focus()}})}}>Corregir fragmento</button>}<button className="quiet" onClick={()=>{changeText(j.text);VI(j.voice_id);S(0)}}>Reutilizar</button><button className="quiet" onClick={()=>{if(confirm('¿Eliminar este trabajo y su audio?'))action(async()=>{await api('/jobs/'+j.id,'DELETE');await refresh()})}}>Eliminar</button></div></article>)}{!jobs.length&&<div className="empty">Tu primera generación aparecerá aquí.</div>}</div></>}
 {section===4&&<><div className="metric-grid">{[['Nivel',metrics.level||'L0'],['Cumplimiento',show(metrics.scores?.global?.verified_compliance_pct,'%')],['RAM del trabajador',show(metrics.performance?.peak_ram_mb,' MB')],['Naturalidad humana',show(metrics.human_quality?.naturalness?.mean,' / 5')]].map(([k,v])=><article className="panel metric" key={k}><span>{k}</span><strong>{v}</strong></article>)}</div><section className="panel"><h2>Lo medido y lo pendiente</h2><p>Los datos pertenecen al informe de evaluación guardado. No se actualizan como un contador de uso del estudio.</p><div className="facts"><p>Solicitudes observadas <strong>{show(metrics.reliability?.unique_requests)}</strong></p><p>Éxito observado <strong>{show(metrics.reliability?.observed_success_rate_pct,'%')}</strong></p><p>Coste facturado <strong>{show(metrics.costs?.measured_provider_cost,' USD')}</strong></p><p>Comparación con ElevenLabs <strong>No realizada</strong></p></div><p className="note">Audio decodificable no demuestra naturalidad, semejanza ni contenido correcto. La evaluación humana y las métricas sin observaciones permanecen pendientes.</p></section><ComparisonPanel api={api} jobs={jobs}/><EvaluationPanel api={api} jobs={jobs}/></>}
 {section===5&&<div className="two-column"><section className="panel"><span className="connection-icon">⌘</span><h2>Una API propia para ALFRED</h2><p className="muted">El cliente TypeScript está preparado. La aplicación Electron existente conserva su integración actual hasta validar esta ruta.</p><Field label="Dirección del servicio"><input readOnly value="http://127.0.0.1:8765/api/v1"/></Field><p>Consulta <code>docs/ALFRED_INTEGRATION.md</code> para los puntos de conexión observados.</p><p className="note">Las pruebas del estudio no acreditan reproducción en el ALFRED real.</p></section><section className="panel"><h2>Recorrido de la evidencia</h2>{(metrics.alfred_evidence_levels||[]).map((a:Item)=><div className="evidence-row" key={a.id}><span className="tag">{a.id}</span><p>{a.criterion}</p><small>{names[a.status]}</small></div>)}</section></div>}
 {section===6&&<><PronunciationEditor api={api} onChange={DICT}/><div className="two-column spaced"><section className="panel"><h2>Salida de audio</h2><p className="muted">Selecciona una salida cuando el navegador lo permita.</p><button className="secondary" onClick={()=>action(async()=>D((await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audiooutput')))}>Buscar dispositivos</button><Field label="Dispositivo"><select value={sink} onChange={e=>{const value=e.target.value;action(async()=>{const a=audio.current as any;if(!a?.setSinkId)throw new Error('La selección de salida no está disponible. Use los ajustes de Windows.');await a.setSinkId(value);SK(value)})}}><option value="">Predeterminado del sistema</option>{devices.filter(d=>d.deviceId).map((d,i)=><option key={d.deviceId} value={d.deviceId}>{d.label||'Salida '+(i+1)}</option>)}</select></Field><h2>Retención local</h2><Field label="Conservar durante (días)"><input type="number" min={1} max={3650} value={settings.retention_days} onChange={e=>SS({...settings,retention_days:+e.target.value})}/></Field><div className="actions"><button className="primary" onClick={()=>action(async()=>{SS(await api('/settings','PATCH',{retention_days:settings.retention_days}));N('Retención guardada. La limpieza se ejecuta con el botón correspondiente.')})}>Guardar</button><button className="secondary" onClick={()=>{if(confirm('¿Eliminar los trabajos vencidos según la retención guardada?'))action(async()=>{const r=await api('/retention/run','POST');N(r.jobs_removed+' trabajos eliminados');await refresh()})}}>Limpiar vencidos</button></div></section><section className="panel"><h2>Motores y recursos</h2>{health.engines?.map((h:Item)=><div className="engine-status" key={h.engine_id}><h3>{h.engine_id}</h3><p>{h.available?'Disponible para intentar generación':'No disponible'}</p><small>Proceso: {h.process_alive?'activo':'inactivo o externo'} · Modelo: {h.model_loaded?'cargado':'sin cargar'} · Generación: {h.can_generate?'comprobada':'sin comprobar'}</small>{h.reason&&<p className="muted">{h.reason}</p>}</div>)}<p>Memoria disponible: {show(health.memory_available_mb,' MB')}</p><button className="quiet" onClick={()=>action(async()=>{await api('/auth/session','DELETE');T('');setConnection('login');stop()})}>Cerrar sesión</button></section></div></>}
 </div><footer className="player"><span className="player-mark">◉</span><div className="player-info"><strong>{selected?.voice_snapshot?.name||'Tu próxima voz empieza aquí'}</strong><small aria-live="polite">{playState}</small></div><audio ref={audio} controls src={audioSrc} preload="metadata" onLoadedData={()=>{telemetry('decoded');if(autoPlay&&selected?.id===current&&mode==='complete')void audio.current?.play().catch(()=>PS('Pulsa Reproducir'))}} onPlaying={()=>{probe.reset();void probe.resume();stopped.current=false;PLAY(true);PS('Reproduciendo');telemetry('playing')}} onPause={()=>{PLAY(false);PS(stopped.current?'Detenido':'En pausa');telemetry('paused')}} onEnded={()=>{PLAY(false);PS('Reproducción terminada');telemetry('ended')}} onError={()=>{if(selected)PS('Error al cargar el audio')}}/><button className="secondary" disabled={!selected||!audioSrc} onClick={()=>action(async()=>{if(!audio.current)return;if(audio.current.paused){await probe.resume();await audio.current.play();}else audio.current.pause()})}>{playing?'Pausar':'Reproducir'}</button><button className="quiet" disabled={!selected} onClick={stop}>Detener</button><label className="check"><input type="checkbox" checked={autoPlay} onChange={e=>AUTO(e.target.checked)}/>Auto</label>{selected&&<button className="quiet" disabled={busy||!!active&&!terminal(active)} onClick={regenerate}>{selected.settings?.emotion_fallback==='neutral'?'Regenerar todo en neutro':'Regenerar todo'}</button>}{selected&&<a className="secondary" href={'/api/v1/jobs/'+selected.id+'/audio'} download>Descargar WAV</a>}</footer></main>
 {connection==='starting'&&<div className="modal-wrap"><div className="modal" role="status">Conectando con el estudio local…</div></div>}
 {connection==='offline'&&<div className="modal-wrap"><div className="modal" role="alertdialog" aria-modal="true" aria-labelledby="studio-disconnected">
   <h2 id="studio-disconnected">Estudio sin conexión</h2>
   <p>El servidor local no responde. Abre <strong>VOZ_IA_ESTUDIO.cmd</strong> y regresa a esta pestaña.</p>
   <p>Tu texto se conserva mientras esta pestaña siga abierta. Revisa el historial antes de volver a generar.</p>
   <button className="primary full" type="button" disabled={busy} onClick={()=>action(reconnect)} autoFocus>{busy?'Comprobando…':'Reconectar'}</button>
 </div></div>}
 {connection==='login'&&<div className="modal-wrap"><form className="modal login" onSubmit={e=>{
   e.preventDefault();if(busy)return;
   T('');action(async()=>{await api('/auth/session','POST',{token});await reconnect()});
 }}>
   <span className="brand-icon">V</span><div className="eyebrow">VOZ IA ESTUDIO</div>
   <h1>{sessionLoaded.current?'Vuelve a entrar al estudio':'Conecta tu voz.'}</h1>
   {sessionLoaded.current&&<p>Tu borrador sigue en esta pestaña. Revisa el historial antes de repetir una acción.</p>}
   <p>Introduce el token de acceso local del archivo <code>%LOCALAPPDATA%\AlfredVoiceStudio\data\access-token.txt</code>.</p>
   {error&&<p role="alert" className="error-text">{error}</p>}
   <Field label="Token local"><input type="password" autoComplete="off" value={token} onChange={e=>T(e.target.value)} required autoFocus/></Field>
   <button className="primary full" disabled={busy}>Entrar al estudio</button>
   <button className="quiet" type="button" disabled={busy} onClick={()=>{T('');action(reconnect)}}>Reconectar con la sesión abierta</button>
   <small>El token no se guarda en el navegador.</small>
 </form></div>}
 {auth&&edit&&<div className="modal-wrap"><form className="modal" onSubmit={e=>{e.preventDefault();action(async()=>{await patch(edit,{name:edit.name,description:edit.description||'Voz local',tags:edit.tagsText.split(',').map((t:string)=>t.trim()).filter(Boolean)});EDIT(null)})}}><h2>Editar voz</h2><Field label="Nombre"><input value={edit.name} onChange={e=>EDIT({...edit,name:e.target.value})} required/></Field><Field label="Descripción"><textarea value={edit.description||''} onChange={e=>EDIT({...edit,description:e.target.value})} maxLength={1000}/></Field><Field label="Etiquetas separadas por comas"><input value={edit.tagsText} onChange={e=>EDIT({...edit,tagsText:e.target.value})}/></Field><div className="actions"><button type="button" className="quiet" onClick={()=>EDIT(null)}>Cancelar</button><button className="primary">Guardar cambios</button></div></form></div>}</div>
}

