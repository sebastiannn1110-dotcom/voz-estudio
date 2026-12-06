"""Persistent isolated inference worker; PCM chunks are emitted only after real synthesis."""
import contextlib,gc,hashlib,json,os,sys,time,wave,uuid
from pathlib import Path
for stream in (sys.stdin,sys.stdout,sys.stderr):
 if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='strict')
models={};prompts={};worker_instance=str(uuid.uuid4())
def wire(value):
 print(json.dumps(value,ensure_ascii=False),file=sys.__stdout__,flush=True)
def load(request):
 key=(request['engine_id'],request['model_path'])
 cold=key not in models
 started=time.perf_counter()
 if cold:
  models.clear();prompts.clear();gc.collect()
  if key[0]=='piper':
   from piper_tts import PiperVoice
   from piper_tts.config import PiperConfig
   import onnxruntime as ort
   # Bound intra-op work on this shared CPU; no dependency or model mutation.
   options=ort.SessionOptions()
   options.intra_op_num_threads=max(1,min(8,int(os.getenv('AVS_PIPER_CPU_THREADS','2'))))
   options.inter_op_num_threads=1
   options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
   options.add_session_config_entry('session.intra_op.allow_spinning','0')
   options.add_session_config_entry('session.inter_op.allow_spinning','0')
   models[key]=PiperVoice(config=PiperConfig.from_dict(json.loads(Path(key[1]+'.json').read_text('utf-8'))),session=ort.InferenceSession(key[1],sess_options=options,providers=['CPUExecutionProvider']),download_dir=Path.cwd())
  elif key[0]=='qwen':
   import torch
   from qwen_tts import Qwen3TTSModel
   torch.set_num_threads(4)
   models[key]=Qwen3TTSModel.from_pretrained(key[1],device_map='cpu',dtype=torch.float32,attn_implementation='eager',local_files_only=True)
  elif key[0]=='qwen_cpp':
   from server.engines.qwen_cpp import QwenCpp
   models[key]=QwenCpp(key[1])
  else:raise ValueError('Unsupported engine')
 return models[key],cold,(time.perf_counter()-started)*1000
def run(request):
 started=time.perf_counter();cpu_started=time.process_time()
 model,cold,load_ms=load(request)
 after_load=time.perf_counter()
 def boundaries(result):
  finish=time.perf_counter()
  result['timing_boundaries']={'worker_total_ms':(finish-started)*1000,'model_load_ms':load_ms,'generation_after_load_ms':(finish-after_load)*1000,'legacy_generation_includes_load':request['engine_id']!='qwen_cpp','process_id':os.getpid(),'worker_instance':worker_instance,'clock':'time.perf_counter','queue_ms':None}
  return result
 if request.get('operation')=='preload':return {'load_ms':load_ms,'cold_model_load':cold,'loaded':True}
 if request['engine_id']=='qwen_cpp':
  result=model.synthesize(request,wire);result.update(load_ms=load_ms,cold_model_load=cold);return boundaries(result)
 output=Path(request['output']);settings=request['settings'];engine=request['engine_id']
 chunks=[];first=None;total_bytes=0
 if engine=='piper':
  from piper_tts import SynthesisConfig
  from server.audio_processing import segment_text
  import numpy as np
  sr=model.config.sample_rate
  config=SynthesisConfig(length_scale=1/float(settings.get('speed',1)),speaker_id=request['voice'].get('speaker_id'),normalize_audio=True)
  segments=segment_text(request['text'],350)
  with wave.open(str(output),'wb') as complete:
   complete.setparams((1,2,sr,0,'NONE','not compressed'))
   for segment_id,segment in enumerate(segments):
    for chunk in model.synthesize(segment,syn_config=config):
     pcm=chunk.audio_int16_bytes
     if chunks and settings.get('pause_seconds',0):
      pcm=b'\x00\x00'*int(sr*settings['pause_seconds'])+pcm
     total_bytes+=len(pcm)*2
     if total_bytes>120*1024*1024:raise ValueError('Generated audio exceeded reserved storage')
     seq=len(chunks);path=output.with_name(output.stem+f'.chunk-{seq:04d}.wav')
     with wave.open(str(path),'wb') as part:
      part.setparams((1,2,sr,0,'NONE','not compressed'));part.writeframes(pcm)
     complete.writeframes(pcm)
     info={'seq':seq,'segment_id':segment_id,'sample_rate':sr,'frames':len(pcm)//2,'duration_seconds':len(pcm)/(2*sr),'size_bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'worker_ready_ms':(time.perf_counter()-started)*1000}
     if first is None:first=info['worker_ready_ms']
     chunks.append(info);wire({'event':'chunk','chunk':info})
 elif engine=='qwen':
  import soundfile as sf
  voice=request['voice']
  reference_key=(voice['id'],voice.get('reference_mode','icl'),hashlib.sha256(Path(voice['sample_path']).read_bytes()).hexdigest(),voice.get('transcript',''))
  if reference_key not in prompts:prompts[reference_key]=model.create_voice_clone_prompt(ref_audio=voice['sample_path'],ref_text=voice.get('transcript') or None,x_vector_only_mode=voice.get('reference_mode')=='speaker_embedding_only')
  wavs,sr=model.generate_voice_clone(text=request['text'],language='English' if settings.get('language')=='en' else 'Spanish',voice_clone_prompt=prompts[reference_key],max_new_tokens=2048)
  sf.write(output,wavs[0],sr,subtype='PCM_16')
 else:raise ValueError('Unsupported engine')
 with wave.open(str(output),'rb') as wav:duration=wav.getnframes()/wav.getframerate();sr=wav.getframerate()
 return boundaries({'duration_seconds':duration,'sample_rate':sr,'original_format':'wav','model':Path(request['model_path']).stem,'generation_ms':(time.perf_counter()-started)*1000,'cpu_seconds':time.process_time()-cpu_started,'load_ms':load_ms,'cold_model_load':cold,'streaming_kind':'sentence_generation' if engine=='piper' and settings.get('delivery_mode')=='sentence' else 'completed_file','converted':False,'first_sentence_ready_ms':first,'chunks':chunks,'chunk_count':len(chunks),'segment_count':len(segments) if engine=='piper' else None,'rtf':(time.perf_counter()-started)/duration,'runtime_configuration':{'cpu_threads':model.session.get_session_options().intra_op_num_threads,'execution_mode':'sequential','thread_spinning':False} if engine=='piper' else {'device':'cpu','dtype':'float32','attention':'eager'}})
for line in sys.stdin:
 try:
  request=json.loads(line)
  with contextlib.redirect_stdout(sys.stderr):result=run(request)
  result['input_text_sha256']=hashlib.sha256(request['text'].encode('utf-8')).hexdigest()
  result['input_encoding']=sys.stdin.encoding
  wire({'ok':True,'result':result})
 except Exception as exc:
  import traceback
  traceback.print_exc(file=sys.stderr)
  wire({'ok':False,'error_type':type(exc).__name__,'error':str(exc)[:600]})
