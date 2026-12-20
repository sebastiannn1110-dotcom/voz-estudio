"""Persistent isolated inference worker; PCM chunks are emitted only after real synthesis."""
import contextlib,gc,hashlib,json,os,sys,time,wave,uuid
from pathlib import Path
for stream in (sys.stdin,sys.stdout,sys.stderr):
 if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='strict')
models={};prompts={};worker_instance=str(uuid.uuid4())
def wire(value):
 print(json.dumps(value,ensure_ascii=False),file=sys.__stdout__,flush=True)

def clone_prompt(model,voice):
 from server.engines.qwen_cpp import remember_reference
 key=(voice['id'],voice.get('reference_mode','icl'),hashlib.sha256(Path(voice['sample_path']).read_bytes()).hexdigest(),voice.get('transcript',''))
 if key in prompts:return remember_reference(prompts,key,prompts[key])
 prompt=model.create_voice_clone_prompt(ref_audio=voice['sample_path'],ref_text=voice.get('transcript') or None,x_vector_only_mode=voice.get('reference_mode')=='speaker_embedding_only')
 return remember_reference(prompts,key,prompt)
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
 from server.engines.fidelity import request_segments,authorize_execution,PcmAssembly,AccountedSession,qwen_reading_speed,stretch_pcm16
 from server.engines.qwen_cpp import reference_for_segment,sampling_variation,segment_pause_after
 if request.get('operation')!='preload':
  planned=request_segments(request)
  if request['engine_id'] in ('qwen','qwen_cpp'):
   for segment in planned:reference_for_segment(request,segment)
 variation=sampling_variation(request.get('settings',{}))
 speed=qwen_reading_speed(request)
 def authorize(item):
  wire({'event':'engine_execution','execution':item})
  ack=json.loads(sys.stdin.readline())
  if ack.get('event')!='execution_ack' or ack.get('segment_id')!=item['segment_id'] or ack.get('allowed') is not True:raise RuntimeError('Engine execution was not durably authorized')
 request['_authorize_execution']=authorize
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
 from server.speech_revision import reuse_segment
 reusable=settings.get('_reuse_segments',{})
 segments=request_segments(request);segment_results=[]
 if engine=='piper':
  from piper_tts import SynthesisConfig
  from server.segment_effects import apply_effect
  import numpy as np
  sr=model.config.sample_rate
  config=SynthesisConfig(length_scale=1/float(settings.get('speed',1)),speaker_id=request['voice'].get('speaker_id'),normalize_audio=True)
  if variation is not None:config.noise_scale=variation
  assembly=PcmAssembly(output,sr,wire,started)
  for segment in segments:
   reused=reuse_segment(assembly,segment,reusable)
   if reused:
    segment_results.append(reused);continue
   assembly.pause(segment.get('pause_before_ms',0),segment['seq'])
   begin=assembly.frames;segment_start=time.perf_counter()
   buffered=bytearray() if segment.get('local_effect') else None
   original_session=model.session;accounted=AccountedSession(original_session,request,segment);model.session=accounted
   try:
    for chunk in model.synthesize(segment['text'],syn_config=config):
     if chunk.sample_rate!=sr:raise ValueError('Piper sample rate changed')
     if buffered is None:assembly.append(chunk.audio_int16_bytes,segment['seq'])
     else:
      if len(buffered)+len(chunk.audio_int16_bytes)>90*sr:raise ValueError('El fragmento excede 45 segundos.')
      buffered.extend(chunk.audio_int16_bytes)
    if buffered is not None:assembly.append(apply_effect(buffered,sr,segment),segment['seq'])
   finally:model.session=original_session
   count=assembly.frames-begin
   if count<=0:raise ValueError('Piper returned no speech for a segment')
   segment_results.append(dict(segment_id=segment['seq'],text_sha256=segment['text_sha256'],speech_frames=count,engine_executions=accounted.calls,generation_ms=(time.perf_counter()-segment_start)*1000,duration_seconds=count/sr))
   if buffered is not None:segment_results[-1]['local_effect']=segment['local_effect']
   assembly.pause(segment_pause_after(segment,settings,len(segments)),segment['seq'])
 elif engine=='qwen':
  import soundfile as sf
  selected_references=[reference_for_segment(request,s) for s in segments]
  generation_options={'temperature':variation} if variation is not None else {}
  import numpy as np
  assembly=None
  for segment in segments:
   if str(segment['seq']) in reusable:
    if assembly is None:assembly=PcmAssembly(output,reusable[str(segment['seq'])][0]['sample_rate'],wire,started)
    segment_results.append(reuse_segment(assembly,segment,reusable));continue
   selected=selected_references[segment['seq']];prompt=clone_prompt(model,selected)
   segment_start=time.perf_counter();authorize_execution(request,segment)
   wavs,sr=model.generate_voice_clone(text=segment['text'],language='English' if settings.get('language','es').startswith('en') else 'Spanish',voice_clone_prompt=prompt,max_new_tokens=2048,**generation_options)
   x=np.asarray(wavs[0])
   if x.ndim!=1 or not len(x) or not np.isfinite(x).all():raise ValueError('Qwen returned invalid or empty segment audio')
   # Conservative cap detection; absence of this condition is not proof of EOS.
   if len(x)>=2047*1920:raise RuntimeError('token_limit: Qwen output may be incomplete')
   if assembly is None:assembly=PcmAssembly(output,sr,wire,started)
   if sr!=assembly.sr:raise ValueError('Qwen sample rate changed')
   assembly.pause(segment.get('pause_before_ms',0),segment['seq'])
   from server.engines.fidelity import qwen_pcm16
   pcm=qwen_pcm16(x,settings)
   if speed!=1:pcm=stretch_pcm16(pcm,sr,speed)
   count=len(pcm)//2;assembly.append(pcm,segment['seq'])
   segment_results.append(dict(segment_id=segment['seq'],text_sha256=segment['text_sha256'],speech_frames=count,generation_ms=(time.perf_counter()-segment_start)*1000,duration_seconds=count/sr,conditioning={'method':'reference_icl' if selected.get('reference_mode')=='icl' else 'speaker_embedding_only','reference_id':selected.get('id'),'style':segment.get('style','neutral'),'human_emotion_verified':False}))
   if speed!=1:segment_results[-1]['speed_processing']=dict(method='wsola_pcm16_v1',speed=speed,source_frames=len(x),output_frames=count,pitch_preserving=True)
   assembly.pause(segment_pause_after(segment,settings,len(segments)),segment['seq'])
 else:raise ValueError('Unsupported engine')
 result=assembly.finish(segments,segment_results)
 result.update(original_format='wav',model=Path(request['model_path']).stem,generation_ms=(time.perf_counter()-started)*1000,cpu_seconds=time.process_time()-cpu_started,load_ms=load_ms,cold_model_load=cold,streaming_kind='sentence_generation' if engine=='piper' and settings.get('delivery_mode')=='sentence' else 'completed_file',converted=False,rtf=(time.perf_counter()-started)/result['duration_seconds'],runtime_configuration={'cpu_threads':model.session.get_session_options().intra_op_num_threads,'execution_mode':'sequential','thread_spinning':False} if engine=='piper' else {'device':'cpu','dtype':'float32','attention':'eager'})
 return boundaries(result)
def main():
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

if __name__=='__main__':main()
