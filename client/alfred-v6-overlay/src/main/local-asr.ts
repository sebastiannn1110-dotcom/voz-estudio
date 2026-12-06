import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { CaptureMetadata, TranscriptionResult } from './types';
const base='http://127.0.0.1:8765/api/v1/';
async function call(route:string,body?:unknown,signal?:AbortSignal){
 const token=readFileSync(join(process.env.LOCALAPPDATA!,'AlfredVoiceStudio/data/access-token.txt'),'utf8').trim();
 const response=await fetch(base+route,{method:body===undefined?'GET':'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:signal||AbortSignal.timeout(5000),redirect:'error'});
 const result=await response.json();if(!response.ok)throw Error(result.message||'Falló el reconocimiento local.');return result;
}
export async function localAsrStatus(){try{return await call('asr/status');}catch{return {available:false,reason:'Inicie ALFRED V6 para transcribir localmente.'};}}
export async function cancelLocalAsr(requestId:string){return call('asr/cancel-request',{request_id:requestId},AbortSignal.timeout(15000));}
export async function recordAsrReview(asrId:string,turnId:string,text:string,mode:string){return call('asr/review',{asr_request_id:asrId,turn_id:turnId,submitted_text:text,mode});}
export async function transcribeLocalAudio(audio:string,mime:string,requestId:string,capture:CaptureMetadata,signal:AbortSignal):Promise<TranscriptionResult>{
 const combined=AbortSignal.any([signal,AbortSignal.timeout(210000)]);
 const abort=()=>{void cancelLocalAsr(requestId).catch(()=>{});};combined.addEventListener('abort',abort,{once:true});
 try{
  combined.throwIfAborted();const r=await call('asr',{request_id:requestId,audio_base64:audio,mime,capture},combined);combined.throwIfAborted();
  if(r.id!==requestId||r.status!=='completed'||typeof r.result?.text!=='string')throw Error(r.error?.message||'Transcripción no completada.');
  return {text:r.result.text,durationMs:r.result.total_server_ms,requestId,attemptId:r.attempt_id,capture,audioSha256:r.audio_sha256,model:r.result.model};
 }finally{combined.removeEventListener('abort',abort);}
}
