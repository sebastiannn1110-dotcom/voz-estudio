import { app } from 'electron';
import { readFileSync, writeFileSync, mkdirSync, existsSync, renameSync } from 'node:fs';
import { join } from 'node:path';
import { AlfredStudioProvider, type StudioSpeechOptions } from './alfred-main-adapter';
export type StudioConfig = {enabled:boolean; engine:'piper'|'qwen_cpp'; voiceId:string; profile:'fast'|'quality'; fastVoiceId:string; qualityVoiceId:string; fallbackVoiceId:string};
const defaults:StudioConfig={enabled:false,engine:'piper',voiceId:'piper-es-mx-ald',profile:'fast',fastVoiceId:'piper-es-mx-ald',qualityVoiceId:'',fallbackVoiceId:''};
const configPath=()=>join(app.getPath('userData'),'voice-studio.json');
export function studioConfig():StudioConfig {return existsSync(configPath())?{...defaults,...JSON.parse(readFileSync(configPath(),'utf8')),fallbackVoiceId:''}: {...defaults};}
const token=()=>readFileSync(join(process.env.LOCALAPPDATA||app.getPath('userData'),'AlfredVoiceStudio','data','access-token.txt'),'utf8').trim();
async function api(path:string){const r=await fetch('http://127.0.0.1:8765/api/v1/'+path,{headers:{Authorization:'Bearer '+token()},signal:AbortSignal.timeout(5000),redirect:'error'});if(!r.ok)throw Error('Voice Studio HTTP '+r.status);return r.json();}
export async function studioVoices(){return (await api('voices')).filter((v:any)=>v.status==='available'&&!v.archived&&!v.revoked).map((v:any)=>({id:v.id,name:v.name,engine_id:v.engine_id,languages:v.languages}));}
function selected(c:StudioConfig){return {id:c.profile==='quality'?c.qualityVoiceId:c.fastVoiceId,engine:c.profile==='quality'?'qwen_cpp':'piper'};}
export async function saveStudioConfig(input:unknown){
 if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Configuración de voz inválida.');
 const c=input as StudioConfig;if(Object.keys(c).some(k=>!(k in defaults))||typeof c.enabled!=='boolean'||!['piper','qwen_cpp'].includes(c.engine)||!['fast','quality'].includes(c.profile))throw Error('Opciones de voz inválidas.');
 for(const k of ['voiceId','fastVoiceId','qualityVoiceId','fallbackVoiceId'] as const)if(typeof c[k]!=='string'||c[k].length>100)throw Error('Identificador de voz inválido.');
 if(c.fallbackVoiceId)throw Error('El cambio automático de voz está deshabilitado.');
 const voices=await studioVoices();
 for(const [id,engine] of [[c.fastVoiceId,'piper'],[c.qualityVoiceId,'qwen_cpp']])if(id&&!voices.some((v:any)=>v.id===id&&v.engine_id===engine))throw Error('La voz no corresponde al motor de su perfil.');
 const target=selected(c);if(c.engine!==target.engine||c.voiceId!==target.id||c.enabled&&!target.id)throw Error('Seleccione una voz compatible para el perfil activo.');
 mkdirSync(app.getPath('userData'),{recursive:true});writeFileSync(configPath()+'.tmp',JSON.stringify(c));renameSync(configPath()+'.tmp',configPath());return c;
}
export async function studioAvailable(){try{const c=studioConfig();if(!c.enabled)return false;const target=selected(c);return (await studioVoices()).some((v:any)=>v.id===target.id&&v.engine_id===target.engine);}catch{return false;}}
export async function studioSpeech(text:string,options:StudioSpeechOptions){
 const c=studioConfig();if(!c.enabled)throw Error('Lectura de Voice Studio desactivada.');
 if(!text.trim()||text.length>5000)throw Error('La lectura admite de 1 a 5000 caracteres.');
 const voices=await studioVoices();options.signal?.throwIfAborted();const target=selected(c);
 const voice=voices.find((v:any)=>v.id===target.id&&v.engine_id===target.engine);
 if(!voice)throw Error('La voz seleccionada no está disponible. Seleccione otra explícitamente.');
 return new AlfredStudioProvider('http://127.0.0.1:8765',token,voice.id,voice.languages[0],c.profile==='fast'?'conversation':'studio').synthesize(text,options);
}
