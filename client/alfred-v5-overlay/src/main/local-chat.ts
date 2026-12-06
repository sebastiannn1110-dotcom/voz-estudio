import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { app } from 'electron';
const base='http://127.0.0.1:8765/api/v1/';
const token=()=>readFileSync(join(process.env.LOCALAPPDATA||app.getPath('userData'),'AlfredVoiceStudio/data/access-token.txt'),'utf8').trim();
async function call(route:string,body?:unknown,signal?:AbortSignal){
 const response=await fetch(base+route,{method:body===undefined?'GET':'POST',headers:{Authorization:'Bearer '+token(),'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:signal||AbortSignal.timeout(5000),redirect:'error'});
 const result=await response.json();if(!response.ok)throw Error(result.message||'Error en el chat local.');return result;
}
export async function localChatStatus(){try{return await call('chat/status');}catch{return {available:false,model:'qwen3:1.7b',reason:'Inicie ALFRED V5 para disponer del servicio de chat local.'};}}
export async function cancelLocalChat(requestId:string){return call('chat/cancel-request',{request_id:requestId},AbortSignal.timeout(15000));}
export async function generateLocalChat(messages:Array<{role:'user'|'assistant';content:string}>,requestId:string,signal:AbortSignal){
 const combined=AbortSignal.any([signal,AbortSignal.timeout(210000)]);
 const abort=()=>{void cancelLocalChat(requestId).catch(()=>{});};combined.addEventListener('abort',abort,{once:true});
 try{
  combined.throwIfAborted();const response=await call('chat',{request_id:requestId,messages},combined);combined.throwIfAborted();
  if(response.id!==requestId||response.status!=='completed'||!response.result?.text)throw Error(response.error?.message||'El modelo no devolvió una respuesta completa.');
  return response.result;
 }finally{combined.removeEventListener('abort',abort);}
}
