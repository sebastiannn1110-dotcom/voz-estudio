"""Independent ctypes adapter for pinned qwentts.cpp ABI 6, private reusable references."""
import ctypes as c,hashlib,json,os,time,wave,re,sys,math
from pathlib import Path
import numpy as np
import soundfile as sf
FP=c.POINTER(c.c_float);IP=c.POINTER(c.c_int32)
MAX_REFERENCE_CACHE=8

def remember_reference(cache,key,value):
 # Insertion order supplies a bounded LRU for both native arrays and Python prompts.
 cache.pop(key,None);cache[key]=value
 while len(cache)>MAX_REFERENCE_CACHE:cache.pop(next(iter(cache)))
 return value

def reference_for_segment(request,segment):
 """Use only server-selected ICL references, never turn a style into spoken text."""
 voice=request['voice'];style=segment.get('style','neutral')
 references=request['settings'].get('_style_references',{})
 if not isinstance(references,dict):raise ValueError('Invalid style reference selection')
 selected=references.get(str(segment['seq']))
 if selected is None:
  if style!='neutral':raise ValueError('Missing ICL reference for requested style')
  return voice
 if (not isinstance(selected,dict) or selected.get('reference_mode')!='icl'
     or selected.get('parent_voice_id')!=voice.get('id') or selected.get('style')!=style
     or any(not isinstance(selected.get(k),str) or not selected[k].strip() or '\0' in selected[k]
            for k in ('id','sample_path','transcript'))):
  raise ValueError('Invalid ICL style reference')
 return selected

def sampling_variation(settings):
 if 'variation' not in settings:return None
 value=settings['variation']
 if type(value) not in (int,float) or not .1<=value<=1. or not math.isfinite(value):
  raise ValueError('Variation must be a finite number between 0.1 and 1.0')
 return float(value)

def segment_pause_after(segment,settings,segment_count):
 return segment.get('pause_after_ms',0) or (round(settings.get('pause_seconds',0)*1000) if segment['seq']<segment_count-1 else 0)
def file_sha(path):
 digest=hashlib.sha256()
 with Path(path).open('rb') as file:
  while block:=file.read(1024*1024):digest.update(block)
 return digest.hexdigest()
def validate_reference(spk,codes,frames):
 if spk.dtype!=np.float32 or spk.ndim!=1 or spk.size!=1024 or not np.isfinite(spk).all():raise ValueError('Invalid speaker features for pinned Base 0.6B model')
 if codes.dtype!=np.int32 or codes.ndim!=1 or not 1<=frames<=1500 or codes.size!=16*frames or np.any(codes<0) or np.any(codes>=2048):raise ValueError('Invalid reference codes')
def segment_text(text):
 from server.speech_plan import segment_spoken
 return [s['text'] for s in segment_spoken(text)]
class Init(c.Structure):
 _fields_=[('abi_version',c.c_int),('talker_path',c.c_char_p),('codec_path',c.c_char_p),('use_fa',c.c_bool),('clamp_fp16',c.c_bool),('max_batch',c.c_int),('codec_chunk_sec',c.c_float),('device',c.c_char_p)]
class Audio(c.Structure):
 _fields_=[('samples',FP),('n_samples',c.c_int),('sample_rate',c.c_int),('channels',c.c_int)]
class Reference(c.Structure):
 _fields_=[('ref_spk_emb',FP),('ref_spk_dim',c.c_int),('ref_codes',IP),('ref_T',c.c_int),('num_codebooks',c.c_int)]
class TTS(c.Structure):
 _fields_=[('abi_version',c.c_int)]+[(n,c.c_char_p) for n in ('text','lang','instruct','speaker')]+[('ref_audio_24k',FP),('ref_n_samples',c.c_int),('ref_text',c.c_char_p),('seed',c.c_int64),('max_new_tokens',c.c_int),('temperature',c.c_float),('top_k',c.c_int),('top_p',c.c_float),('repetition_penalty',c.c_float),('subtalker_temperature',c.c_float),('subtalker_top_k',c.c_int),('subtalker_top_p',c.c_float),('dump_dir',c.c_char_p)]+[(n,c.c_void_p) for n in ('cancel','cancel_user_data','on_chunk','on_chunk_user_data')]+[('ref_spk_emb',FP),('ref_spk_dim',c.c_int),('ref_codes',IP),('ref_T',c.c_int)]
class QwenCpp:
 def __init__(self,talker):
  self.root=Path(__file__).resolve().parents[2];self.talker=Path(talker);self.codec=self.talker.parent/'qwen-tokenizer-12hz-Q8_0.gguf'
  build=self.root/'.engines'/os.getenv('AVS_CPP_BUILD','qwentts-cpp-cpu');tool=self.root/'.tools/cpp-v3/llvm-mingw-20261202-ucrt-x86_64/bin'
  self.dirs=[os.add_dll_directory(str(p)) for p in (build,tool)]
  from server.engines import compact
  self.on_demand_rows=build.name==compact.ROWS_PROFILE
  self.compact_cpu=build.name in (compact.PROFILE,compact.ROWS_PROFILE)
  if self.on_demand_rows and not compact.rows_available(self.talker):
   raise RuntimeError('No coincide la biblioteca de filas con los pesos Q4.')
  if self.compact_cpu and not compact.verified_binary():
   raise RuntimeError('La DLL compacta no corresponde a la versión comprobada.')
  dll=compact.ROWS_DLL if self.on_demand_rows else compact.DLL if self.compact_cpu else next(build.glob('*qwen.dll'))
  self.lib=c.CDLL(str(dll));lib=self.lib
  if self.compact_cpu and lib.qt_compact_kv_positions()!=compact.KV_POSITIONS:
   raise RuntimeError('El tamaño KV no coincide con el perfil de CPU.')
  if self.on_demand_rows and (lib.qt_compact_embedding_bytes()!=255252480 or lib.qt_compact_embedding_max_rows()!=1024):
   raise RuntimeError('No coincide la tabla de filas bajo demanda.')
  self.eos_steps=[]
  log_type=c.CFUNCTYPE(None,c.c_int,c.c_char_p,c.c_void_p)
  def observe_log(level,message,unused):
   line=message.decode('utf-8','replace') if message else ''
   match=re.search(r'\[Pipeline\] EOS at step (\d+), stopping \(slot 0\)',line)
   if match:self.eos_steps.append(int(match[1]))
   sys.stderr.write(line+'\n')
  self.log_callback=log_type(observe_log)
  lib.qt_log_set.argtypes=[log_type,c.c_void_p];lib.qt_log_set(self.log_callback,None)
  self.cache_model_key=json.dumps({'format':2,'talker':file_sha(self.talker),'codec':file_sha(self.codec),'extractor':file_sha(dll),'preprocessing':'mono24k-f32-v1','device':os.getenv('AVS_CPP_DEVICE','CPU')},sort_keys=True)
  lib.qt_version.restype=c.c_char_p;lib.qt_last_error.restype=c.c_char_p
  lib.qt_init_default_params.argtypes=[c.POINTER(Init)];lib.qt_init.argtypes=[c.POINTER(Init)];lib.qt_init.restype=c.c_void_p
  lib.qt_tts_default_params.argtypes=[c.POINTER(TTS)];lib.qt_synthesize.argtypes=[c.c_void_p,c.POINTER(TTS),c.POINTER(Audio)];lib.qt_synthesize.restype=c.c_int
  lib.qt_extract_voice_ref.argtypes=[c.c_void_p,FP,c.c_int,c.POINTER(Reference)];lib.qt_extract_voice_ref.restype=c.c_int
  lib.qt_voice_ref_free.argtypes=[c.POINTER(Reference)];lib.qt_audio_free.argtypes=[c.POINTER(Audio)];lib.qt_free.argtypes=[c.c_void_p]
  params=Init();lib.qt_init_default_params(c.byref(params));assert params.abi_version==6,'Rebuild binding for changed ABI.'
  params.talker_path=str(self.talker).encode('utf-8');params.codec_path=str(self.codec).encode('utf-8');params.device=os.getenv('AVS_CPP_DEVICE','CPU').encode();params.max_batch=1;params.codec_chunk_sec=6
  params.use_fa=os.getenv('AVS_CPP_FLASH_ATTN','1')=='1';self.use_fa=bool(params.use_fa)
  self.handle=lib.qt_init(c.byref(params));self.references={}
  if not self.handle:raise RuntimeError(lib.qt_last_error().decode('utf-8','replace'))
 def reference(self,voice):
  path=Path(voice['sample_path']);reference_hash=hashlib.sha256(path.read_bytes()).hexdigest();model_key=self.cache_model_key
  key=hashlib.sha256((voice['id']+reference_hash+model_key).encode()).hexdigest();folder=path.parent.parent/'voice-features';folder.mkdir(exist_ok=True)
  prefix=hashlib.sha256(voice['id'].encode()).hexdigest();cached=folder/(prefix+'.'+key+'.npz');started=time.perf_counter()
  if key in self.references:return *remember_reference(self.references,key,self.references[key]),'memory',0.
  if cached.exists():
   if cached.stat().st_size>16*1024*1024:raise ValueError('Oversized reference cache')
   with np.load(cached,allow_pickle=False) as stored:spk=stored['speaker'].copy();codes=stored['codes'].copy();frames=int(stored['frames'])
   validate_reference(spk,codes,frames)
   origin='disk'
  else:
   x,sr=sf.read(path,dtype='float32');assert sr==24000 and x.ndim==1,'Reference must be mono 24 kHz.'
   x=np.ascontiguousarray(x);ref=Reference();status=self.lib.qt_extract_voice_ref(self.handle,x.ctypes.data_as(FP),len(x),c.byref(ref))
   if status:raise RuntimeError(self.lib.qt_last_error().decode('utf-8','replace'))
   try:
    spk=np.ctypeslib.as_array(ref.ref_spk_emb,shape=(ref.ref_spk_dim,)).copy();frames=ref.ref_T;codes=np.ctypeslib.as_array(ref.ref_codes,shape=(ref.num_codebooks*frames,)).copy()
   finally:self.lib.qt_voice_ref_free(c.byref(ref))
   validate_reference(spk,codes,frames)
   temporary=cached.with_suffix('.partial')
   with temporary.open('wb') as f:np.savez(f,speaker=spk,codes=codes,frames=frames)
   temporary.replace(cached);origin='extracted'
  remember_reference(self.references,key,(spk,codes,frames))
  return spk,codes,frames,origin,(time.perf_counter()-started)*1000
 def synthesize(self,request,wire):
  from server.engines.fidelity import request_segments,authorize_execution,PcmAssembly,qwen_reading_speed,stretch_pcm16,qwen_pcm16
  started=time.perf_counter();cpu=time.process_time();voice=request['voice'];output=Path(request['output']);settings=request['settings']
  segments=request_segments(request);selected_references=[reference_for_segment(request,s) for s in segments]
  variation=sampling_variation(settings);speed=qwen_reading_speed(request);assembly=PcmAssembly(output,24000,wire,started);active_segment=0
  reference_ms=0.;reference_origins=[];params=TTS();self.lib.qt_tts_default_params(c.byref(params));assert params.abi_version==6
  params.text=request['text'].encode('utf-8');params.lang=b'english' if settings.get('language','es').startswith('en') else b'spanish';params.seed=42;params.max_new_tokens=2048
  if variation is not None:params.temperature=variation
  params.max_new_tokens=int(os.getenv('AVS_CPP_MAX_NEW_TOKENS','2048'))
  if getattr(self,'compact_cpu',False):params.max_new_tokens=512
  if not 64<=params.max_new_tokens<=2048:raise ValueError('Unsupported generation safety bound')
  errors=[];pending_pcm=[];pending_frames=0;effect=None
  callback_type=c.CFUNCTYPE(c.c_bool,FP,c.c_int,c.c_void_p)
  def on_chunk(samples,count,unused):
   nonlocal pending_frames
   try:
    if count<=0:raise ValueError('Empty native audio callback')
    floats=np.ctypeslib.as_array(samples,shape=(count,));assert np.isfinite(floats).all();pcm=qwen_pcm16(floats,settings)
    if speed==1 and not effect:assembly.append(pcm,active_segment)
    else:
     if pending_frames+count>24000*180:raise ValueError('Buffered segment exceeded the speed-processing safety bound')
     pending_pcm.append(pcm);pending_frames+=count
    return True
   except Exception as exc:errors.append(str(exc));return False
  callback=callback_type(on_chunk);params.on_chunk=c.cast(callback,c.c_void_p).value;segment_results=[]
  if len(segments)>1:params.max_new_tokens=min(params.max_new_tokens,512)
  from server.speech_revision import reuse_segment
  for segment in segments:
   reused=reuse_segment(assembly,segment,settings.get('_reuse_segments',{}))
   if reused:
    segment_results.append(reused);continue
   selected=selected_references[segment['seq']]
   spk,codes,frames,reuse,elapsed_reference=self.reference(selected)
   if getattr(self,'compact_cpu',False) and selected.get('reference_mode')=='icl':
    from server.engines.compact_references import validate_encoded_take
    validate_encoded_take(settings['_speech_plan'],segment,selected,frames)
   reference_ms+=elapsed_reference;reference_origins.append(reuse)
   # Clear every conditioning field before switching ICL back to embedding-only.
   params.instruct=None;params.speaker=None;params.ref_audio_24k=FP();params.ref_n_samples=0
   params.ref_spk_emb=spk.ctypes.data_as(FP);params.ref_spk_dim=len(spk)
   params.ref_codes=IP();params.ref_T=0;params.ref_text=None
   if selected.get('reference_mode')=='icl':
    params.ref_codes=codes.ctypes.data_as(IP);params.ref_T=frames;params.ref_text=selected['transcript'].encode('utf-8')
   active_segment=segment['seq'];assembly.pause(segment.get('pause_before_ms',0),active_segment)
   params.text=segment['text'].encode('utf-8');audio=Audio();begin_chunk=len(assembly.chunks);segment_start=time.perf_counter()
   pending_pcm.clear();pending_frames=0;effect=segment.get('local_effect')
   authorize_execution(request,segment)
   self.eos_steps.clear()
   status=self.lib.qt_synthesize(self.handle,c.byref(params),c.byref(audio))
   # ABI 6 explicitly leaves `out` unused in callback mode (qwen.cpp:618).
   self.lib.qt_audio_free(c.byref(audio))
   if status or errors:raise RuntimeError('; '.join(errors) or self.lib.qt_last_error().decode('utf-8','replace'))
   sample_count=pending_frames if speed!=1 or effect else sum(x['frames'] for x in assembly.chunks[begin_chunk:])
   if sample_count<=0:raise RuntimeError('Synthesis returned no audio for a segment.')
   if sample_count>=(params.max_new_tokens-1)*1920:raise RuntimeError('token_limit: Synthesis reached the safety bound; output may be truncated and is not complete.')
   if len(self.eos_steps)!=1:raise RuntimeError('completion_unverified: Native engine did not report exactly one EOS; completion cannot be verified.')
   source_frames=sample_count
   if speed!=1 or effect:
    pcm=stretch_pcm16(b''.join(pending_pcm),24000,speed)
    speed_frames=len(pcm)//2
    if effect:
     from server.segment_effects import apply_effect
     pcm=apply_effect(pcm,24000,segment)
    assembly.append(pcm,active_segment);sample_count=len(pcm)//2
   segment_results.append({'segment_id':active_segment,'text_sha256':segment['text_sha256'],'words':len(segment['text'].split()),'speech_frames':sample_count,'duration_seconds':sample_count/24000,'generation_ms':(time.perf_counter()-segment_start)*1000,'first_chunk_seq':begin_chunk,'chunk_count':len(assembly.chunks)-begin_chunk,'conditioning':{'method':'reference_icl' if selected.get('reference_mode')=='icl' else 'speaker_embedding_only','reference_id':selected.get('id'),'style':segment.get('style','neutral'),'human_emotion_verified':False}})
   if effect:segment_results[-1]['local_effect']=effect
   if speed!=1:segment_results[-1]['speed_processing']=dict(method='wsola_pcm16_v1',speed=speed,source_frames=source_frames,output_frames=speed_frames,pitch_preserving=True)
   assembly.pause(segment_pause_after(segment,settings,len(segments)),active_segment)
  result=assembly.finish(segments,segment_results);elapsed=time.perf_counter()-started
  result['completion']['engine_eos_verified']=True
  result['completion']['eos_evidence']='Pinned ABI 6 native log callback, one EOS at slot 0 per sequential segment'
  result.update(generation_ms=elapsed*1000,cpu_seconds=time.process_time()-cpu,streaming_kind='native_progressive',rtf=elapsed/result['duration_seconds'],reference_features_reused_from=reference_origins[0] if len(set(reference_origins))==1 else 'mixed' if reference_origins else 'not_needed',reference_processing_ms=reference_ms,runtime_configuration={'device':os.getenv('AVS_CPP_DEVICE','CPU'),'quantization':self.talker.name,'codec':self.codec.name,'seed':42,'max_new_tokens':params.max_new_tokens,'temperature':float(params.temperature),'reference_cache_limit':MAX_REFERENCE_CACHE,'flash_attention_requested':self.use_fa,'abi':6,'revision':'2edb35f87b709a070b2d5379f77e5c52a1daa585','cpu_threads':max(1,(os.cpu_count() or 2)//2),'cpp_version':self.lib.qt_version().decode()},original_format='wav',converted=False)
  if getattr(self,'compact_cpu',False):
   result['runtime_configuration'].update(compact_cpu=True,kv_positions=1024,on_demand_rows=getattr(self,'on_demand_rows',False))
  if speed!=1:result['streaming_kind']='completed_file'
  return result
