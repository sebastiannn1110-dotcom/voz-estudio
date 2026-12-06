"""Independent ctypes adapter for pinned qwentts.cpp ABI 6, private reusable references."""
import ctypes as c,hashlib,json,os,time,wave,re
from pathlib import Path
import numpy as np
import soundfile as sf
FP=c.POINTER(c.c_float);IP=c.POINTER(c.c_int32)
def file_sha(path):
 digest=hashlib.sha256()
 with Path(path).open('rb') as file:
  while block:=file.read(1024*1024):digest.update(block)
 return digest.hexdigest()
def validate_reference(spk,codes,frames):
 if spk.dtype!=np.float32 or spk.ndim!=1 or spk.size!=1024 or not np.isfinite(spk).all():raise ValueError('Invalid speaker features for pinned Base 0.6B model')
 if codes.dtype!=np.int32 or codes.ndim!=1 or not 1<=frames<=1500 or codes.size!=16*frames or np.any(codes<0) or np.any(codes>=2048):raise ValueError('Invalid reference codes')
def segment_text(text):
 if len(text.split())<=40:return [text]
 segments=[];pending=''
 for sentence in re.split(r'(?<=[.!?])\s+',text.strip()):
  words=sentence.split()
  for start in range(0,len(words),35):
   part=' '.join(words[start:start+35])
   if pending and len((pending+' '+part).split())>35:segments.append(pending);pending=''
   pending=(pending+' '+part).strip()
 if pending:segments.append(pending)
 assert ' '.join(segments).split()==text.split(),'Segmentation must preserve every input token'
 return segments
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
  dll=next(build.glob('*qwen.dll'));self.lib=c.CDLL(str(dll));lib=self.lib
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
  if key in self.references:return *self.references[key],'memory',0.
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
  self.references[key]=(spk,codes,frames)
  return spk,codes,frames,origin,(time.perf_counter()-started)*1000
 def synthesize(self,request,wire):
  started=time.perf_counter();cpu=time.process_time();voice=request['voice'];output=Path(request['output']);settings=request['settings']
  spk,codes,frames,reuse,reference_ms=self.reference(voice);params=TTS();self.lib.qt_tts_default_params(c.byref(params));assert params.abi_version==6
  params.text=request['text'].encode('utf-8');params.lang=b'english' if settings.get('language')=='en' else b'spanish';params.seed=42;params.max_new_tokens=2048;params.ref_spk_emb=spk.ctypes.data_as(FP);params.ref_spk_dim=len(spk)
  if voice.get('reference_mode')=='icl':params.ref_codes=codes.ctypes.data_as(IP);params.ref_T=frames;params.ref_text=voice['transcript'].encode('utf-8')
  params.max_new_tokens=int(os.getenv('AVS_CPP_MAX_NEW_TOKENS','2048'))
  if not 64<=params.max_new_tokens<=2048:raise ValueError('Unsupported generation safety bound')
  chunks=[];all_pcm=[];errors=[]
  callback_type=c.CFUNCTYPE(c.c_bool,FP,c.c_int,c.c_void_p)
  def on_chunk(samples,count,unused):
   try:
    floats=np.ctypeslib.as_array(samples,shape=(count,));assert np.isfinite(floats).all();pcm=(np.clip(floats,-1,32767/32768)*32768).astype('<i2').tobytes();seq=len(chunks)
    path=output.with_name(output.stem+f'.chunk-{seq:04d}.wav')
    with wave.open(str(path),'wb') as file:file.setparams((1,2,24000,0,'NONE','not compressed'));file.writeframes(pcm)
    item={'seq':seq,'sample_rate':24000,'frames':count,'duration_seconds':count/24000,'size_bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'worker_ready_ms':(time.perf_counter()-started)*1000}
    chunks.append(item);all_pcm.append(pcm);wire({'event':'chunk','chunk':item});return True
   except Exception as exc:errors.append(str(exc));return False
  callback=callback_type(on_chunk);params.on_chunk=c.cast(callback,c.c_void_p).value;segments=segment_text(request['text']);segment_results=[]
  if len(segments)>1:params.max_new_tokens=min(params.max_new_tokens,512)
  for segment in segments:
   params.text=segment.encode('utf-8');audio=Audio();begin_chunk=len(chunks);segment_start=time.perf_counter()
   status=self.lib.qt_synthesize(self.handle,c.byref(params),c.byref(audio));self.lib.qt_audio_free(c.byref(audio))
   if status or errors:raise RuntimeError('; '.join(errors) or self.lib.qt_last_error().decode('utf-8','replace'))
   sample_count=sum(x['frames'] for x in chunks[begin_chunk:])
   if sample_count>=params.max_new_tokens*1920:raise RuntimeError('Synthesis reached the token safety limit; output may be truncated and is not complete.')
   segment_results.append({'text_sha256':hashlib.sha256(segment.encode('utf-8')).hexdigest(),'words':len(segment.split()),'duration_seconds':sample_count/24000,'generation_ms':(time.perf_counter()-segment_start)*1000,'first_chunk_seq':begin_chunk,'chunk_count':len(chunks)-begin_chunk})
  pcm=b''.join(all_pcm)
  if not pcm:raise RuntimeError('Synthesis returned no audio chunks.')
  with wave.open(str(output),'wb') as file:file.setparams((1,2,24000,0,'NONE','not compressed'));file.writeframes(pcm)
  duration=len(pcm)/48000;elapsed=time.perf_counter()-started
  return {'duration_seconds':duration,'sample_rate':24000,'generation_ms':elapsed*1000,'cpu_seconds':time.process_time()-cpu,'streaming_kind':'native_progressive','chunks':chunks,'chunk_count':len(chunks),'segments':segment_results,'first_sentence_ready_ms':chunks[0]['worker_ready_ms'],'rtf':elapsed/duration,'reference_features_reused_from':reuse,'reference_processing_ms':reference_ms,'runtime_configuration':{'device':os.getenv('AVS_CPP_DEVICE','CPU'),'quantization':self.talker.name,'codec':self.codec.name,'seed':42,'max_new_tokens':params.max_new_tokens,'flash_attention_requested':self.use_fa,'abi':6,'revision':'2edb35f87b709a070b2d5379f77e5c52a1daa585','cpu_threads':max(1,(os.cpu_count() or 2)//2),'cpp_version':self.lib.qt_version().decode()},'original_format':'wav','converted':False}
