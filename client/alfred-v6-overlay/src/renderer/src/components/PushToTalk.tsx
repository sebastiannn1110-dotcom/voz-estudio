import { useEffect, useRef, useState } from 'react';
import type { CaptureMetadata, TranscriptionResult } from '../../../main/types';
import { bytesToBase64, captureWakePcm, pcmToWav } from '../audio/wakePcm';
import { speechPlayback } from '../audio/speechPlayback';
import { studioTrace } from '../audio/studioTrace';

export type CaptureContext={epoch:number;session:number;draftRevision:number};
type Props={suspended:boolean;responding:boolean;cancelToken:number;available:boolean;
 prepare():Promise<CaptureContext>; onTranscript(result:TranscriptionResult,context:CaptureContext):void;
 onActive(active:boolean):void;onNotice(text:string):void;};
type Phase='idle'|'starting'|'recording'|'transcribing';
function saved(key:string){return localStorage.getItem('alfred.voice.'+key)||'';}
export function PushToTalk(props:Props){
 const latest=useRef(props);latest.current=props;
 const [phase,setPhase]=useState<Phase>('idle'),[error,setError]=useState(''),[devices,setDevices]=useState<MediaDeviceInfo[]>([]);
 const [input,setInput]=useState(()=>saved('input')),[output,setOutput]=useState(()=>saved('output'));
 const mounted=useRef(false),generation=useRef(0),stream=useRef<MediaStream|null>(null),stopPcm=useRef<(()=>void)|null>(null);
 const request=useRef<string|null>(null),pendingStop=useRef<Promise<unknown>>(Promise.resolve());
 const recording=useRef<{chunks:Int16Array[];samples:number;capture:CaptureMetadata;context:CaptureContext;epoch:number}|null>(null);
 function update(next:Phase){if(mounted.current)setPhase(next);latest.current.onActive(next!=='idle');}
 function closeStream(){stopPcm.current?.();stopPcm.current=null;stream.current?.getTracks().forEach(t=>{t.onended=null;t.stop();});stream.current=null;}
 async function cancel(notify=false){
  generation.current++;const id=request.current;request.current=null;recording.current=null;closeStream();update('idle');
  if(id){studioTrace('asr-cancel',undefined,{requestId:id});pendingStop.current=window.alfred.cancelTranscription(id);}
  if(notify)latest.current.onNotice('Captura y transcripción canceladas. Puede hablar de nuevo.');
  try{await pendingStop.current;}catch(e){if(mounted.current)setError(e instanceof Error?e.message:'No se confirmó la cancelación.');throw e;}
 }
 async function transcribe(bytes:Uint8Array,capture:CaptureMetadata,context:CaptureContext,epoch:number){
  if(epoch!==generation.current||!mounted.current)return;
  update('transcribing');const id=crypto.randomUUID();request.current=id;
  studioTrace('asr-request',undefined,{requestId:id,captureId:capture.id,source:capture.source});
  try{
   const result=await window.alfred.transcribeAudio(bytesToBase64(bytes),'audio/wav',id,capture);
   if(!mounted.current||epoch!==generation.current||request.current!==id){studioTrace('asr-discarded',undefined,{requestId:id});return;}
   studioTrace('transcript-received',undefined,{requestId:id,captureId:capture.id,attemptId:result.attemptId,audioSha256:result.audioSha256});
   if(!result.text.trim())throw Error('No se detectaron palabras. Puede repetir la captura o escribir.');
   latest.current.onTranscript(result,context);
  }catch(e){if(mounted.current&&epoch===generation.current)setError(e instanceof Error?e.message:'No se pudo transcribir.');}
  finally{if(epoch===generation.current){request.current=null;update('idle');}}
 }
 function finish(){
  const r=recording.current;if(!r)return;recording.current=null;
  r.capture.ended_ms=performance.now();closeStream();
  studioTrace('capture-end',undefined,{captureId:r.capture.id,source:r.capture.source,capturedSamples:r.samples});
  void transcribe(pcmToWav(r.chunks),r.capture,r.context,r.epoch);
 }
 async function start(){
  if(latest.current.suspended)return;
  const stopping=cancel(),epoch=generation.current;setError('');update('starting');
  try{
   await stopping;if(epoch!==generation.current||!mounted.current)return;
   const context=await latest.current.prepare();
   await window.alfred.stopWake();
   if(epoch!==generation.current||!mounted.current)return;
   const s=await navigator.mediaDevices.getUserMedia({audio:{deviceId:input?{exact:input}:undefined,channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
   if(epoch!==generation.current||!mounted.current){s.getTracks().forEach(t=>t.stop());return;}
   stream.current=s;const track=s.getAudioTracks()[0];
   track.onended=()=>{void cancel().catch(()=>{});setError('El micrófono se desconectó. Seleccione otra entrada.');};
   const capture:CaptureMetadata={id:crypto.randomUUID(),source:'microphone',device_id:track.getSettings().deviceId,device_label:track.label,started_ms:performance.now()};
   recording.current={chunks:[],samples:0,capture,context,epoch};
   const close=await captureWakePcm(s,pcm=>{
    const r=recording.current;if(!r||r.epoch!==generation.current)return;
    r.chunks.push(pcm);r.samples+=pcm.length;
    if(r.samples>=90*16000)finish();
   });
   if(epoch!==generation.current||!mounted.current){close();s.getTracks().forEach(t=>t.stop());return;}
   stopPcm.current=close;update('recording');studioTrace('capture-start',undefined,{captureId:capture.id,source:'microphone'});
   setDevices(await navigator.mediaDevices.enumerateDevices());
  }catch(e){if(epoch!==generation.current||!mounted.current)return;await cancel().catch(()=>{});if(mounted.current)setError(e instanceof Error?e.message:'No se pudo abrir el micrófono.');}
 }
 async function fromFile(file?:File){
  if(!file)return;
  const stopping=cancel(),epoch=generation.current;setError('');update('starting');
  try{
   await stopping;if(epoch!==generation.current||!mounted.current)return;
   const context=await latest.current.prepare();
   if(epoch!==generation.current||!mounted.current)return;
   if(file.size>12*2**20)throw Error('El archivo supera 12 MiB.');
   const capture:CaptureMetadata={id:crypto.randomUUID(),source:'file'};
   studioTrace('capture-end',undefined,{captureId:capture.id,source:'file'});
   await transcribe(new Uint8Array(await file.arrayBuffer()),capture,context,epoch);
  }catch(e){if(epoch!==generation.current||!mounted.current)return;await cancel().catch(()=>{});if(mounted.current)setError(e instanceof Error?e.message:'No se pudo leer el WAV.');}
 }
 useEffect(()=>{
  mounted.current=true;void window.alfred.stopWake();
  const refresh=()=>void navigator.mediaDevices.enumerateDevices().then(list=>{if(mounted.current)setDevices(list);}).catch(()=>{});
  refresh();navigator.mediaDevices.addEventListener('devicechange',refresh);
  return()=>{mounted.current=false;void cancel().catch(()=>{});navigator.mediaDevices.removeEventListener('devicechange',refresh);};
 },[]);
 useEffect(()=>{void cancel().catch(()=>{});},[props.cancelToken]);
 useEffect(()=>{if(props.suspended)void cancel().catch(()=>{});},[props.suspended]);
 useEffect(()=>{localStorage.setItem('alfred.voice.input',input);void cancel().catch(()=>{});},[input]);
 useEffect(()=>{localStorage.setItem('alfred.voice.output',output);void speechPlayback.setOutputDevice(output).catch(e=>setError(String(e)));},[output]);
 return <section className="panel voice-panel" aria-label="Dictado local">
  <header><h2>Hablar con ALFRED</h2><span aria-live="polite">{phase==='recording'?'Grabando… pulse Terminar':phase==='transcribing'?'Transcribiendo en este equipo…':phase==='starting'?'Preparando micrófono…':'Micrófono pausado'}</span></header>
  <p>Pulse Hablar, diga su mensaje y termine la grabación. Revise el texto y pulse Enviar. Máximo 90 segundos.</p>
  <div className="voice-actions">
   <button disabled={props.suspended||!props.available||phase==='starting'||phase==='recording'} onClick={()=>void start()}>{props.responding||phase==='transcribing'?'Hablar de nuevo':'Hablar'}</button>
   {phase==='recording'&&<button onClick={finish}>Terminar y transcribir</button>}
   {phase!=='idle'&&<button onClick={()=>void cancel(true).catch(()=>{})}>Cancelar captura</button>}
  </div>
  {!props.available&&<p role="alert">El reconocimiento local no está disponible. Compruebe que inició ALFRED V6.</p>}
  {error&&<p className="voice-error" role="alert">{error}</p>}
  <details><summary>Micrófono, salida y prueba con archivo</summary>
   <label>Micrófono <select aria-label="Micrófono" value={input} onChange={e=>setInput(e.target.value)}><option value="">Predeterminado</option>{devices.filter(d=>d.kind==='audioinput'&&d.deviceId!=='default').map((d,i)=><option key={d.deviceId||i} value={d.deviceId}>{d.label||`Entrada ${i+1}`}</option>)}</select></label>
   <label>Salida de voz <select aria-label="Salida de voz" value={output} onChange={e=>setOutput(e.target.value)}><option value="">Predeterminada</option>{devices.filter(d=>d.kind==='audiooutput'&&d.deviceId!=='default').map((d,i)=><option key={d.deviceId||i} value={d.deviceId}>{d.label||`Salida ${i+1}`}</option>)}</select></label>
   <p>La activación continua permanece pausada en este modo. Hablar de nuevo detiene la respuesta antes de abrir el micrófono.</p>
   <label>Prueba con WAV local (no acredita captura física)<input type="file" accept=".wav,audio/wav" aria-label="WAV de prueba" disabled={props.suspended||!props.available||phase!=='idle'} onChange={e=>{const file=e.target.files?.[0];e.target.value='';void fromFile(file);}}/></label>
  </details>
 </section>;
}
