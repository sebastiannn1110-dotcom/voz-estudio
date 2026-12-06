import {speakableText} from './speech-content';
export {speakableText} from './speech-content';
﻿export type VoiceState='idle'|'generating'|'receiving'|'ready'|'playing'|'paused'|'ended'|'stopped'|'error';
export interface VoiceEvent {state:VoiceState;turnId:string|null;requestId:string|null;jobId:string|null;message?:string}
export interface ClientOptions {baseUrl:string;getToken:()=>string|Promise<string>;onState?:(event:VoiceEvent)=>void}
type Job={id:string;request_id:string;status:'queued'|'running'|'completed'|'failed'|'cancelled';error?:{message:string}};
type Turn={turnId:string;requestId:string;jobId?:string;abort:AbortController;audio?:HTMLAudioElement;url?:string;detach?:()=>void;completed:boolean};
const sleep=(ms:number,signal:AbortSignal)=>new Promise<void>((resolve,reject)=>{
 const stop=()=>{clearTimeout(timer);reject(new DOMException('Cancelado','AbortError'))};
 const timer=setTimeout(()=>{signal.removeEventListener('abort',stop);resolve()},ms);
 signal.addEventListener('abort',stop,{once:true});if(signal.aborted)stop();
});
export class AlfredVoiceClient {
 private active?:Turn;private sink='';private closed=false;
 constructor(private options:ClientOptions){const u=new URL(options.baseUrl);if(!['127.0.0.1','localhost'].includes(u.hostname)||u.protocol!=='http:')throw Error('Este cliente monousuario requiere la API local HTTP.')}
 private live(t:Turn){return this.active===t&&!t.abort.signal.aborted&&!this.closed}
 private emit(t:Turn,state:VoiceState,message?:string){if(this.active===t)this.options.onState?.({state,turnId:t.turnId,requestId:t.requestId,jobId:t.jobId||null,message})}
 private async request(path:string,method='GET',body?:unknown,signal?:AbortSignal,binary=false):Promise<any>{
  const token=await this.options.getToken();if(signal?.aborted)throw new DOMException('Cancelado','AbortError');
  const bounded=signal?AbortSignal.any([signal,AbortSignal.timeout(30000)]):AbortSignal.timeout(30000);
  const response=await fetch(new URL('/api/v1/'+path,this.options.baseUrl),{method,redirect:'error',signal:bounded,cache:'no-store',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  if(!response.ok){const value=await response.json().catch(()=>null);throw Error(value?.message||'API HTTP '+response.status)}
  return binary?response.blob():response.json();
 }
 private release(t:Turn){t.abort.abort();t.detach?.();if(t.audio){t.audio.pause();t.audio.removeAttribute('src');t.audio.load()}if(t.url)URL.revokeObjectURL(t.url)}
 private remoteCancel(t:Turn){return t.completed?Promise.resolve():this.request('jobs/cancel-request','POST',{request_id:t.requestId})}
 async speak(text:string,options:{voice_id:string;turn_id?:string;settings?:Record<string,unknown>}):Promise<void>{
  if(this.closed)throw Error('Cliente cerrado.');
  const previous=this.active;if(previous)this.release(previous);
  const t:Turn={turnId:options.turn_id||crypto.randomUUID(),requestId:crypto.randomUUID(),abort:new AbortController(),completed:false};this.active=t;
  try{
   if(previous)await this.remoteCancel(previous);
   if(!this.live(t))return;
   const spoken=speakableText(text);if(!spoken){await this.stop();return}
   this.emit(t,'generating');
   const payload={text:spoken,voice_id:options.voice_id,settings:options.settings||{},request_id:t.requestId};
   // No automatic regeneration after ambiguous POST; cancel-request fences late arrivals.
   let job:Job=await this.request('jobs','POST',payload,t.abort.signal);
   const start=performance.now();
   while(this.live(t)){
    if(job.request_id!==t.requestId)throw Error('El trabajo no corresponde a la solicitud.');
    t.jobId=job.id;
    if(job.status==='completed'){t.completed=true;break}
    if(job.status==='failed'||job.status==='cancelled')throw Error(job.error?.message||'Generación '+job.status);
    if(performance.now()-start>150000)throw Error('Generación fuera de plazo.');
    await sleep(250,t.abort.signal);job=await this.request('jobs/'+job.id,'GET',undefined,t.abort.signal);
   }
   if(!this.live(t))return;this.emit(t,'receiving');
   const blob:Blob=await this.request('jobs/'+job.id+'/audio','GET',undefined,t.abort.signal,true);
   if(!this.live(t))return;
   if(!blob.size)throw Error('Audio vacío.');
   const audio=new Audio();t.audio=audio;t.url=URL.createObjectURL(blob);
   const listeners:Array<[string,EventListener]>=[];
   const bind=(event:string,state:VoiceState)=>{const callback=()=>{if(this.live(t)){this.emit(t,state);if(state==='ended'||state==='error')this.release(t)}};audio.addEventListener(event,callback);listeners.push([event,callback])};
   bind('playing','playing');bind('pause','paused');bind('ended','ended');bind('error','error');
   t.detach=()=>listeners.forEach(([event,callback])=>audio.removeEventListener(event,callback));
   if(this.sink){if(!audio.setSinkId)throw Error('Selección de salida no disponible.');await audio.setSinkId(this.sink)}
   if(!this.live(t))return;audio.src=t.url;this.emit(t,'ready');
   try{await audio.play()}catch(e){if(this.live(t))this.emit(t,'ready','Pulse Reproducir para habilitar el sonido.')}
  }catch(e){
   if(!this.live(t))return;this.emit(t,'error',(e as Error).message);this.release(t);
   await this.remoteCancel(t).catch(()=>this.emit(t,'error','No se confirmó la cancelación remota.'));
   throw e;
  }
 }
 pause(){this.active?.audio?.pause()}
 async resume(){if(this.active&&this.live(this.active))await this.active.audio?.play()}
 async setSinkId(id:string){const audio=this.active?.audio||new Audio();if(!audio.setSinkId)throw Error('Selección de salida no disponible.');await audio.setSinkId(id);this.sink=id}
 async stop(){const t=this.active;if(!t)return;this.emit(t,'stopped');this.active=undefined;this.release(t);await this.remoteCancel(t)}
 async dispose(){await this.stop();this.closed=true}
}

