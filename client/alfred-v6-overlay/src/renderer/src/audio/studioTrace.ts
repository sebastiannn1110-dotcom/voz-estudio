import type { SpeechResult } from '../../../main/types';
/** Bounded, opt-in observer events contain correlation metadata, never text/audio/keys. */
export function studioTrace(event:string,speech?:SpeechResult,extra:Record<string,unknown>={}){
 if(typeof window==='undefined'||typeof window.dispatchEvent!=='function')return;
 const {jobId,requestId,voiceId,engineId,audioSha256,delivery,adapterElapsedMs}=speech||{};
 const detail={event,at:performance.now(),wall_clock_ms:performance.timeOrigin+performance.now(),jobId,requestId,voiceId,engineId,audioSha256,delivery,adapterElapsedMs,...extra};
 window.dispatchEvent(new CustomEvent('alfred-voice-trace',{detail}));
 void window.alfred?.voiceTrace?.(detail).catch(()=>{});
}
