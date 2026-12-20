import {useEffect,useRef,useState} from 'react';
import {validateChunkOrder,validatePlaybackEnd} from './readingFragments';
type Item=Record<string,any>;
/** Real sentence WAVs; one playing source plus at most one prefetched decoded chunk. */
export function SentencePlayer({job,requestStart,api}:{job:Item;requestStart:number;api:(p:string,m?:string,b?:any)=>Promise<any>}){
 const context=useRef<AudioContext|null>(null),epoch=useRef(0),abort=useRef<AbortController|null>(null),sources=useRef(new Set<AudioBufferSourceNode>()),probe=useRef<AudioWorkletNode|null>(null),stopWait=useRef<(()=>void)|null>(null),started=useRef(false),[state,S]=useState('Listo para reproducir por frases'),[running,R]=useState(false),[paused,P]=useState(false),[error,E]=useState('');
 const report=(event:string,elapsed?:number)=>void api('/playback-events','POST',{job_id:job.id,origin:'studio',event,client_elapsed_ms:elapsed??performance.now()-requestStart}).catch(()=>{});
 useEffect(()=>{const owner=(event:Event)=>{if((event as CustomEvent).detail!=='sentence'&&context.current)void stop()};window.addEventListener('avs-player-owner',owner);return()=>window.removeEventListener('avs-player-owner',owner)},[job.id]);
 async function stop(cancelJob=false){const begin=performance.now();epoch.current++;abort.current?.abort();for(const source of sources.current){source.onended=null;try{source.stop()}catch{}source.disconnect()}sources.current.clear();const ac=context.current;context.current=null;if(ac&&ac.state==='running'&&probe.current){await new Promise<void>(resolve=>{const timer=setTimeout(()=>{stopWait.current=null;resolve()},300);stopWait.current=()=>{clearTimeout(timer);report('software_stopped',performance.now()-begin);resolve()}})}if(ac&&ac.state!=='closed')await ac.close();probe.current=null;R(false);P(false);S('Detenido');if(cancelJob)await api('/jobs/'+job.id+'/cancel','POST',{}).catch(()=>{})}
 useEffect(()=>{return()=>{epoch.current++;abort.current?.abort();for(const source of sources.current){try{source.stop()}catch{}source.disconnect()}sources.current.clear();if(context.current?.state!=='closed')void context.current?.close()}},[job.id]);
 async function play(){await stop();window.dispatchEvent(new CustomEvent('avs-player-owner',{detail:'sentence'}));const turn=++epoch.current;const ac=new AudioContext();context.current=ac;await ac.resume();await ac.audioWorklet.addModule('/audio-probe.js');const meter=new AudioWorkletNode(ac,'avs-audio-probe');probe.current=meter;meter.connect(ac.destination);meter.port.onmessage=({data})=>{if(data.kind==='signal'&&turn===epoch.current&&!started.current){started.current=true;S('Reproduciendo fragmentos');report('playing');report('output_signal')}if(data.kind==='level'&&data.peak<=.00001&&stopWait.current){const finish=stopWait.current;stopWait.current=null;finish()}};abort.current=new AbortController();started.current=false;R(true);P(false);E('');S('Recibiendo fragmentos');let next=0,scheduleAt=ac.currentTime+.06;
  try{while(turn===epoch.current){if(scheduleAt-ac.currentTime>4||sources.current.size>=2){await new Promise(r=>setTimeout(r,40));continue}const response=await fetch('/api/v1/jobs/'+job.id+'/chunks',{signal:abort.current.signal});if(!response.ok)throw Error('La generación terminó o se canceló.');
    const payload=await response.json();
    validateChunkOrder(payload.chunks,next);
    if(next===payload.chunks.length){
      if(payload.status==='completed'){
        const finished=await api('/jobs/'+job.id);
        if(finished.status!=='completed'||finished.audio_missing)throw Error('El WAV terminado ya no está disponible.');
        validatePlaybackEnd(next,finished.result?.chunk_count);
        break;
      }
      await new Promise(r=>setTimeout(r,70));continue;
    }
    const r=await fetch('/api/v1/jobs/'+job.id+'/chunks/'+next+'/audio',{signal:abort.current.signal});if(!r.ok)throw Error('Fragmento no disponible');const reader=r.body!.getReader(),parts:Uint8Array[]=[];while(true){const part=await reader.read();if(part.done)break;if(next===0&&!parts.length)report('first_byte');parts.push(part.value)}const bytes=await new Blob(parts as BlobPart[]).arrayBuffer();const buffer=await ac.decodeAudioData(bytes);if(turn!==epoch.current)return;if(next===0)report('decoded');const source=ac.createBufferSource();source.buffer=buffer;source.connect(meter);sources.current.add(source);scheduleAt=Math.max(scheduleAt,ac.currentTime+.02);source.start(scheduleAt);scheduleAt+=buffer.duration;source.onended=()=>{sources.current.delete(source);source.disconnect()};next++;
   }while(turn===epoch.current&&sources.current.size)await new Promise(r=>setTimeout(r,40));if(turn===epoch.current){S('Reproducción terminada');R(false);report('ended');if(ac.state!=='closed')await ac.close()}
  }catch(e){if(turn===epoch.current){E((e as Error).message);await stop()}}
 }
 async function pause(){const ac=context.current;if(!ac)return;if(paused){await ac.resume();P(false);S('Reproduciendo fragmentos');report('resumed')}else{await ac.suspend();P(true);S('En pausa');report('paused')}}
 return <section className="panel sentence-player"><h2>Reproducción progresiva</h2><p className="muted">En este equipo puede haber pausas entre fragmentos. Usa archivo completo para escuchar sin esas esperas. La pausa conserva el orden; detener descarta lo pendiente.</p><p aria-live="polite">{state}</p>{error&&<p role="alert" className="error-text">{error}</p>}<div className="actions"><button type="button" className="primary" disabled={running} onClick={()=>void play().catch(async e=>{E((e as Error).message);await stop()})}>Reproducir fragmentos</button><button type="button" className="secondary" disabled={!running} onClick={pause}>{paused?'Reanudar fragmentos':'Pausar fragmentos'}</button><button type="button" className="quiet" onClick={()=>stop(true)}>Detener fragmentos y generación</button></div></section>
}
