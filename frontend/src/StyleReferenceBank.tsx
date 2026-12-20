import {useEffect,useRef,useState} from 'react';
import {styleLabels} from './SentenceEmotions';

type Api=(path:string,method?:string,body?:any)=>Promise<any>;
type Reference={id:string;style:string;intensity:number;duration_seconds:number;transcript:string};
type Bank={supported:boolean;reason:string;references:Reference[]};
type Candidate={file:File;duration:number;url:string;source:'file'|'microphone'};

const prompts:Record<string,string>={
  neutral:'La reunión comienza a las nueve. Revisaremos los detalles y después saldremos hacia la estación.',
  alegria:'¡Lo conseguimos! Después de tantos días de trabajo, por fin podemos celebrar juntos esta gran noticia.',
  tristeza:'La casa quedó en silencio. Todavía esperaba escuchar sus pasos, aunque sabía que ya no volvería.',
  emocion:'No puedo creer que este momento haya llegado. Tengo tantas cosas que decirte y no sé por dónde empezar.',
  entusiasmo:'¡Vamos a hacerlo! Tenemos una oportunidad increíble y estoy listo para dar el primer paso contigo.',
  sorpresa:'¡Pero cómo llegaste aquí! Hace apenas un momento estaba pensando en ti y ahora estás frente a mí.',
  furia:'Te pedí que cuidaras esto. No puedo aceptar que vuelvas a ignorarlo después de todo lo que hablamos.',
  miedo:'Escuché algo al otro lado de la puerta. Por favor, quédate cerca y no hagas ningún ruido.',
  calma:'Respira despacio. Tenemos tiempo para ordenar las ideas y encontrar una solución, paso a paso.',
  nostalgia:'Recuerdo aquellas tardes junto al río. Todo parecía más sencillo cuando caminábamos sin mirar el reloj.',
  susurro:'Acércate un poco. Quiero contarte algo, pero debemos hablar muy bajo para que nadie más nos escuche.',
  seriedad:'Necesitamos revisar los hechos con atención. Esta decisión requiere responsabilidad y una respuesta clara.',
  suspenso:'El pasillo parecía vacío. Entonces, detrás de la última puerta, una sombra comenzó a moverse.',
  narracion_cinematografica:'Al caer la noche, una luz atravesó el horizonte. Aquel viaje cambiaría para siempre la historia de la ciudad.',
  narracion:'Cada mañana, Elena abría la ventana y observaba la plaza. Ese día descubrió una carta junto a la puerta.'
};

/** Inspect the uploaded bytes; filename and MIME alone do not establish WAV format. */
export function inspectReferenceWav(bytes:ArrayBuffer){
  const view=new DataView(bytes),string=(offset:number,size:number)=>String.fromCharCode(...new Uint8Array(bytes,offset,size));
  if(bytes.byteLength<44||bytes.byteLength>20*1024*1024||string(0,4)!=='RIFF'||string(8,4)!=='WAVE')throw new Error('Selecciona un WAV PCM de 16 bits, mono o estéreo, de 3 a 30 segundos (máximo 20 MB).');
  let channels=0,sampleRate=0,blockAlign=0,dataSize=0,validFormat=false;
  const end=view.getUint32(4,true)+8;
  if(end>bytes.byteLength)throw new Error('El WAV está incompleto. Selecciona de nuevo el archivo original.');
  for(let offset=12;offset+8<=end;){
    const type=string(offset,4),size=view.getUint32(offset+4,true),start=offset+8;
    if(start+size>end)throw new Error('El WAV contiene un bloque incompleto.');
    if(type==='fmt '){
      if(size<16)throw new Error('El formato del WAV está incompleto.');
      channels=view.getUint16(start+2,true);sampleRate=view.getUint32(start+4,true);blockAlign=view.getUint16(start+12,true);
      validFormat=view.getUint16(start,true)===1&&view.getUint16(start+14,true)===16&&[1,2].includes(channels)&&sampleRate>0&&blockAlign===channels*2;
    }
    if(type==='data')dataSize+=size;
    offset=start+size+(size%2);
  }
  if(!validFormat||!dataSize||dataSize%blockAlign!==0)throw new Error('Usa WAV PCM de 16 bits, mono o estéreo.');
  const duration=dataSize/blockAlign/sampleRate;
  if(duration<3||duration>30)throw new Error('La referencia debe durar entre 3 y 30 segundos. Este archivo dura '+duration.toFixed(2)+' segundos.');
  return {duration,channels,sampleRate};
}

function recordedWav(buffer:AudioBuffer){
  const count=buffer.length,bytes=new ArrayBuffer(44+count*2),view=new DataView(bytes);
  const put=(at:number,value:string)=>{for(let i=0;i<value.length;i++)view.setUint8(at+i,value.charCodeAt(i))};
  put(0,'RIFF');view.setUint32(4,36+count*2,true);put(8,'WAVE');put(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,buffer.sampleRate,true);view.setUint32(28,buffer.sampleRate*2,true);view.setUint16(32,2,true);view.setUint16(34,16,true);put(36,'data');view.setUint32(40,count*2,true);
  for(let i=0;i<count;i++){
    let sample=0;
    for(let channel=0;channel<buffer.numberOfChannels;channel++)sample+=buffer.getChannelData(channel)[i]/buffer.numberOfChannels;
    const clamped=Math.max(-1,Math.min(1,sample));view.setInt16(44+i*2,clamped*(clamped<0?32768:32767),true);
  }
  return new File([bytes],'referencia-grabada.wav',{type:'audio/wav'});
}

export function StyleReferenceBank({api,voiceId,onChanged,onBusyChange}:{api:Api;voiceId:string;onChanged:()=>void;onBusyChange?:(busy:boolean)=>void}){
  const [bank,setBank]=useState<Bank|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [style,setStyle]=useState('alegria'),[intensity,setIntensity]=useState(50),[transcript,setTranscript]=useState(''),[confirmed,setConfirmed]=useState(false);
  const [candidate,setCandidate]=useState<Candidate|null>(null),[busy,setBusy]=useState(false),[recording,setRecording]=useState(false),[seconds,setSeconds]=useState(0),[pendingDelete,setPendingDelete]=useState('');
  const mounted=useRef(true),recorder=useRef<MediaRecorder|null>(null),stream=useRef<MediaStream|null>(null),stopTimer=useRef<number|undefined>(undefined),clock=useRef<number|undefined>(undefined),objectUrl=useRef<string|undefined>(undefined),operation=useRef(false);
  const route='/voices/'+encodeURIComponent(voiceId)+'/style-references';
  const validIntensity=Number.isInteger(intensity)&&intensity>=1&&intensity<=100;
  const validTranscript=!!transcript.trim()&&Array.from(transcript.trim()).length<=600&&!/[\x00<>\[\]]/.test(transcript);
  const duplicate=bank?.references.some(r=>r.style===style&&r.intensity===intensity);
  function stopTracks(){stream.current?.getTracks().forEach(t=>t.stop());stream.current=null;window.clearTimeout(stopTimer.current);window.clearInterval(clock.current)}
  useEffect(()=>{
    mounted.current=true;let active=true;setBank(null);setError('');
    if(voiceId)void api(route).then(result=>{if(active)setBank(result)}).catch(e=>{if(active)setError((e as Error).message)});
    return()=>{active=false;mounted.current=false;if(recorder.current){recorder.current.onstop=null;if(recorder.current.state!=='inactive')recorder.current.stop()}stopTracks();if(objectUrl.current)URL.revokeObjectURL(objectUrl.current)};
  },[api,route,voiceId]);
  function clearCandidate(){if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);objectUrl.current=undefined;setCandidate(null);setConfirmed(false)}
  async function selectFile(file:File,source:'file'|'microphone'){
    const info=inspectReferenceWav(await file.arrayBuffer());
    if(!mounted.current)return;
    clearCandidate();const url=URL.createObjectURL(file);objectUrl.current=url;setCandidate({file,duration:info.duration,url,source});setNotice('Escucha la referencia y confirma que su transcripción es fiel.');
  }
  async function importFile(file:File){
    if(operation.current)return;operation.current=true;setBusy(true);setError('');setNotice('');
    try{await selectFile(file,'file')}catch(e){if(mounted.current)setError((e as Error).message)}finally{operation.current=false;if(mounted.current)setBusy(false)}
  }
  async function startRecording(){
    if(operation.current||recording)return;
    operation.current=true;setBusy(true);setError('');setNotice('');
    try{
      if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw new Error('Este navegador no ofrece grabación. Puedes importar un WAV.');
      const capture=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:false,autoGainControl:false}});
      if(!mounted.current){capture.getTracks().forEach(t=>t.stop());return}
      stream.current=capture;const next=new MediaRecorder(capture);recorder.current=next;const chunks:BlobPart[]=[];
      next.ondataavailable=event=>{if(event.data.size)chunks.push(event.data)};
      next.onerror=()=>{stopTracks();if(mounted.current){setError('No se pudo completar la grabación. Puedes importar un WAV.');setRecording(false);setBusy(false)}operation.current=false};
      next.onstop=async()=>{
        stopTracks();if(!mounted.current)return;setRecording(false);setBusy(true);
        let context:AudioContext|undefined;
        try{context=new AudioContext();const decoded=await context.decodeAudioData(await new Blob(chunks,{type:next.mimeType}).arrayBuffer());await selectFile(recordedWav(decoded),'microphone')}
        catch(e){if(mounted.current)setError((e as Error).message||'No se pudo convertir la grabación a WAV.')}
        finally{if(context)await context.close();operation.current=false;if(mounted.current)setBusy(false)}
      };
      const started=performance.now();next.start();setRecording(true);setSeconds(0);setBusy(false);
      clock.current=window.setInterval(()=>setSeconds((performance.now()-started)/1000),250);
      stopTimer.current=window.setTimeout(()=>{if(next.state==='recording')next.stop()},28000);
    }catch(e){stopTracks();operation.current=false;if(mounted.current){setBusy(false);setError((e as Error).message)}}
  }
  async function mutate(action:()=>Promise<unknown>,success:string){
    if(operation.current)return;operation.current=true;setBusy(true);setError('');setNotice('');onBusyChange?.(true);
    try{
      await action();
      if(!mounted.current)return;
      onChanged();setNotice(success);setPendingDelete('');
      try{setBank(await api(route))}catch{setError('El cambio se guardó, pero no se pudo actualizar la lista. Pulsa Actualizar referencias.')}
    }catch(e){if(mounted.current)setError((e as Error).message)}
    finally{operation.current=false;if(mounted.current)setBusy(false);onBusyChange?.(false)}
  }
  function save(){
    if(!candidate||!confirmed||!validTranscript||!validIntensity||duplicate)return;
    const payload=new FormData();payload.append('file',candidate.file);payload.append('style',style);payload.append('intensity',String(intensity));payload.append('transcript',transcript.trim());payload.append('confirmed','true');
    void mutate(async()=>{await api(route,'POST',payload);if(mounted.current){clearCandidate();setTranscript('')}},'Referencia guardada. La vista previa se actualizará con este banco.');
  }
  async function refresh(){
    if(operation.current)return;operation.current=true;setBusy(true);setError('');
    try{const result=await api(route);if(mounted.current){setBank(result);onChanged()}}catch(e){if(mounted.current)setError((e as Error).message)}finally{operation.current=false;if(mounted.current)setBusy(false)}
  }
  return <details className="style-reference-bank"><summary>Banco de referencias emocionales de esta voz</summary>
    <p className="muted">Guarda interpretaciones de la misma persona para cada estilo e intensidad. La referencia orienta la interpretación del clon; su calidad se comprueba escuchando el resultado.</p>
    {error&&<p role="alert" className="error-text">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {!voiceId?<p>Selecciona una voz para consultar sus referencias.</p>:!bank&&!error?<p role="status">Cargando referencias…</p>:null}
    {voiceId&&<button type="button" className="quiet" disabled={busy||recording} onClick={()=>void refresh()}>Actualizar referencias</button>}
    {bank&&!bank.supported&&<p className="note">{bank.reason||'La voz seleccionada no admite referencias por estilo.'}</p>}
    {bank?.supported&&<>
      <div className="reference-list" aria-label="Referencias guardadas">
        {!bank.references.length&&<p className="muted">Todavía no hay referencias guardadas para esta voz.</p>}
        {[...bank.references].sort((a,b)=>a.style.localeCompare(b.style)||a.intensity-b.intensity).map(reference=><article key={reference.id}>
          <h3>{styleLabels[reference.style]||reference.style} · intensidad {reference.intensity}</h3><p className="muted">{reference.duration_seconds.toFixed(1)} s</p>
          <audio controls preload="none" aria-label={'Escuchar referencia '+(styleLabels[reference.style]||reference.style)+' intensidad '+reference.intensity} src={'/api/v1'+route+'/'+encodeURIComponent(reference.id)+'/audio'}/>
          <details><summary>Transcripción de la referencia</summary><p className="original-fragment">{reference.transcript}</p></details>
          {pendingDelete===reference.id?<div><p>Esta referencia dejará de estar disponible para nuevas generaciones.</p><div className="actions"><button type="button" className="danger" disabled={busy||recording} onClick={()=>void mutate(()=>api(route+'/'+encodeURIComponent(reference.id),'DELETE'),'Referencia retirada. La vista previa se actualizará.')}>Confirmar retirada</button><button type="button" className="quiet" disabled={busy} onClick={()=>setPendingDelete('')}>Conservar referencia</button></div></div>:<button type="button" className="quiet" disabled={busy||recording} onClick={()=>setPendingDelete(reference.id)}>Retirar referencia</button>}
        </article>)}
      </div>
      <h3 className="spaced">Añadir una referencia</h3>
      <div className="two-column">
        <label className="field"><span>Estilo de la referencia</span><select disabled={busy||recording} value={style} onChange={e=>{setStyle(e.target.value);setConfirmed(false)}}>{Object.entries(styleLabels).map(([key,label])=><option value={key} key={key}>{label}</option>)}</select></label>
        <label className="field"><span>Intensidad de la referencia (1–100)</span><input disabled={busy||recording} type="number" min={1} max={100} step={1} value={Number.isNaN(intensity)?'':intensity} onChange={e=>{setIntensity(e.target.valueAsNumber);setConfirmed(false)}}/></label>
      </div>
      <p className="muted">1 describe una interpretación suave; 100, muy marcada. Graba de 3 a 30 segundos sin música, con la misma voz y distancia al micrófono.</p>
      <details><summary>Guion sugerido para {styleLabels[style].toLocaleLowerCase('es')}</summary><p>{prompts[style]}</p><button type="button" className="quiet" disabled={busy||recording} onClick={()=>{setTranscript(prompts[style]);setConfirmed(false)}}>Copiar guion a la transcripción</button></details>
      <div className="actions reference-capture"><label className="secondary file-button">Importar WAV<input type="file" aria-label="Importar referencia WAV" accept=".wav,audio/wav" disabled={busy||recording} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void importFile(file)}}/></label>
        <button type="button" className={recording?'danger':'secondary'} disabled={busy} onClick={()=>{if(recording)recorder.current?.stop();else void startRecording()}}>{recording?'Detener grabación de referencia':'Grabar referencia con micrófono'}</button>
      </div>
      {recording&&<p role="status">Grabando · {seconds.toFixed(1)} s. La grabación se detiene automáticamente a los 28 segundos.</p>}
      {busy&&<p role="status">Procesando referencia…</p>}
      {candidate&&<div className="reference-candidate"><p>{candidate.file.name} · {candidate.duration.toFixed(1)} s · {candidate.source==='microphone'?'grabación manual':'archivo importado'}</p><audio controls preload="metadata" aria-label="Escuchar referencia antes de guardarla" src={candidate.url}/><button type="button" className="quiet" disabled={busy||recording} onClick={clearCandidate}>Descartar selección</button></div>}
      <label className="field"><span>Transcripción fiel de la referencia</span><textarea rows={3} value={transcript} maxLength={600} disabled={busy||recording} onChange={e=>{setTranscript(e.target.value);setConfirmed(false)}} placeholder="Escribe exactamente lo que se oye en el WAV, incluidas las palabras que cambiaste al grabar."/><small>Hasta 600 caracteres, solo las palabras pronunciadas; sin etiquetas entre corchetes ni signos &lt; y &gt;.</small></label>
      <label className="check consent"><input type="checkbox" checked={confirmed} disabled={busy||recording||!candidate||!validTranscript} onChange={e=>setConfirmed(e.target.checked)}/>Confirmo que es mi propia voz, la misma persona de la voz seleccionada, y que la transcripción coincide con esta grabación.</label>
      {duplicate&&<p className="note">Ya existe una referencia de este estilo con intensidad {intensity}. Elige otro valor o retira la referencia anterior para reemplazarla.</p>}
      <button type="button" className="secondary" disabled={busy||recording||!candidate||!confirmed||!validTranscript||!validIntensity||duplicate} onClick={save}>Guardar referencia emocional</button>
    </>}
  </details>;
}
