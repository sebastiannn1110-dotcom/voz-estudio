/** Server offsets are Unicode code points. Browser selection offsets are UTF-16. */
type Span = {start:number; end:number};
type Mapping = {
  original_start:number; original_end:number; spoken_start:number; spoken_end:number; kind:string;
};

export function fragmentOccurrences(text:string, fragment:string, range?:Span):Span[] {
  if (!fragment) return [];
  const matches:Span[] = [];
  const chars = Array.from(text);
  const beginning = range?.start ?? 0;
  const part = chars.slice(beginning,range?.end).join('');
  for (let i=part.indexOf(fragment); i>=0; i=part.indexOf(fragment,i+1)) {
    const start = beginning + Array.from(part.slice(0,i)).length;
    matches.push({start,end:start+Array.from(fragment).length});
  }
  return matches;
}

export function originalSegmentRange(segment:Span, mapping:Mapping[]):Span|null {
  const entries = mapping.filter(m=>m.spoken_end>segment.start && m.spoken_start<segment.end && m.spoken_end>m.spoken_start);
  if (!entries.length) return null;
  const first=entries[0], last=entries[entries.length-1];
  return {
    start:first.original_start+(first.kind==='unchanged'?Math.max(0,segment.start-first.spoken_start):0),
    end:last.original_end-(last.kind==='unchanged'?Math.max(0,last.spoken_end-segment.end):0)
  };
}

export function validateChunkOrder(chunks:{seq:number}[], next:number) {
  if (!Array.isArray(chunks) || chunks.length<next || chunks.some((c,i)=>c.seq!==i))
    throw new Error('Falta un fragmento o se alteró el orden de reproducción.');
}

export function availableAudio<T extends {id?:string;status?:string;audio_missing?:boolean}>(
  id:string|undefined, jobs:T[]
):T|undefined {
  return id?jobs.find(j=>j.id===id&&j.status==='completed'&&!j.audio_missing):undefined;
}

export function validatePlaybackEnd(played:number, expected:unknown) {
  if (!Number.isInteger(expected) || !played || expected!==played)
    throw new Error('Los fragmentos recibidos no completan el audio. Consulta el WAV del historial.');
}

export function blindExpectedText(job:{spoken_text?:string;text?:string;settings?:{commands_enabled?:boolean}}) {
  if(typeof job.spoken_text==='string')return job.spoken_text;
  const raw=(job.text??'').replace(/\[\/?emoci[oó]n(?:=[^\]]*)?\]|\[pausa=\d+ms\]/gi,'');
  return job.settings?.commands_enabled
    ? raw.replace(/^\s*(?:Lee(?: esto)?|Dilo) con [\wáéíóú]+:\s*/i,'')
    : raw;
}
