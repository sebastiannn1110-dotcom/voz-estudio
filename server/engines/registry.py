import importlib.util,json,os,queue,subprocess,sys,threading,time
from pathlib import Path
from datetime import datetime, timezone
import psutil
from server.engines import compact
from server.resources_v3 import snapshot,weight_estimate,assess_load,assess_cpp_cold_load,stop_message,Watchdog
ROOT=Path(__file__).resolve().parents[2]
class EngineError(RuntimeError):
 def __init__(self,code,message):super().__init__(message);self.code=code
class EngineRegistry:
 def __init__(self,data_dir):
  self.data_dir=Path(data_dir);self.model_dir=Path(os.getenv('AVS_MODEL_DIR',ROOT/'models')).resolve()
  self.model_path=self.model_dir/'es_MX-ald-medium.onnx'
  self.qwen_path=os.getenv('QWEN_MODEL_PATH',str(self.model_dir/'Qwen3-TTS-12Hz-0.6B-Base'))
  self.qwen_python=Path(os.getenv('QWEN_PYTHON',ROOT/'.engines/qwen/Scripts/python.exe'))
  self.proc=None;self.loaded=set();self.verified=set();self.responses=queue.Queue();self.lock=threading.Lock()
  self.active_engine=None;self.active_model=None;self.last_activity=time.monotonic();self.last_results={};self.last_unload_ms=None;self.last_error={}
  self.catalog=json.loads((ROOT/'models.catalog.json').read_text(encoding='utf-8')) if (ROOT/'models.catalog.json').exists() else []
  self.qwen_estimate=None
  self.active_compact=False
  self.active_rows=False
 def qwen_admission(self):
  if self.qwen_estimate is None:self.qwen_estimate=weight_estimate(self.qwen_path)
  return assess_load(self.qwen_estimate,snapshot())
 def cpp_admission(self,model_path,compact_cpu=False):
  weights=Path(model_path).stat().st_size+(self.model_dir/'qwentts-cpp/qwen-tokenizer-12hz-Q8_0.gguf').stat().st_size
  estimate={'weights_on_disk_bytes':weights,'estimated_incremental_commit_bytes':weights+1536*2**20,'estimate_uncertainty':'GGUF weight buffers plus estimated codec/KV/compute buffers; measured during load.'}
  if compact_cpu:
   if Path(model_path).name!=compact.MODEL or not compact.verified_binary():
    raise EngineError('compact_unavailable','No se pudo verificar la biblioteca compacta Q4. Vuelve a preparar el texto.')
   estimate['estimated_incremental_commit_bytes']-=compact.KV_SAVED
   estimate.update(kv_positions=compact.KV_POSITIONS,kv_bytes_saved=compact.KV_SAVED)
   if compact.rows_available(model_path):
    estimate['estimated_incremental_commit_bytes']-=compact.ROWS_SAVED
    estimate.update(on_demand_rows=True,embedding_saving_bytes=compact.ROWS_SAVED)
  warm=bool(self.proc and self.proc.poll() is None and self.active_engine=='qwen_cpp' and self.active_model==str(model_path) and 'qwen_cpp' in self.loaded and self.active_compact==compact_cpu and self.active_rows==estimate.get('on_demand_rows',False))
  return (assess_load if warm else assess_cpp_cold_load)(estimate,snapshot())
 def voice_readiness(self,voice):
  if voice['engine_id'] not in ('qwen_cpp','qwen'):return {'ready':True,'decision':'NOT_REQUIRED'}
  model=str(self.model_dir/'qwentts-cpp'/voice.get('model','qwen-talker-0.6b-base-Q4_K_M.gguf'))
  if self.lock.locked():return {'ready':False,'decision':'BUSY','message':'El motor local está ocupado. Espere a que termine el trabajo actual.'}
  short=voice.get('_studio_compact',False) and compact.eligible(voice)
  if voice['engine_id']=='qwen':
   admission=self.qwen_admission()
   if 'qwen' not in self.loaded:
    minimum=admission['estimate']['estimated_incremental_commit_bytes']+admission['ram_reserve_bytes']
    admission['required_available_ram_bytes']=minimum
    if admission['observation']['ram_available_bytes']<minimum:admission['decision']='WAIT'
  else:
   try:admission=self.cpp_admission(model,True) if short else self.cpp_admission(model)
   except OSError:return {'ready':False,'decision':'MISSING','message':'No se encontró la cuantización o el códec de esta voz. Elige otra variante instalada del mismo clon.'}
  available=admission['observation']['ram_available_bytes'];required=admission.get('required_available_ram_bytes',admission['ram_reserve_bytes']*1.5)
  message=f'Memoria disponible: {available/2**20:.0f} MiB; necesaria para preparar esta voz: {required/2**20:.0f} MiB. Cierre aplicaciones que no utilice; no se inició otra síntesis.'
  if admission['decision']=='WAIT' and available>=required:message='No hay margen seguro de memoria comprometida para cargar esta voz. No se inició otra síntesis.'
  return {'ready':admission['decision']!='WAIT','decision':admission['decision'],'available_ram_bytes':available,'required_ram_bytes':int(required),'message':message if admission['decision']=='WAIT' else None,'compact_cpu':short}
 def capabilities(self):
  common=dict(languages=['es','en'],voice_design=False,styles=[],formats=['wav','mp3'],streaming_audio=False,incremental_text=False,max_text_length=5000)
  qwen_installed=(self.qwen_python.parent.parent/'Lib/site-packages/qwen_tts').is_dir()
  return [dict(common,id='piper',name='Piper · Local',model='Voces ONNX instaladas',cloning=False,speed=True,pauses=True,delivery_modes=['complete','sentence'],streaming_kind='sentence_generation',available=self.model_path.exists() and importlib.util.find_spec('piper') is not None,installed=True,ownership='open_self_hosted',restrictions=['Cada fragmento se produce por frase; no streaming dentro de una frase.','Acento y naturalidad pendientes de evaluación humana.']),
   dict(common,id='qwen',name='Qwen3-TTS Base · CPU',model='Qwen3-TTS-12Hz-0.6B-Base',cloning=True,speed=True,pauses=True,speed_range=[.8,1.25],speed_modes=['complete'],delivery_modes=['complete'],streaming_kind='completed_file',installed=qwen_installed,available=qwen_installed and (Path(self.qwen_path)/'model.safetensors').is_file(),load_allowed=self.qwen_admission()['decision']!='WAIT' if qwen_installed else False,ownership='open_self_hosted',restrictions=['Carga controlada según RAM, commit, pesos y watchdog.','Referencia autorizada; ICL con transcripción o embedding sin transcripción. Calidad pendiente.']),
   dict(common,id='qwen_cpp',name='Qwen Base GGUF · experimental',model='Base 0.6B Q4_K_M o Q8_0 + códec Q8_0',cloning=True,speed=True,pauses=True,speed_range=[.8,1.25],speed_modes=['complete'],delivery_modes=['complete','progressive'],streaming_audio=True,streaming_kind='native_progressive',installed=(ROOT/'.engines/qwentts-cpp-cpu/libqwen.dll').is_file(),available=(ROOT/'.engines/qwentts-cpp-cpu/libqwen.dll').is_file() and all((self.model_dir/'qwentts-cpp'/n).is_file() for n in ('qwen-talker-0.6b-base-Q4_K_M.gguf','qwen-tokenizer-12hz-Q8_0.gguf')),ownership='open_self_hosted',restrictions=['Adaptador experimental; calidad pendiente de evaluación humana.','CPU compilado localmente. Vulkan requiere verificación separada.']),
   dict(common,id='elevenlabs',name='ElevenLabs',model=None,cloning=False,speed=False,pauses=False,delivery_modes=[],streaming_kind=None,installed=False,available=False,ownership='external_provider',restrictions=['Síntesis externa desactivada: presupuesto 0 USD.'])]
 def list_voices(self):
  names={'es_MX-ald-medium':'Ald · México','es_ES-davefx-medium':'DaveFX · España','es_ES-carlfm-x_low':'CarlFM · España','es_ES-mls_10246-low':'MLS 10246 · España','es_ES-mls_9972-low':'MLS 9972 · España','en_GB-alba-medium':'Alba · Reino Unido','en_GB-jenny_dioco-medium':'Jenny (Dioco)','en_GB-cori-medium':'Cori · Reino Unido','en_US-ryan-medium':'Ryan · Estados Unidos','en_US-ljspeech-medium':'LJ · Estados Unidos'}
  result=[]
  for entry in self.catalog:
   key=entry['key'];path=self.model_dir/(key+'.onnx')
   if not path.is_file():continue
   ident='piper-es-mx-ald' if key=='es_MX-ald-medium' else 'piper-'+key.lower().replace('_','-')
   restricted=key.startswith(('en_US-ryan','es_ES-mls_'))
   license_label='CC BY-NC-SA 4.0 / revisar base Ryan' if restricted else 'Ver ficha de licencia y atribución'
   result.append(dict(id=ident,name=names[key],engine_id='piper',external_id=key,languages=[entry['language']['family']],origin='preset',version=entry['revision'],status='available',accent_declared=entry['language']['name_native']+' · '+entry['language']['country_english'],accent_evaluated=None,model=key,favorite=False,tags=['Local',entry['language']['name_native']],archived=False,is_default=key=='es_MX-ald-medium',permissions={'basis':'public_model_license','source':entry['license_reference'],'license':license_label,'commercial_use_verified':False},license_reference=entry['license_reference'],gender_declared=None,description='Voz preconfigurada independiente. Calidad auditiva pendiente.',created_at=datetime.now(timezone.utc).isoformat(),preview_job_id=None,parameters=['speed','pause_seconds'],speaker_id=0 if entry['num_speakers']>1 else None))
  if not result and self.model_path.exists():
   result=[dict(id='piper-es-mx-ald',name='Ald · México',engine_id='piper',external_id='es_MX-ald-medium',languages=['es'],origin='preset',version='1',status='available',accent_declared='Español de México',accent_evaluated=None,model='es_MX-ald-medium',favorite=False,tags=['Local'],archived=False,is_default=True,permissions={'basis':'public_model_license','source':'models/MODEL_CARD'},preview_job_id=None)]
  return result
 def health(self):
  live=bool(self.proc and self.proc.poll() is None);ram=None
  if live:
   try:
    root=psutil.Process(self.proc.pid);ram=round(sum(p.memory_info().rss for p in [root]+root.children(recursive=True))/2**20,2)
   except psutil.Error:pass
  return [dict(engine_id=c['id'],process_alive=live and self.active_engine==c['id'],model_loaded=live and c['id'] in self.loaded,loaded_model=self.active_model if self.active_engine==c['id'] else None,can_generate=True if c['id'] in self.verified and c['available'] else None,available=c['available'],installed=c.get('installed'),load_allowed=c.get('load_allowed',True),last_verified=c['id'] in self.verified,idle=not self.lock.locked(),busy=self.lock.locked() and self.active_engine==c['id'],ram_mb=ram if self.active_engine==c['id'] else None,generation_ms=self.last_results.get(c['id'],{}).get('generation_ms'),last_error=self.last_error.get(c['id']),reason='; '.join(c['restrictions']),last_unload_ms=self.last_unload_ms) for c in self.capabilities()]
 def _spawn(self,engine,compact_cpu=False,rows=False):
  self.loaded.clear();self.responses=queue.Queue(maxsize=64)
  executable=str(self.qwen_python) if engine=='qwen' else sys.executable
  log=(self.data_dir/'worker-private.log').open('a',encoding='utf-8')
  threads=str(max(1,min(4,psutil.cpu_count(logical=False) or (os.cpu_count() or 2)//2)))
  env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS=threads,OPENBLAS_NUM_THREADS=threads,PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
  if compact_cpu:
   env.update(AVS_CPP_BUILD=compact.ROWS_PROFILE if rows else compact.PROFILE,AVS_CPP_MAX_NEW_TOKENS=str(compact.MAX_TOKENS))
  self.proc=subprocess.Popen([executable,'-u','-m','server.engines.worker'],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,encoding='utf-8',env=env,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
  self.active_compact=compact_cpu
  self.active_rows=rows
  log.close();self.active_engine=engine
  proc,responses=self.proc,self.responses
  def reader():
   for line in proc.stdout:responses.put(line)
  threading.Thread(target=reader,daemon=True).start()
 def close(self):
  started=time.perf_counter();proc=self.proc
  if proc and proc.poll() is None:
   try:
    root=psutil.Process(proc.pid);family=root.children(recursive=True)+[root]
    for p in reversed(family):
     try:p.terminate()
     except psutil.NoSuchProcess:pass
    _,alive=psutil.wait_procs(family,timeout=3)
    for p in alive:
     try:p.kill()
     except psutil.NoSuchProcess:pass
    psutil.wait_procs(alive,timeout=2);proc.wait(timeout=3)
   except (psutil.NoSuchProcess,subprocess.TimeoutExpired):pass
  self.active_compact=False
  self.active_rows=False
  self.loaded.clear();self.active_engine=None;self.active_model=None;self.last_unload_ms=(time.perf_counter()-started)*1000
  return {'unloaded':True,'unload_ms':self.last_unload_ms}
 def unload_if_idle(self,seconds=120):
  if time.monotonic()-self.last_activity>seconds and self.lock.acquire(blocking=False):
   try:
    if self.proc and self.proc.poll() is None:self.close()
   finally:self.lock.release()
 def synthesize(self,engine_id,voice,text,output,settings,cancel,on_chunk=None,operation='synthesize',on_execution=None):
  cap=next((c for c in self.capabilities() if c['id']==engine_id),None)
  if not cap or not cap['available']:raise EngineError('engine_unavailable','Motor ausente o desactivado; no se cambia de motor automáticamente.')
  model_path=str(self.model_dir/(voice.get('model','es_MX-ald-medium')+'.onnx')) if engine_id=='piper' else str(self.model_dir/'qwentts-cpp'/voice.get('model','qwen-talker-0.6b-base-Q4_K_M.gguf')) if engine_id=='qwen_cpp' else self.qwen_path
  if engine_id=='piper' and not Path(model_path).is_file():raise EngineError('model_missing','Pesos de la voz seleccionada ausentes.')
  with self.lock:
   if cancel.is_set():raise EngineError('cancelled','Trabajo cancelado.')
   plan=settings.get('_speech_plan') or {}
   short=engine_id=='qwen_cpp' and (bool(plan.get('compact_cpu')) or (operation=='preload' and settings.get('compact_cpu') is True))
   if short and not compact.eligible(voice,None if operation=='preload' else plan):
    raise EngineError('compact_unavailable','El perfil compacto ya no coincide con el texto o el motor.')
   if self.active_model!=model_path or self.active_engine!=engine_id or self.active_compact!=short:self.close()
   admission=self.qwen_admission() if engine_id=='qwen' else None
   if engine_id=='qwen_cpp':
    admission=self.cpp_admission(model_path,True) if short else self.cpp_admission(model_path)
   rows=short and admission['estimate'].get('on_demand_rows',False)
   if self.active_rows!=rows:self.close()
   if admission and admission['decision']=='WAIT' and (engine_id=='qwen_cpp' or not self.proc or self.proc.poll() is not None):raise EngineError('resource_admission','No hay memoria libre suficiente para preparar esta voz con su margen de seguridad. Cierre aplicaciones que no utilice. No se cambió de voz.')
   if not self.proc or self.proc.poll() is not None:
    if short:self._spawn(engine_id,True,rows)
    else:self._spawn(engine_id)
   self.active_model=model_path;self.last_activity=time.monotonic()
   message=dict(engine_id=engine_id,voice=voice,text=text,output=str(output) if output else None,settings=settings,model_path=model_path,operation=operation)
   self.proc.stdin.write(json.dumps(message,ensure_ascii=False)+'\n');self.proc.stdin.flush()
   started=time.perf_counter();peak=0;low_memory_since=None;watch=None;last_sample=0
   if admission:watch=Watchdog(self.proc.pid,admission,timeout=180 if operation=='preload' else int(os.getenv('AVS_QWEN_TIMEOUT_SECONDS','300')))
   try:
    while True:
     elapsed=time.perf_counter()-started
     available=psutil.virtual_memory().available
     if available<512*2**20:
      if low_memory_since is None:low_memory_since=time.monotonic()
     else:low_memory_since=None
     pressure=low_memory_since is not None and time.monotonic()-low_memory_since>2
     watch_reason=None
     if watch and elapsed-last_sample>=.1:watch_reason=watch.sample();last_sample=elapsed
     timeout=180 if engine_id in ('qwen','qwen_cpp') and operation=='preload' else int(os.getenv('AVS_QWEN_TIMEOUT_SECONDS','300')) if engine_id in ('qwen','qwen_cpp') else int(os.getenv('AVS_JOB_TIMEOUT_SECONDS','120'))
     if cancel.is_set() or elapsed>timeout or pressure or watch_reason:
      reason='cancelled' if cancel.is_set() else watch_reason or ('memory_pressure' if pressure else 'generation_timeout')
      self.close()
      raise EngineError(reason,stop_message(reason))
     try:
      root=psutil.Process(self.proc.pid);peak=max(peak,sum(p.memory_info().rss for p in [root]+root.children(recursive=True))/2**20)
     except psutil.Error:pass
     try:response=json.loads(self.responses.get(timeout=.025))
     except queue.Empty:
      if self.proc.poll() is not None:raise EngineError('worker_stopped','El trabajador terminó inesperadamente; diagnóstico en registro privado.')
      continue
     if response.get('event')=='chunk':
      if on_chunk:on_chunk(response['chunk'])
      continue
     if response.get('event')=='engine_execution':
      execution=response['execution']
      try:
       if on_execution:on_execution(execution)
       elif settings.get('_speech_plan'):raise EngineError('ledger_required','Falta el registro durable de ejecución.')
      except Exception:
       self.close()
       raise
      self.proc.stdin.write(json.dumps({'event':'execution_ack','segment_id':execution['segment_id'],'allowed':True})+'\n');self.proc.stdin.flush()
      continue
     if not response['ok']:raise EngineError('generation_limit' if 'token_limit:' in response['error'] else 'incomplete_audio' if 'completion_unverified:' in response['error'] else 'engine_failure',response['error_type']+': '+response['error'])
     self.loaded.add(engine_id)
     if operation=='synthesize':self.verified.add(engine_id)
     response['result']['peak_worker_ram_mb']=round(peak,2)
     if short:response['result']['compact_cpu']=True
     if rows:response['result']['on_demand_rows']=True
     if watch:
      observations=watch.observations
      response['result']['resource_summary']={'samples':len(observations),'minimum_available_ram_bytes':min((o['ram_available_bytes'] for o in observations),default=None),'peak_process_private_bytes':max((o['private_process_sum_bytes'] or 0 for o in observations),default=None),'peak_process_rss_sum_bytes':max((o['rss_process_sum_bytes'] or 0 for o in observations),default=None),'peak_system_cpu_percent':max((o['cpu_percent'] for o in observations),default=None),'raw_observations_location':'private data/resource-observations; no vocal content'}
     self.last_results[engine_id]=response['result'];self.last_error.pop(engine_id,None)
     return response['result']
   except EngineError as exc:self.close();self.last_error[engine_id]={'code':exc.code,'message':str(exc)};raise
   finally:
    self.last_activity=time.monotonic()
    if watch:
     watch.close();folder=self.data_dir/'resource-observations';folder.mkdir(exist_ok=True)
     (folder/(str(time.time_ns())+'.json')).write_text(json.dumps({'engine':engine_id,'operation':operation,'admission':admission,'observations':watch.observations,'last_error':self.last_error.get(engine_id)}),encoding='utf-8')
 def create_voice(self,engine_id,voice,sample_path,transcript):
  if engine_id not in ('qwen','qwen_cpp'):raise EngineError('cloning_unsupported','Motor sin clonación disponible.')
  if not next(c for c in self.capabilities() if c['id']==engine_id)['available']:raise EngineError('engine_unavailable','Faltan pesos Qwen Base o entorno aislado.')
  if not isinstance(transcript,str) or len(transcript)>5000:raise EngineError('transcript_required','Use hasta 5000 caracteres; vacía selecciona embedding sin transcripción.')
  variant=voice.get('model_variant','Q4_K_M')
  if engine_id=='qwen_cpp' and (variant not in ('Q4_K_M','Q8_0') or not (self.model_dir/'qwentts-cpp'/('qwen-talker-0.6b-base-'+variant+'.gguf')).is_file()):raise EngineError('model_missing','Cuantización solicitada no instalada.')
  return dict(method='reference_conditioning',reference_mode='icl' if transcript.strip() else 'speaker_embedding_only',status='preparing',sample_path=str(sample_path),transcript=transcript,verification='awaiting_novel_phrase',model='qwen-talker-0.6b-base-'+variant+'.gguf' if engine_id=='qwen_cpp' else Path(self.qwen_path).name)
 def getVoiceStatus(self,voice):return {'status':voice['status'],'verification':voice.get('verification')}
 def stream(self,*args,**kwargs):
  raise EngineError('progressive_inference_unsupported','Use entrega por frases en Piper. No hay streaming dentro de una frase verificado.')
 def cancel(self):return self.close()
 def delete_voice(self,voice):
  import hashlib
  if self.active_engine in ('qwen','qwen_cpp'):self.close()
  prefix=hashlib.sha256(voice['id'].encode()).hexdigest()
  for file in (self.data_dir/'voice-features').glob(prefix+'.*'):file.unlink(missing_ok=True)
  return {'external_deletion':'not_performed','retention_outside_control':'User downloads and manual diagnostic copies are outside managed storage.','reference_features_removed':True}
 def listVoices(self):return self.list_voices()
 def createVoice(self,*args,**kwargs):return self.create_voice(*args,**kwargs)
 def deleteVoice(self,*args,**kwargs):return self.delete_voice(*args,**kwargs)
