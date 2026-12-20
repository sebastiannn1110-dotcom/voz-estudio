import asyncio,hashlib,json,math,statistics,threading,uuid
from pathlib import Path
from fastapi import Request
from fastapi.responses import FileResponse
from server.audio_processing import process_sample,pronounce,sha
from server.store import now
from server.engines.registry import EngineError
from server.iteration import ITERATION, DEVELOPMENT_LIMIT
from server.studio_budget import voice_limit,authorize
from server.speech_plan import dictionary_entries

def install_v2_routes(app,c):
 store=c['store'];DATA=c['DATA'];registry=c['registry'];need=c['need'];body=c['object_body'];Error=c['ApiError']

 @app.post('/api/v1/studio/budget/authorize')
 async def authorize_voice_budget(request:Request):
  return authorize(store,ITERATION,DEVELOPMENT_LIMIT,await body(request),Error)

 @app.get('/api/v1/budget')
 def budget():
  attempts=[a for a in store.all('attempt') if a.get('iteration')==ITERATION]
  return {'iteration':ITERATION,'development_limit':voice_limit(store,ITERATION,DEVELOPMENT_LIMIT),'development_reserved':len(attempts),'development_remaining':max(0,voice_limit(store,ITERATION,DEVELOPMENT_LIMIT)-len(attempts)),'acceptance_enabled':False,'paid_provider_usd_limit':0,'attempts':attempts,'accounting':{'historical_semantics_preserved':True,'supplemental_segments_reserved':sum(bool(a.get('parent_job_id')) for a in attempts),'supplemental_internal_sentences':sum(bool(a.get('sub_execution')) for a in attempts),'new_segment_executions_started':sum(bool(a.get('execution_started')) for a in attempts),'method':'Se conserva un intento por trabajo; se añaden segmentos y frases internas adicionales de Piper. Cada llamada se registra antes del motor; fallos y cancelaciones conservan reservas.'}}

 @app.post('/api/v1/engines/{engine_id}/unload')
 def unload(engine_id:str):
  if not registry.lock.acquire(blocking=False):raise Error(409,'engine_busy','Espere o cancele el trabajo activo antes de descargar el modelo.')
  try:
   if any(j['status'] in ('running','queued') for j in store.all('job')):raise Error(409,'engine_busy','Hay trabajos pendientes.')
   if registry.active_engine not in (None,engine_id):raise Error(409,'different_engine','Otro motor está cargado.')
   return registry.close()
  finally:registry.lock.release()

 @app.post('/api/v1/engines/{engine_id}/preload')
 async def preload(engine_id:str,request:Request):
  data=await body(request);voice=need('voice',data.get('voice_id'))
  if voice['engine_id']!=engine_id or voice['status']=='revoked' or voice.get('archived'):raise Error(409,'voice_unavailable','Voz incompatible o no disponible.')
  if any(j['status'] in ('queued','running') for j in store.all('job')):raise Error(409,'engine_busy','Hay trabajos pendientes.')
  settings={}
  if data.get('compact_cpu') is True:
   from server.engines.compact import eligible
   if engine_id!='qwen_cpp' or not eligible(voice):
    raise Error(409,'compact_unavailable','Esta voz no permite la precarga compacta.')
   settings['compact_cpu']=True
  try:return await asyncio.to_thread(registry.synthesize,engine_id,voice,'',None,settings,threading.Event(),operation='preload')
  except EngineError as exc:raise Error(409,exc.code,str(exc))

 @app.get('/api/v1/jobs/{job_id}/chunks')
 def chunks(job_id:str):
  job=need('job',job_id);voice=store.get('voice',job['voice_id'])
  if not voice or voice['status']=='revoked' or job['status'] in ('cancelled','failed'):raise Error(410,'stream_unavailable','Los fragmentos se invalidaron.')
  if job.get('settings',{}).get('delivery_mode','complete')=='complete' and job['status']!='completed':
   raise Error(409,'file_pending','La entrega de archivo completo requiere terminar y verificar el WAV.')
  native=job['engine_id']=='qwen_cpp'
  return {'job_id':job_id,'status':job['status'],'kind':'native_progressive' if native else 'sentence_generation','inference_progressive_within_sentence':native,'chunks':job.get('chunks',[]),'maximum_client_decoded_chunks':2}

 @app.get('/api/v1/jobs/{job_id}/chunks/{seq}/audio')
 def chunk_audio(job_id:str,seq:int):
  result=chunks(job_id)
  chunk=next((x for x in result['chunks'] if x['seq']==seq),None)
  if not chunk:raise Error(404,'chunk_missing','Fragmento aún no disponible.')
  file=DATA/'audio'/f'{job_id}.chunk-{seq:04d}.wav'
  if not file.is_file():raise Error(410,'chunk_removed','Fragmento eliminado.')
  if chunk.get('sha256') and sha(file)!=chunk['sha256']:raise Error(410,'chunk_changed','El WAV del fragmento ha cambiado.')
  return FileResponse(file,media_type='audio/wav',headers={'X-Audio-Delivery':'generated-sentence'})

 @app.get('/api/v1/jobs/{job_id}/original')
 def original(job_id:str):
  job=need('job',job_id);voice=store.get('voice',job['voice_id'])
  if not voice or voice['status']=='revoked' or job['status']!='completed':raise Error(410,'audio_unavailable','Audio no disponible.')
  processing=(job.get('result') or {}).get('processing') or {}
  expected=processing.get('original_sha256')
  separate_original=bool(expected or processing.get('original_preserved') or job.get('settings',{}).get('normalize'))
  file=DATA/'audio'/f'{job_id}.original.wav'
  if not file.is_file():
   if separate_original:raise Error(410,'original_missing','El WAV anterior al procesamiento ya no está disponible.')
   file=Path(job.get('audio_path',''))
   expected=(job.get('result') or {}).get('audio_sha256')
  if not file.is_file():raise Error(410,'audio_missing','Archivo ausente.')
  if expected and sha(file)!=expected:raise Error(410,'original_changed','El WAV original guardado ha cambiado.')
  return FileResponse(file,media_type='audio/wav')

 @app.get('/api/v1/samples')
 def samples():return [{k:v for k,v in item.items() if k!='sample_path'} for item in store.all('sample')]

 @app.get('/api/v1/samples/{sample_id}/original')
 def sample_original(sample_id:str):
  sample=need('sample',sample_id);root=need('sample',sample.get('root_sample_id',sample_id));file=DATA/'originals'/f"{root['id']}.bin"
  if not file.is_file():raise Error(410,'original_missing','Original ausente.')
  mime={'WAV':'audio/wav','FLAC':'audio/flac','OGG':'audio/ogg'}.get(root.get('format'),'application/octet-stream')
  return FileResponse(file,media_type=mime)

 @app.post('/api/v1/samples/{sample_id}/process')
 async def process(sample_id:str,request:Request):
  data=await body(request)
  if set(data)-{'start_seconds','end_seconds','normalize'}:raise Error(422,'invalid_settings','Parámetros no admitidos.')
  sample=need('sample',sample_id);ident=str(uuid.uuid4());file=DATA/'samples'/f'{ident}.wav'
  c['storage_check'](32*2**20)
  try:result=process_sample(sample['sample_path'],file,data.get('start_seconds'),data.get('end_seconds'),data.get('normalize',False))
  except (ValueError,TypeError) as exc:raise Error(422,'invalid_segment',str(exc))
  item=dict(result,id=ident,created_at=now(),status='analyzed',privacy='private',sample_path=str(file),source_sample_id=sample_id,root_sample_id=sample.get('root_sample_id',sample_id),format='WAV',speech_verified=None,warnings=['La actividad energética es una estimación: confirme habla y hablante escuchando.'])
  with store.lock:
   if not store.get('sample',sample_id):
    file.unlink(missing_ok=True);raise Error(410,'sample_revoked','La muestra fue eliminada durante el proceso.')
   store.put('sample',item)
  return {k:v for k,v in item.items() if k!='sample_path'}

 @app.get('/api/v1/pronunciations')
 def dictionary():return store.get('dictionary','local') or {'id':'local','entries':[],'version':0}

 @app.put('/api/v1/pronunciations')
 async def save_dictionary(request:Request):
  data=await body(request)
  try:dictionary_entries(data.get('entries'),'es-CO')
  except ValueError as exc:raise Error(422,'invalid_pronunciation',str(exc))
  previous=dictionary();return store.put('dictionary',dict(id='local',entries=data['entries'],version=previous['version']+1,updated_at=now()))

 @app.post('/api/v1/pronunciations/preview')
 async def preview_dictionary(request:Request):
  data=await body(request);text=c['validate_text'](data.get('text'),5000,'Texto')
  try:result,changes=pronounce(text,dictionary_entries(data.get('entries',dictionary()['entries']),data.get('locale','es-CO'),data.get('voice_id')))
  except ValueError as exc:raise Error(422,'invalid_pronunciation',str(exc))
  return {'original':text,'spoken_text':result,'substitutions':changes,'meaning_preservation_verified':False}

 dimensions=('naturalness','pronunciation','rhythm','intonation','similarity','consistency')
 @app.post('/api/v1/evaluation/comparisons',status_code=201)
 async def compare(request:Request):
  data=await body(request)
  listener=c['validate_text'](data.get('listener_id'),64,'Pseudónimo')
  before=need('job',data.get('before_job_id'));after=need('job',data.get('after_job_id'))
  if before['id']==after['id']:raise Error(422,'different_clips','Seleccione dos clips distintos.')
  if data.get('heard_confirmed') is not True:raise Error(422,'listening_required','Confirme que escuchó ambos clips completos.')
  for j in (before,after):
   if j['status']!='completed' or c['public_job'](j)['audio_missing']:raise Error(409,'audio_unavailable','Se requieren dos audios completos disponibles.')
  scores={}
  for key in ('naturalness','pronunciation','intonation','pauses','emotion_clarity','similarity'):
   v=data.get(key)
   if v is not None and (isinstance(v,bool) or not isinstance(v,int) or not 1<=v<=5):raise Error(422,'invalid_score','Puntuación 1–5 o pendiente.')
   scores[key]=v
  if 'naturalness_10' in data:
   score=data['naturalness_10']
   if score is not None and (type(score) is not int or not 1<=score<=10):raise Error(422,'invalid_score','Naturalidad de 1 a 10 o pendiente.')
   scores['naturalness_10']=score
  if scores['similarity'] is not None and after['voice_snapshot']['origin']!='reference_clone':raise Error(422,'reference_required','Semejanza requiere el clon autorizado.')
  errors=data.get('word_errors','');recognized=data.get('recognized_style')
  if not isinstance(errors,str) or len(errors)>2000 or recognized is not None and (not isinstance(recognized,str) or len(recognized)>100):raise Error(422,'invalid_observation','Observación inválida.')
  result=dict(id=str(uuid.uuid4()),listener_id=listener,before_job_id=before['id'],after_job_id=after['id'],expected_before=before.get('spoken_text',before['text']),expected_after=after.get('spoken_text',after['text']),same_voice=before['voice_id']==after['voice_id'],same_original=before['text']==after['text'],scores=scores,word_errors=errors,recognized_style=recognized,heard_confirmed=True,style_label_hidden=True,created_at=now(),acceptance=False)
  store.put('comparison-review',result);return result

 @app.post('/api/v1/evaluation',status_code=201)
 async def rate(request:Request):
  data=await body(request)
  listener=c['validate_text'](data.get('listener_id'),64,'Pseudónimo');job=need('job',data.get('job_id'))
  if data.get('heard_confirmed') is not True:raise Error(422,'listening_required','Una persona debe confirmar que escuchó el clip.')
  if job['status']!='completed' or c['public_job'](job)['audio_missing']:raise Error(409,'audio_unavailable','Se requiere un clip completo y disponible.')
  scores={}
  for key in dimensions:
   value=data.get(key)
   if value is not None and (isinstance(value,bool) or not isinstance(value,int) or not 1<=value<=5):raise Error(422,'invalid_score','Use puntuaciones enteras de 1 a 5 o sin evaluar.')
   scores[key]=value
  if all(v is None for v in scores.values()):raise Error(422,'rating_required','Evalúe al menos un criterio.')
  if scores['similarity'] is not None and job['voice_snapshot']['origin']!='reference_clone':raise Error(422,'reference_required','La semejanza requiere un clon con referencia autorizada.')
  if not isinstance(data.get('critical_error',False),bool) or not isinstance(data.get('artifacts',''),str) or len(data.get('artifacts',''))>2000:raise Error(422,'invalid_observation','Observación inválida.')
  ident=hashlib.sha256((listener+'\0'+job['id']).encode()).hexdigest()
  rating=dict(id=ident,listener_id=listener,job_id=job['id'],engine_id=job['engine_id'],voice_id=job['voice_id'],scores=scores,artifacts=data.get('artifacts',''),critical_error=data.get('critical_error',False),heard_confirmed=True,created_at=now(),source='human_form',acceptance=False)
  store.put('rating',rating);return rating

 @app.get('/api/v1/evaluation')
 def ratings():
  rows=store.all('rating');means={};deviations={};listener_means={}
  people=sorted({r['listener_id'] for r in rows})
  for key in dimensions:
   per=[]
   for person in people:
    values=[r['scores'][key] for r in rows if r['listener_id']==person and r['scores'].get(key) is not None]
    if values:per.append(statistics.mean(values))
   means[key]=statistics.mean(per) if per else None;deviations[key]=statistics.stdev(per) if len(per)>1 else None
   listener_means[key]=len(per)
  return {'listener_count':len(people),'clip_count':len({r['job_id'] for r in rows}),'ratings_count':len(rows),'means':means,'stddev':deviations,'listeners_per_dimension':listener_means,'method':'Media de medias por oyente; desviación entre oyentes. Una persona conserva un voto por clip. Piloto de desarrollo, no aceptación ciega.','acceptance_status':'NOT_RUN','required_listeners':3,'required_acceptance_texts':20}
