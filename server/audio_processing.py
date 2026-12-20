"""Conservative, optional processing. Energy analysis is never called speech verification."""
import hashlib,math,re,unicodedata
from pathlib import Path
import numpy as np
import soundfile as sf

def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
 return h.hexdigest()

def stats(audio,sr):
 if isinstance(sr,bool) or not isinstance(sr,(int,np.integer)) or sr<=0:raise ValueError('Frecuencia inválida.')
 x=np.asarray(audio,dtype=np.float64)
 if x.ndim==1:x=x[:,None]
 if x.ndim!=2 or not x.shape[0] or not x.shape[1] or not np.isfinite(x).all():raise ValueError('Audio vacío o no finito.')
 peak=float(np.max(np.abs(x)));scale=max(1.,peak);power=np.mean((x/scale)**2,axis=1)
 window=max(1,round(sr*.02));starts=np.arange(0,len(x),window);counts=np.minimum(window,len(x)-starts)
 energy=np.sqrt(np.add.reduceat(power,starts)/counts)*scale
 return dict(peak=peak,rms=float(np.sqrt(np.mean(power))*scale),clipped_fraction=float(np.mean(np.abs(x)>=.999)),silence_fraction=float(counts[energy<.001].sum()/len(x)),activity_method='energy_estimate',speech_verified=None,silence_threshold_rms=.001,limitation='La energía no distingue habla humana, música y ruido.')

def process_sample(source,dest,start,end,normalize=False):
 source,dest=Path(source),Path(dest)
 if source.resolve()==dest.resolve():raise ValueError('El derivado debe tener otra ruta.')
 if isinstance(start,bool) or isinstance(end,bool) or not isinstance(normalize,bool):raise ValueError('Parámetros inválidos.')
 try:start,end=float(start),float(end)
 except (ValueError,TypeError,OverflowError) as exc:raise ValueError('Tiempos inválidos.') from exc
 if not math.isfinite(start) or not math.isfinite(end) or start<0 or not 3<=end-start<=60:raise ValueError('Seleccione entre 3 y 60 segundos con tiempos finitos.')
 with sf.SoundFile(source) as reader:
  if reader.format not in {'WAV','WAVEX','RF64'}:raise ValueError('Se requiere WAV real.')
  sr=reader.samplerate
  if end>reader.frames/sr:raise ValueError('El fragmento excede el original.')
  first,last=math.ceil(start*sr),math.floor(end*sr)
  if not 3<=(last-first)/sr<=60:raise ValueError('Duración fuera de límites.')
  reader.seek(first);segment=reader.read(last-first,dtype='float64',always_2d=True)
 original_analysis=stats(segment,sr);mono=segment.mean(axis=1);before=stats(mono,sr)
 applied=bool(normalize and before['rms']>=.001);gain=min(10**(.3),10**(-.15)/before['peak']) if applied else 1.
 mono*=gain;clamped=int(np.count_nonzero((mono<-1)|(mono>32767/32768)));source_sha=sha(source)
 created=False
 try:
  with dest.open('xb') as handle:
   created=True;sf.write(handle,mono,sr,format='WAV',subtype='PCM_16')
  rendered,rendered_sr=sf.read(dest,dtype='float64',always_2d=True)
  return dict(sha256=sha(dest),source_sha256=source_sha,sample_rate=sr,channels=1,duration_seconds=len(rendered)/rendered_sr,analysis=stats(rendered,rendered_sr),source_segment_analysis=original_analysis,processing=dict(start_seconds=first/sr,end_seconds=last/sr,normalization_requested=normalize,normalization_applied=applied,gain_db=float(20*np.log10(gain)),normalization_skipped_reason='rms_below_0.001' if normalize and not applied else None,samples_clamped_for_pcm=clamped,original_preserved=True,output_subtype='PCM_16',mono_downmix='arithmetic_mean'))
 except Exception:
  if created:dest.unlink(missing_ok=True)
  raise

NEGATIONS=set('no not never neither nor without none nothing nobody cannot nunca jamás jamas ni sin ningún ningun ninguna ninguno nadie nada tampoco'.split())
WORDS=re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?: +[^\W\d_]+(?:['’][^\W\d_]+)*)*")
def pronounce(text,entries):
 if not isinstance(text,str) or not isinstance(entries,list) or len(entries)>50:raise ValueError('Use hasta 50 entradas.')
 pairs=[];seen=set();changes=[]
 for entry in entries:
  if not isinstance(entry,dict):raise ValueError('Entrada inválida.')
  values=[entry.get('source'),entry.get('target')]
  if not all(isinstance(v,str) for v in values):raise ValueError('Se requieren palabras.')
  source,target=(unicodedata.normalize('NFC',v.strip()) for v in values)
  priority=entry.get('priority',0)
  if type(priority) is not int or not 0<=priority<=100:raise ValueError('La prioridad debe ser un entero entre 0 y 100.')
  for value in (source,target):
   if not 1<=len(value)<=256 or not WORDS.fullmatch(value) or any(not(ch.isalpha() or ch in " '’") for ch in value):raise ValueError('Solo palabras y espacios; sin cifras ni símbolos.')
   if any(w in NEGATIONS or w.endswith("n't") for w in value.casefold().replace('’',"'").split()):raise ValueError('No se pueden transformar negaciones.')
  if source.casefold() in seen:raise ValueError('Entrada duplicada.')
  seen.add(source.casefold());pairs.append((source,target,priority))
 if not pairs:return text,changes
 # Match a canonical copy and map every match to the author's code points.
 # All source offsets and unchanged characters still address the exact input.
 normalized=[];boundaries={0:0};length=0
 for cluster in re.finditer(r'.[\u0300-\u036f]*',text,re.S):
  spelling=unicodedata.normalize('NFC',cluster[0])
  normalized.append(spelling);length+=len(spelling);boundaries[length]=cluster.end()
 lookup=''.join(normalized);matches=[]
 for source,target,priority in pairs:
  pattern=r"(?<![\w'’\u0300-\u036f])"+re.escape(source)+r"(?![\w'’\u0300-\u036f])"
  for m in re.finditer(pattern,lookup,re.I):
   if m.start() in boundaries and m.end() in boundaries:
    start,end=boundaries[m.start()],boundaries[m.end()]
    matches.append((-priority,start,-(end-start),end,target))
 occupied=bytearray(len(text))
 for negative_priority,start,_,end,target in sorted(matches):
  if any(occupied[start:end]):continue
  changes.append(dict(source=text[start:end],target=target,start=start,end=end,priority=-negative_priority))
  occupied[start:end]=b'\1'*(end-start)
 changes.sort(key=lambda rule:rule['start'])
 parts=[];cursor=0
 for change in changes:
  parts.extend((text[cursor:change['start']],change['target']));cursor=change['end']
 return ''.join(parts)+text[cursor:],changes

ABBREVIATIONS=set('mr mrs ms dr dra prof sr sra srta ud uds vs etc ej p pp ee uu aprox fig num núm art ing lic st jr'.split())
def segment_text(text,max_chars=300):
 if not isinstance(text,str) or isinstance(max_chars,bool) or not isinstance(max_chars,int) or max_chars<1:raise ValueError('Segmentación inválida.')
 boundaries=[]
 for m in re.finditer(r'(\S+)(\s+)',text):
  pos=m.end()
  if pos==len(text):continue
  token=m.group(1).rstrip('"\'”’)]}»');following=text[pos:pos+16].lstrip('"\'“‘([{«')
  if not token or not following:continue
  abbreviation=token.endswith('.') and (token[:-1].casefold() in ABBREVIATIONS or re.fullmatch(r'(?:[^\W\d_]\.)+',token))
  numeric=following[0].isdigit() and (token[-1].isdigit() or token in {'+','-','−'})
  if abbreviation or numeric:continue
  sentence=token.endswith(('.','!','?')) and (following[0].isupper() or following[0] in '¿¡')
  boundaries.append((pos,sentence))
 chunks=[];start=index=0
 while start<len(text):
  if len(text)-start<=max_chars or index==len(boundaries):chunks.append(text[start:]);break
  stop=index
  while stop<len(boundaries) and boundaries[stop][0]<=start+max_chars:stop+=1
  candidates=[i for i in range(index,stop) if boundaries[i][1]]
  chosen=candidates[-1] if candidates else max(index,stop-1);end=boundaries[chosen][0]
  chunks.append(text[start:end]);start,index=end,chosen+1
 return chunks
