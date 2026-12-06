import {useEffect,useState} from 'react';
import type {StudioConfig} from '../../../main/studio-provider';
export function StudioSettings({onSaved,onBeforeChange}:{onSaved:()=>Promise<void>;onBeforeChange:()=>void}){
 const [c,C]=useState<StudioConfig|null>(null),[voices,V]=useState<Array<{id:string;name:string;engine_id:string}>>([]),[error,E]=useState(''),[saving,S]=useState(false);
 useEffect(()=>{window.alfred.studioConfig().then(C).catch(e=>E(e.message));window.alfred.studioVoices().then(V).catch(e=>E(e.message))},[]);
 if(!c)return <p>{error||'Consultando Voice Studio…'}</p>;
 function update(patch:Partial<StudioConfig>){onBeforeChange();C(old=>old?{...old,...patch}:old);E('Cambio pendiente de guardar.');}
 const selector=(key:'fastVoiceId'|'qualityVoiceId',label:string,engine:string)=><label>{label}<select aria-label={label} disabled={saving} value={c[key]} onChange={e=>update({[key]:e.target.value})}><option value="">Sin seleccionar</option>{voices.filter(v=>v.engine_id===engine).map(v=><option key={v.id} value={v.id}>{v.name} · {v.engine_id}</option>)}</select></label>;
 return <section className="studio-settings"><details open><summary>Voz local de ALFRED</summary><form onSubmit={e=>{e.preventDefault();if(saving)return;onBeforeChange();S(true);const engine=c.profile==='quality'?'qwen_cpp':'piper';const value={...c,engine,voiceId:c.profile==='quality'?c.qualityVoiceId:c.fastVoiceId,fallbackVoiceId:''} as StudioConfig;window.alfred.saveStudioConfig(value).then(async saved=>{C(saved);await onSaved();E('Configuración guardada.')}).catch(e=>E(e.message)).finally(()=>S(false))}}>
 <label><input aria-label="Activar lectura local" type="checkbox" disabled={saving} checked={c.enabled} onChange={e=>update({enabled:e.target.checked})}/>Activar lectura local</label>
 <label>Perfil activo<select aria-label="Perfil activo" disabled={saving} value={c.profile} onChange={e=>update({profile:e.target.value as 'fast'|'quality'})}><option value="fast">Conversación rápida · Piper</option><option value="quality">Mi voz · Qwen CPP CPU</option></select></label>
 {selector('fastVoiceId','Voz de conversación rápida','piper')}{selector('qualityVoiceId','Mi voz clonada','qwen_cpp')}
 <p>Mi voz prepara el archivo completo antes de reproducirlo. La espera depende de la longitud del texto. Calidad auditiva pendiente de evaluación.</p>
 <button disabled={saving}>Guardar voz local</button><p role="status">{error}</p></form></details></section>;
}
