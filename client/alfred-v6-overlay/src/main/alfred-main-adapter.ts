import { createHash } from 'node:crypto';
import {speakableText} from './speech-content';
/** Electron main-process provider. Keep getToken() in main; never expose the token via preload. */
export interface StudioSpeechOptions {signal?:AbortSignal;requestId?:string;timeoutMs?:number;retry?:boolean}
export class AlfredStudioProvider {
 readonly id='alfred-voice-studio';
 constructor(private baseUrl:string,private getToken:()=>string|Promise<string>,private voiceId:string,private language='es',private profile='conversation'){
  const u=new URL(baseUrl);if(u.protocol!=='http:'||!['localhost','127.0.0.1'].includes(u.hostname))throw Error('La API debe ser local.');
 }
 private async call(path:string,method='GET',body?:unknown,signal?:AbortSignal){
  const token=await this.getToken();const r=await fetch(new URL('/api/v1/'+path,this.baseUrl),{method,signal,redirect:'error',
   headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  if(!r.ok){const error=await r.json().catch(()=>null);throw Error(error?.message||'Voice Studio HTTP '+r.status)}
  return r;
 }
 async synthesize(text:string,options:StudioSpeechOptions={}){
  const started=performance.now();
  text=speakableText(text);if(!text)throw Error('No hay texto seguro para leer.');
  const requestId=options.requestId||crypto.randomUUID();
  const signal=AbortSignal.any([options.signal||new AbortController().signal,AbortSignal.timeout(options.timeoutMs||150000)]);
  const cancel=()=>{void this.call('jobs/cancel-request','POST',{request_id:requestId},AbortSignal.timeout(5000)).catch(()=>{})};
  signal.addEventListener('abort',cancel,{once:true});
  try{
   signal.throwIfAborted();
   let job=await (await this.call('jobs','POST',{text,voice_id:this.voiceId,request_id:requestId,settings:{language:this.language,profile:this.profile}},signal)).json();
   while(job.status==='queued'||job.status==='running'){
    await new Promise<void>((resolve,reject)=>{const stop=()=>{clearTimeout(timer);reject(new DOMException('Cancelado','AbortError'))};const timer=setTimeout(()=>{signal.removeEventListener('abort',stop);resolve()},250);signal.addEventListener('abort',stop,{once:true});if(signal.aborted)stop()});
    job=await (await this.call('jobs/'+job.id,'GET',undefined,signal)).json();
   }
   signal.throwIfAborted();
   if(job.voice_id!==this.voiceId||job.request_id!==requestId)throw Error('La respuesta no corresponde a la voz o solicitud.');
   if(job.status!=='completed')throw Error(job.error?.message||'La generación terminó: '+job.status);
   const response=await this.call('jobs/'+job.id+'/audio','GET',undefined,signal);
   if(Number(response.headers.get('content-length')||0)>50000000)throw Error('Audio demasiado grande.');
   const bytes=new Uint8Array(await response.arrayBuffer());
   if(bytes.length<44||bytes.length>50000000||String.fromCharCode(...bytes.subarray(0,4))!=='RIFF'||String.fromCharCode(...bytes.subarray(8,12))!=='WAVE')throw Error('WAV no válido.');
   signal.throwIfAborted();
   let binary='';for(let i=0;i<bytes.length;i+=16384)binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
   return {audioBase64:btoa(binary),mimeType:'audio/wav',text,jobId:job.id,requestId,voiceId:this.voiceId,engineId:job.engine_id,audioSha256:createHash('sha256').update(bytes).digest('hex'),delivery:'complete_file',adapterElapsedMs:performance.now()-started,provider:this.id};
  }catch(error){cancel();throw error}finally{signal.removeEventListener('abort',cancel)}
 }
}

