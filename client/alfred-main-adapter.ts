import { createHash } from 'node:crypto';
import { faithfulSpeechText } from './speech-content';
export interface StudioEvent {requestId:string;jobId?:string;voiceId:string;phase:string;status?:string;code?:string;elapsedMs:number}
export interface StudioSpeechOptions {signal?:AbortSignal;requestId?:string;timeoutMs?:number;retry?:boolean;onEvent?:(event:StudioEvent)=>void}
export class StudioSpeechError extends Error {
 constructor(public code:string,message:string,public requestId?:string,public jobId?:string){super(message);this.name='StudioSpeechError';}
}
const codeOf=(value:unknown)=>typeof value==='string'&&/^[a-z0-9_]{1,64}$/i.test(value)?value:'studio_error';
const descriptions:Record<string,string>={
 critical_physical_memory_pressure:'La RAM disponible cayó por debajo del margen seguro. La generación se detuvo; no se reintentó ni se cambió de voz.',
 sustained_physical_memory_pressure:'La memoria libre permaneció por debajo del margen seguro. La generación se detuvo.',
 memory_pressure:'No quedó memoria libre suficiente para continuar la voz.',
 commit_safety_reserve:'Se alcanzó el margen seguro de memoria comprometida.',
 process_private_memory_limit:'El motor alcanzó su límite seguro de memoria.',
 resource_admission:'No hay memoria libre suficiente para preparar esta voz. No se cambió de voz.',
 watchdog_timeout:'El motor alcanzó su límite de tiempo y detuvo la generación.',
 generation_timeout:'El motor alcanzó su límite de tiempo y detuvo la generación.',
 cancelled:'La generación de voz se canceló.',
 server_restarted:'Voice Studio se reinició durante la generación. No se reintentó automáticamente.'
};
export class AlfredStudioProvider {
 readonly id='alfred-voice-studio';
 constructor(private baseUrl:string,private getToken:()=>string|Promise<string>,private voiceId:string,private language='es',private profile='conversation'){
  const u=new URL(baseUrl);if(u.protocol!=='http:'||!['localhost','127.0.0.1'].includes(u.hostname))throw Error('La API debe ser local.');
 }
 private async call(path:string,method='GET',body?:unknown,signal?:AbortSignal){
  const token=await this.getToken();
  let r:Response;
  try{r=await fetch(new URL('/api/v1/'+path,this.baseUrl),{method,signal:AbortSignal.any([signal||new AbortController().signal,AbortSignal.timeout(15000)]),redirect:'error',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});}
  catch(error){if(signal?.aborted)throw error;if((error as Error).name==='TimeoutError')throw new StudioSpeechError('http_timeout','Voice Studio no respondió a una petición HTTP en 15 segundos. Esto no acredita el desenlace del trabajo.');throw error;}
  if(!r.ok){const error=await r.json().catch(()=>null);const code=codeOf(error?.error?.code||'http_'+r.status);throw new StudioSpeechError(code,descriptions[code]||(typeof error?.error?.message==='string'?error.error.message:undefined)||('Voice Studio HTTP '+r.status+(r.status===401?': autenticación local rechazada.':'.')));}
  return r;
 }
 private validateJob(job:any,requestId:string){
  if(typeof job.id!=='string'||!/^[a-z0-9-]{1,100}$/i.test(job.id)||job.voice_id!==this.voiceId||job.request_id!==requestId)throw new StudioSpeechError('job_identity','La respuesta no corresponde a la voz o solicitud.',requestId);
 }
 private async audio(job:any,requestId:string,signal:AbortSignal){
  if(job.speech_plan&&(!job.result?.completion?.all_segments_generated||!job.result?.completion?.assembly_verified||job.result.segment_count!==job.speech_plan.segments?.length))throw new StudioSpeechError('incomplete_audio','No se verificó la entrega de todos los segmentos. El audio parcial no se reproducirá.',requestId,job.id);
  const response=await this.call('jobs/'+encodeURIComponent(job.id)+'/audio','GET',undefined,signal);
  if(Number(response.headers.get('content-length')||0)>50000000)throw Error('Audio demasiado grande.');
  const bytes=new Uint8Array(await response.arrayBuffer());
  if(bytes.length<44||bytes.length>50000000||String.fromCharCode(...bytes.subarray(0,4))!=='RIFF'||String.fromCharCode(...bytes.subarray(8,12))!=='WAVE')throw Error('WAV no válido.');
  signal.throwIfAborted();
  const audioSha256=createHash('sha256').update(bytes).digest('hex');
  if(job.result?.audio_sha256&&job.result.audio_sha256!==audioSha256)throw new StudioSpeechError('audio_digest','El WAV recibido no coincide con el generado.',requestId,job.id);
  return {audioBase64:Buffer.from(bytes).toString('base64'),mimeType:'audio/wav',text:job.text||'',jobId:job.id,requestId,voiceId:this.voiceId,engineId:job.engine_id,audioSha256,delivery:'complete_file',provider:this.id};
 }
 async downloadCompleted(jobId:string,requestId:string,options:StudioSpeechOptions={}){
  if(!/^[a-z0-9-]{1,100}$/i.test(jobId))throw Error('Identificador de muestra inválido.');
  const signal=AbortSignal.any([options.signal||new AbortController().signal,AbortSignal.timeout(30000)]);
  const job=await(await this.call('jobs/'+encodeURIComponent(jobId),'GET',undefined,signal)).json();
  this.validateJob(job,requestId);
  if(job.status!=='completed')throw new StudioSpeechError('audio_not_ready','La muestra preparada no está completada.',requestId,jobId);
  return this.audio(job,requestId,signal);
 }
 async synthesize(text:string,options:StudioSpeechOptions={}){
  const started=performance.now();text=faithfulSpeechText(text);
  const requestId=options.requestId||crypto.randomUUID();let jobId:string|undefined,terminal=false,submitted=false,cancelSent=false;
  const signal=AbortSignal.any([options.signal||new AbortController().signal,AbortSignal.timeout(options.timeoutMs||150000)]);
  const emit=(phase:string,status?:string,code?:string)=>{try{options.onEvent?.({requestId,jobId,voiceId:this.voiceId,phase,status,code,elapsedMs:performance.now()-started})}catch{/* Observers cannot change synthesis. */}};
  const cancel=()=>{if(cancelSent||terminal||!submitted)return;cancelSent=true;void this.call('jobs/cancel-request','POST',{request_id:requestId},AbortSignal.timeout(5000)).catch(()=>{});};
  signal.addEventListener('abort',cancel,{once:true});
  try{
   signal.throwIfAborted();submitted=true;emit('submitting');
   let job=await(await this.call('jobs','POST',{text,voice_id:this.voiceId,request_id:requestId,settings:{language:this.language,profile:this.profile,use_cache:false}},signal)).json();
   this.validateJob(job,requestId);jobId=job.id;emit('accepted',job.status);let status=job.status;
   while(job.status==='queued'||job.status==='running'){
    await new Promise<void>((resolve,reject)=>{const stop=()=>{clearTimeout(timer);reject(signal.reason)};const timer=setTimeout(()=>{signal.removeEventListener('abort',stop);resolve()},250);signal.addEventListener('abort',stop,{once:true});if(signal.aborted)stop();});
    job=await(await this.call('jobs/'+encodeURIComponent(jobId!),'GET',undefined,signal)).json();this.validateJob(job,requestId);
    if(job.status!==status){status=job.status;emit('job_status',status);}
   }
   terminal=['completed','failed','cancelled'].includes(job.status);signal.throwIfAborted();
   if(job.status!=='completed'){const code=codeOf(job.error?.code||job.status);throw new StudioSpeechError(code,descriptions[code]||'La generación terminó sin audio: '+job.status+'.',requestId,jobId);}
   emit('downloading',job.status);const audio=await this.audio(job,requestId,signal);emit('delivered',job.status);
   return {...audio,text,adapterElapsedMs:performance.now()-started};
  }catch(error){
   cancel();const e=error instanceof StudioSpeechError?error:new StudioSpeechError(signal.aborted?(options.signal?.aborted?'client_cancelled':'client_timeout'):'transport_error',signal.aborted?(options.signal?.aborted?'Solicitud de voz cancelada.':'ALFRED agotó su espera de 150 segundos y solicitó cancelar el trabajo; consulte su estado final.'):(error instanceof Error?error.message:'Falló el transporte de voz.'),requestId,jobId);
   e.requestId??=requestId;e.jobId??=jobId;emit('failed',terminal?'terminal':'unconfirmed',e.code);throw e;
  }finally{signal.removeEventListener('abort',cancel);}
 }
}
