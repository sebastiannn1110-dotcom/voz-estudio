import asyncio
import hashlib
import hmac
import json
import os
import queue
import secrets
import shutil
import math
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from server.audio import MAX_UPLOAD, analyze_audio
from server.audio_processing import pronounce, stats
from server.engines.registry import EngineError, EngineRegistry
from server.store import Store, now
from server.iteration import ITERATION, DEVELOPMENT_LIMIT

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv('AVS_DATA_DIR', ROOT/'data')).resolve()
for directory in [DATA, DATA/'audio', DATA/'samples', DATA/'originals']:
    directory.mkdir(parents=True, exist_ok=True)
token_path = DATA/'access-token.txt'
if not token_path.exists():
    token_path.write_text(secrets.token_urlsafe(32), encoding='utf-8')
TOKEN = token_path.read_text(encoding='utf-8').strip()
store = Store(DATA/'studio.sqlite3')
registry = EngineRegistry(DATA)
work = queue.Queue()
signals = {}
sessions = {}
auth_failures = []
events = []
closing = threading.Event()


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


async def object_body(request):
    try:
        value=await request.json()
    except (ValueError, UnicodeDecodeError):
        raise ApiError(422,'invalid_json','Se requiere un objeto JSON válido.')
    if not isinstance(value,dict):
        raise ApiError(422,'invalid_json','Se requiere un objeto JSON.')
    return value


def need(kind, key):
    value = store.get(kind, key)
    if value is None:
        raise ApiError(404, 'not_found', 'No se encontró el recurso.')
    return value


def public_voice(v):
    return {k: value for k, value in v.items() if k not in ('sample_path','transcript')}


def public_job(j):
    item = {k:v for k,v in j.items() if k not in ('audio_path','fingerprint')}
    item['audio_missing'] = j['status']=='completed' and not Path(j.get('audio_path','')).is_file()
    return item


def event(kind, resource):
    item = {'id':str(uuid.uuid4()),'kind':kind,'resource_id':resource,'captured_at':now()}
    store.put('event',item)


def validate_text(value, max_length, field):
    if not isinstance(value,str) or not value.strip() or len(value)>max_length:
        raise ApiError(422,'invalid_input',f'{field}: escriba entre 1 y {max_length} caracteres.')
    return value.strip()


def usage():
    return sum(p.stat().st_size for p in DATA.rglob('*') if p.is_file())


def storage_check(additional=0):
    reserved=sum(j.get('reserved_storage_bytes',0) for j in store.all('job') if j['status'] in ('queued','running'))
    if usage()+reserved+additional > int(os.getenv('AVS_MAX_STORAGE_MB','2048'))*1024*1024:
        raise ApiError(507,'storage_limit','Se alcanzó el límite local de almacenamiento. Revise retención.')


def finish_attempt(j):
    attempt=store.get('attempt',j['id'])
    if attempt:
        attempt.update(status=j['status'],finished_at=j.get('completed_at'),error=j.get('error'),result=j.get('result'))
        store.put('attempt',attempt)


def remove_job_files(job_id):
    # IDs come from persisted server-generated records; never accept an arbitrary path.
    for p in (DATA/'audio').glob(job_id+'*.wav'):
        remove_output(p)


def cancel_job(j):
    with store.lock:
        if j['status'] in ('queued','running'):
            signals.setdefault(j['id'],threading.Event()).set()
            j['status']='cancelled'; j['completed_at']=now()
            store.put('job',j)
            finish_attempt(j)
            event('job.cancelled',j['id'])
    return public_job(j)


def remove_output(path):
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def worker():
    while not closing.is_set():
        try:
            job_id = work.get(timeout=.25)
        except queue.Empty:
            registry.unload_if_idle(int(os.getenv('AVS_IDLE_UNLOAD_SECONDS','120')))
            continue
        with store.lock:
            j = store.get('job',job_id)
            if not j or j['status']!='queued':
                continue
            voice = store.get('voice',j['voice_id'])
            if not voice or voice['status']=='revoked' or voice.get('archived'):
                j['status']='cancelled';j['completed_at']=now();store.put('job',j);finish_attempt(j);continue
            j['status']='running'; j['started_at']=now(); store.put('job',j)
            attempt=store.get('attempt',j['id'])
            if attempt:
                attempt.update(status='running',started_at=j['started_at'],inference_started=True)
                store.put('attempt',attempt)
            signal = signals.setdefault(job_id,threading.Event())
        output=DATA/'audio'/f'{job_id}.wav'
        started=time.perf_counter()
        try:
            def on_chunk(chunk):
                with store.lock:
                    latest=store.get('job',job_id)
                    if latest and latest['status']=='running' and not signal.is_set():
                        latest.setdefault('chunks',[]).append(chunk);store.put('job',latest)
            result=registry.synthesize(j['engine_id'],voice,j.get('spoken_text',j['text']),output,j['settings'],signal,on_chunk=on_chunk)
            info=sf.info(output)
            if info.frames<1 or info.duration<=0 or info.channels not in (1,2):
                raise EngineError('invalid_audio','El motor produjo un archivo de audio no válido.')
            with store.lock:
                current=store.get('job',job_id)
                voice_now=store.get('voice',j['voice_id'])
                if not current or current['status']=='cancelled' or signal.is_set() or not voice_now or voice_now['status']=='revoked':
                    remove_job_files(job_id)
                    continue
                j['chunks']=current.get('chunks',[])
                raw_audio,rate=sf.read(output,dtype='float32')
                result['audio_analysis']=stats(raw_audio,rate)
                if j['settings'].get('normalize'):
                    original=output.with_name(output.stem+'.original.wav');shutil.copy2(output,original)
                    peak=result['audio_analysis']['peak'];rms=result['audio_analysis']['rms']
                    gain=min(10**.3,10**(-.15)/peak) if rms>=.001 else 1.
                    sf.write(output,raw_audio*gain,rate,subtype='PCM_16')
                    result['processing']={'normalization':True,'gain_db':20*math.log10(gain),'original_preserved':True,'original_sha256':hashlib.sha256(original.read_bytes()).hexdigest(),'before':result['audio_analysis'],'after':stats(raw_audio*gain,rate),'quality_improvement_verified':False}
                j.update(status='completed',completed_at=now(),audio_path=str(output),result=result)
                j['result']['service_processing_ms']=(time.perf_counter()-started)*1000
                j['result']['audio_sha256']=hashlib.sha256(output.read_bytes()).hexdigest()
                j['result']['cache_hit']=False
                j['result']['cost_usd']=None
                store.put('job',j)
                finish_attempt(j)
                if j['settings'].get('use_cache'):
                    store.put('cache',{'id':j['cache_key'],'job_id':j['id'],'voice_id':j['voice_id'],'created_at':now()})
                if not voice_now.get('preview_job_id'):
                    voice_now['preview_job_id']=j['id']
                if voice_now['status']=='preparing':
                    voice_now.update(status='available',verification='generated_novel_phrase_audio_quality_pending')
                store.put('voice',voice_now)
                event('job.completed',j['id'])
        except Exception as exc:
            remove_job_files(job_id)
            with store.lock:
                current=store.get('job',job_id)
                if current and current['status'] not in ('cancelled','completed'):
                    j.update(status='cancelled' if signal.is_set() else 'failed',completed_at=now(),
                             error={'code':getattr(exc,'code','generation_failed'),'message':str(exc) if isinstance(exc,EngineError) else 'La generación falló. Verifique el motor y sus archivos.'})
                    store.put('job',j);finish_attempt(j);event('job.'+j['status'],j['id'])
        finally:
            signals.pop(job_id,None)


@asynccontextmanager
async def lifespan(app):
    for voice in registry.list_voices():
        existing=store.get('voice',voice['id'])
        if not existing:
            store.put('voice',voice)
        else:
            for key in ('languages','model','external_id','version','permissions','license_reference','parameters','gender_declared'):
                if key in voice:existing[key]=voice[key]
            store.put('voice',existing)
    for j in store.all('job'):
        if j['status']=='running':
            j.update(status='failed',completed_at=now(),error={'code':'server_restarted','message':'El servidor se reinició durante la generación. No se reintentó automáticamente.'})
            store.put('job',j)
            finish_attempt(j)
        elif j['status']=='queued':
            work.put(j['id'])
    thread=threading.Thread(target=worker,daemon=True,name='avs-queue');thread.start()
    yield
    closing.set()
    if 'local_asr' in globals():
        local_asr.closing=True
        for flag in list(local_asr.flags.values()):flag.set()
        local_asr.stop_runtime()
    for flag in list(signals.values()):
        flag.set()
    registry.close()
    if 'local_chat' in globals():
        for flag in list(local_chat.flags.values()):flag.set()
        local_chat.stop_runtime()
    thread.join(timeout=4)


app=FastAPI(title='ALFRED Voice Studio',version='0.1.0',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)


@app.exception_handler(ApiError)
async def api_error(request, exc):
    return JSONResponse({'error':{'code':exc.code,'message':exc.message},'message':exc.message},status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return JSONResponse({'error':{'code':'invalid_input','message':'Solicitud inválida.'},'message':'Solicitud inválida.'},status_code=422)


@app.middleware('http')
async def access(request:Request,call_next):
    host=request.url.hostname
    if host not in ('127.0.0.1','localhost'):
        return JSONResponse({'message':'Host no autorizado.'},status_code=403)
    origin=request.headers.get('origin')
    allowed={f'http://{h}:{p}' for h in ('127.0.0.1','localhost') for p in ('8765','5173')}
    if origin and origin not in allowed:
        return JSONResponse({'message':'Origen no autorizado.'},status_code=403)
    length=request.headers.get('content-length','0')
    if not length.isdigit() or int(length)>MAX_UPLOAD+1024*1024:
        return JSONResponse({'message':'Solicitud demasiado grande.'},status_code=413)
    path=request.url.path
    protected=path.startswith('/api/v1/') and path!='/api/v1/auth/session'
    if protected:
        bearer=request.headers.get('authorization','')
        header_ok=bearer.startswith('Bearer ') and hmac.compare_digest(bearer[7:].encode('utf-8'),TOKEN.encode('utf-8'))
        sid=request.cookies.get('avs_session','')
        session_ok=sessions.get(sid,0)>time.monotonic()
        if not header_ok and not session_ok:
            return JSONResponse({'message':'Se requiere autenticación local.'},status_code=401)
        if not header_ok and request.method not in ('GET','HEAD') and not origin:
            return JSONResponse({'message':'La sesión requiere un origen local.'},status_code=403)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Cache-Control']='no-store'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'"
    return response


@app.get('/health')
def live():
    return {'status':'alive','service':'alfred-voice-studio'}


@app.post('/api/v1/auth/session')
async def login(request:Request):
    current=time.monotonic()
    auth_failures[:]=[t for t in auth_failures if t>current-60]
    if len(auth_failures)>=10:
        raise ApiError(429,'rate_limit','Espere un minuto antes de intentar de nuevo.')
    body=await object_body(request)
    candidate=body.get('token','') if isinstance(body,dict) else ''
    if not isinstance(candidate,str) or not hmac.compare_digest(candidate.encode('utf-8'),TOKEN.encode('utf-8')):
        auth_failures.append(current)
        raise ApiError(401,'invalid_token','Token local incorrecto.')
    sid=secrets.token_urlsafe(32);sessions[sid]=current+8*3600
    response=JSONResponse({'authenticated':True})
    response.set_cookie('avs_session',sid,httponly=True,samesite='strict',max_age=8*3600,path='/api/v1')
    return response


@app.delete('/api/v1/auth/session')
def logout(request:Request):
    sessions.pop(request.cookies.get('avs_session',''),None)
    response=JSONResponse({'authenticated':False});response.delete_cookie('avs_session',path='/api/v1')
    return response


@app.get('/api/v1/openapi.json')
def schema():
    return app.openapi()


@app.get('/api/v1/health')
def health():
    return {'service_alive':True,'engines':registry.health(),'queue_size':work.qsize(),
            'memory_available_mb':round(psutil.virtual_memory().available/1024**2,1),
            'storage_bytes':usage(),'concurrency':1,'queue_worker_alive':any(t.name=='avs-queue' and t.is_alive() for t in threading.enumerate())}


@app.get('/api/v1/engines')
def engines():
    return [dict(c,capabilities=c,profiles=['studio','conversation']) for c in registry.capabilities()]


@app.get('/api/v1/voices')
def voices():
    return [public_voice(v) for v in store.all('voice')]


@app.get('/api/v1/voices/{voice_id}')
def voice_status(voice_id:str):
    return public_voice(need('voice',voice_id))


@app.patch('/api/v1/voices/{voice_id}')
async def edit_voice(voice_id:str,request:Request):
    body=await object_body(request)
    if set(body)-{'name','description','favorite','tags','archived','is_default'}:
        raise ApiError(422,'invalid_field','Campos de voz no admitidos.')
    with store.lock:
        v=need('voice',voice_id)
        if 'name' in body:
            body['name']=validate_text(body['name'],80,'Nombre')
        if 'description' in body:
            body['description']=validate_text(body['description'],1000,'Descripción')
        if 'tags' in body:
            if not isinstance(body['tags'],list) or len(body['tags'])>12 or any(not isinstance(t,str) or len(t)>40 for t in body['tags']):
                raise ApiError(422,'invalid_tags','Use hasta 12 etiquetas de 40 caracteres.')
        for flag in ('favorite','archived','is_default'):
            if flag in body and not isinstance(body[flag],bool):
                raise ApiError(422,'invalid_flag','Valor booleano requerido.')
        if body.get('is_default') and (v['status']=='revoked' or body.get('archived',v.get('archived'))):
            raise ApiError(409,'voice_unavailable','Una voz archivada o revocada no puede ser predeterminada.')
        if body.get('is_default'):
            for other in store.all('voice'):
                other['is_default']=False;store.put('voice',other)
        v.update(body)
        if v.get('archived'):
            v['is_default']=False
            for j in store.all('job'):
                if j['voice_id']==voice_id:
                    cancel_job(j)
        store.put('voice',v)
    return public_voice(v)


@app.post('/api/v1/samples')
async def upload(file:UploadFile=File(...)):
    storage_check(64*1024*1024)
    raw=await file.read(MAX_UPLOAD+1)
    try:
        metadata,audio=analyze_audio(raw)
    except ValueError as exc:
        raise ApiError(422,'invalid_audio',str(exc))
    ident=str(uuid.uuid4())
    (DATA/'originals'/f'{ident}.bin').write_bytes(raw)
    processed=DATA/'samples'/f'{ident}.wav'
    # Mono mix only; original remains unchanged. No aggressive denoising.
    sf.write(processed,np.mean(audio,axis=1),metadata['sample_rate'],subtype='PCM_16')
    s=dict(metadata,id=ident,created_at=now(),status='analyzed',privacy='private',
           original_sha256=hashlib.sha256(raw).hexdigest(),sample_path=str(processed),root_sample_id=ident)
    store.put('sample',s)
    return {k:v for k,v in s.items() if k!='sample_path'}


@app.get('/api/v1/samples/{sample_id}/audio')
def sample_audio(sample_id:str):
    sample=need('sample',sample_id)
    return FileResponse(sample['sample_path'],media_type='audio/wav')


def sample_family(sample_id):
    sample=need('sample',sample_id)
    root=sample.get('root_sample_id',sample_id)
    return {s['id'] for s in store.all('sample') if s.get('root_sample_id',s['id'])==root}


@app.delete('/api/v1/samples/{sample_id}')
def delete_sample(sample_id:str):
    with store.lock:
        family=sample_family(sample_id)
        if any(v.get('sample_id') in family and v['status']!='revoked' for v in store.all('voice')):
            raise ApiError(409,'sample_in_use','Revoque primero las voces que utilizan esta muestra o sus fragmentos.')
        for sid in family:
            for p in (DATA/'samples'/f'{sid}.wav',DATA/'originals'/f'{sid}.bin'):
                p.unlink(missing_ok=True)
            store.remove('sample',sid)
    return {'deleted':True,'family_members_removed':len(family)}


@app.post('/api/v1/voices',status_code=201)
async def create_voice(request:Request):
    b=await object_body(request)
    consent=b.get('consent',{})
    if not isinstance(consent,dict):
        raise ApiError(422,'consent_required','Se requiere un objeto de autorización.')
    if consent.get('confirmed') is not True or consent.get('basis') not in ('self','own_voice','authorized'):
        raise ApiError(422,'consent_required','Confirme que es su voz o que tiene autorización del titular.')
    scope=validate_text(consent.get('scope'),1000,'Alcance del permiso')
    name=validate_text(b.get('name'),80,'Nombre')
    s=need('sample',b.get('sample_id'))
    if b.get('language','es') not in ('es','en'):
        raise ApiError(422,'unsupported_language','Seleccione español o inglés.')
    v=dict(id=str(uuid.uuid4()),name=name,engine_id=b.get('engine_id'),sample_id=s['id'],
           languages=[b.get('language','es')],origin='reference_clone',version='1',favorite=False,archived=False,is_default=False,
           tags=[],accent_declared=b.get('accent_declared'),accent_evaluated=None,created_at=now(),
           permissions={'basis':consent['basis'],'scope':scope,'confirmed_at':now(),'revocable':True},
           can_delete=True,preview_job_id=None)
    if v['engine_id']=='qwen_cpp':
        if b.get('model_variant','Q4_K_M') not in ('Q4_K_M','Q8_0'):raise ApiError(422,'unsupported_model_variant','Use Q4_K_M o Q8_0.')
        v['model_variant']=b.get('model_variant','Q4_K_M')
    try:
        v.update(registry.create_voice(b.get('engine_id'),v,Path(s['sample_path']),b.get('transcript','')))
    except EngineError as exc:
        raise ApiError(409,exc.code,str(exc))
    with store.lock:
        need('sample',s['id'])
        store.put('voice',v);event('voice.reference_created',v['id'])
    return public_voice(v)


@app.post('/api/v1/voices/{voice_id}/revoke')
def revoke(voice_id:str):
    with store.lock:
        v=need('voice',voice_id)
        if v['origin']=='preset':
            raise ApiError(409,'preset_voice','Archive esta voz preconfigurada; no tiene un consentimiento personal.')
        sid=v.get('sample_id')
        family=sample_family(sid) if sid and store.get('sample',sid) else {sid}
        affected=[voice for voice in store.all('voice') if voice['id']==voice_id or voice.get('sample_id') in family and voice['origin']!='preset']
        ids={voice['id'] for voice in affected}
        # Authorization is invalidated before any destructive filesystem step.
        for voice in affected:
            voice.update(status='revoked',revoked=True,is_default=False,revoked_at=now())
            store.put('voice',voice)
        for j in store.all('job'):
            if j['voice_id'] in ids:
                cancel_job(j)
                remove_job_files(j['id'])
        for entry in store.all('cache'):
            if entry.get('voice_id') in ids:store.remove('cache',entry['id'])
        for sample_id in family:
            if not sample_id:continue
            for p in (DATA/'samples'/f'{sample_id}.wav',DATA/'originals'/f'{sample_id}.bin'):
                p.unlink(missing_ok=True)
            store.remove('sample',sample_id)
        for affected_voice in affected:result=registry.delete_voice(affected_voice)
        event('voice.revoked',voice_id)
    return {'voice':public_voice(need('voice',voice_id)),'affected_voice_ids':sorted(ids),'local_samples_removed':True,'derived_audio_removed':True,'external_copies_removed':False,'external_copies_notice':'Las descargas y copias de diagnóstico realizadas fuera del almacenamiento gestionado deben eliminarse por separado. La grabación original del usuario no se modifica.',**result}


@app.delete('/api/v1/voices/{voice_id}')
def delete_voice(voice_id:str):
    result=revoke(voice_id)
    v=need('voice',voice_id);v['archived']=True;v['deleted']=True;store.put('voice',v)
    return dict(result,deleted=True)


@app.post('/api/v1/jobs/cancel-request')
async def cancel_request(request:Request):
    b=await object_body(request)
    rid=validate_text(b.get('request_id'),100,'request_id')
    with store.lock:
        store.put('cancel',{'id':rid,'created_at':now()})
        for j in store.all('job'):
            if j.get('request_id')==rid:
                cancel_job(j)
    return {'request_id':rid,'cancelled':True}


@app.post('/api/v1/jobs',status_code=202)
async def create_job(request:Request):
    b=await object_body(request)
    text=validate_text(b.get('text'),5000,'Texto')
    v=need('voice',b.get('voice_id'))
    if v['status'] not in ('available','preparing') or v.get('archived'):
        raise ApiError(409,'voice_unavailable','La voz seleccionada está archivada o revocada.')
    settings=b.get('settings') or {}
    if not isinstance(settings,dict) or set(settings)-{'language','profile','speed','delivery_mode','pause_seconds','normalize','use_cache','pronunciations'}:
        raise ApiError(422,'unsupported_settings','Parámetros no admitidos.')
    if settings.get('language',v['languages'][0]).split('-')[0] not in v['languages']:
        raise ApiError(422,'unsupported_language','Idioma incompatible con la voz seleccionada.')
    if settings.get('profile','studio') not in ('studio','fast','premium','conversation'):
        raise ApiError(422,'unsupported_profile','Seleccione Rápido, Premium o Conversación.')
    if settings.get('profile')=='fast' and v['engine_id']!='piper':
        raise ApiError(422,'unsupported_profile','Rápido requiere seleccionar manualmente una voz Piper.')
    if settings.get('profile')=='premium' and not v.get('premium_verified',False):
        raise ApiError(409,'quality_gate','Esta voz todavía no tiene calidad Premium acreditada por evaluación humana.')
    speed=settings.get('speed',1)
    if not isinstance(speed,(int,float)) or isinstance(speed,bool) or not .5<=speed<=2 or (speed!=1 and v['engine_id']!='piper'):
        raise ApiError(422,'unsupported_speed','Velocidad no admitida por el motor.')
    mode=settings.get('delivery_mode','complete')
    if mode not in ('complete','sentence','progressive') or (mode=='sentence' and v['engine_id']!='piper') or (mode=='progressive' and v['engine_id']!='qwen_cpp'):
        raise ApiError(422,'unsupported_delivery','El motor no admite esta modalidad.')
    pause=settings.get('pause_seconds',0)
    if isinstance(pause,bool) or not isinstance(pause,(int,float)) or not math.isfinite(pause) or not 0<=pause<=1 or (pause and v['engine_id']!='piper'):
        raise ApiError(422,'unsupported_pause','Pausa no admitida.')
    for flag in ('normalize','use_cache'):
        if flag in settings and not isinstance(settings[flag],bool):raise ApiError(422,'invalid_flag','Se requiere booleano.')
    if mode in ('sentence','progressive') and (settings.get('normalize') or settings.get('use_cache')):
        raise ApiError(422,'unsupported_processing','Normalización y caché requieren archivo completo.')
    try:spoken,substitutions=pronounce(text,settings.get('pronunciations',[]))
    except ValueError as exc:raise ApiError(422,'invalid_pronunciation',str(exc))
    if v.get('transcript','').strip()==text:
        raise ApiError(422,'novel_phrase_required','Use una frase distinta de la muestra para comprobar el clon.')
    rid=b.get('request_id') or request.headers.get('Idempotency-Key') or str(uuid.uuid4())
    validate_text(rid,100,'request_id')
    payload=dict(text=text,voice_id=v['id'],engine_id=v['engine_id'],voice_version=v['version'],
                 settings=settings,project_id=b.get('project_id'))
    fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    cache_key=hashlib.sha256(json.dumps({'owner':'local','text':spoken,'voice_id':v['id'],'version':v['version'],'model':v.get('model'),'engine':v['engine_id'],'worker_sha256':hashlib.sha256((ROOT/'server/engines/worker.py').read_bytes()).hexdigest(),'piper_cpu_threads':os.getenv('AVS_PIPER_CPU_THREADS','2'),'format':'wav','settings':settings},sort_keys=True).encode()).hexdigest()
    with store.lock:
        v=need('voice',v['id'])
        if v['status']=='revoked' or v.get('archived'):raise ApiError(409,'voice_unavailable','Voz revocada o archivada.')
        old=next((j for j in store.all('job') if j.get('request_id')==rid),None)
        if old:
            if old['fingerprint']!=fingerprint:
                raise ApiError(409,'idempotency_conflict','El identificador ya corresponde a una solicitud diferente.')
            return public_job(old)
        if sum(j['status'] in ('queued','running') for j in store.all('job'))>=10:
            raise ApiError(429,'queue_limit','La cola tiene diez solicitudes pendientes.')
        storage_check(128*1024*1024)
        j=dict(payload,id=str(uuid.uuid4()),request_id=rid,fingerprint=fingerprint,
               status='cancelled' if store.get('cancel',rid) else 'queued',created_at=now(),
               result=None,error=None,attempts=1,retries=0,owner='local',progress=None,
               voice_snapshot=public_voice(v),spoken_text=spoken,pronunciation_substitutions=substitutions,
               chunks=[],cache_key=cache_key,reserved_storage_bytes=128*1024*1024,iteration=ITERATION)
        cached=store.get('cache',cache_key) if settings.get('use_cache') else None
        previous=store.get('job',cached['job_id']) if cached else None
        if j['status']=='queued' and previous and previous['status']=='completed' and Path(previous.get('audio_path','')).is_file() and hashlib.sha256(Path(previous['audio_path']).read_bytes()).hexdigest()==previous['result']['audio_sha256']:
            output=DATA/'audio'/f"{j['id']}.wav";shutil.copy2(previous['audio_path'],output)
            result=dict(previous['result'],cache_hit=True,source_job_id=previous['id'],generation_ms=None,load_ms=None,cold_model_load=None,peak_worker_ram_mb=None,cpu_seconds=None,rtf=None)
            j.update(status='completed',completed_at=now(),result=result,audio_path=str(output),attempts=0)
        else:
            if len([a for a in store.all('attempt') if a.get('iteration')==ITERATION])>=DEVELOPMENT_LIMIT:
                raise ApiError(429,'iteration_budget',f'Se alcanzó el límite {ITERATION} de {DEVELOPMENT_LIMIT} intentos de desarrollo. No se consume aceptación para desarrollar.')
            store.put('attempt',dict(id=j['id'],request_id=rid,iteration=ITERATION,phase='development',engine=j['engine_id'],status=j['status'],reserved_at=now(),input_sha256=hashlib.sha256(text.encode()).hexdigest(),configuration_sha256=fingerprint,inference_started=False,counts_toward_budget=True,retry_of=None))
        store.put('job',j)
        if j['status']=='cancelled':
            j['completed_at']=now();store.put('job',j);finish_attempt(j)
        if j['status']=='queued':
            work.put(j['id'])
        event('job.created',j['id'])
    return public_job(j)


@app.get('/api/v1/jobs')
def jobs():
    return [public_job(j) for j in store.all('job')]


@app.get('/api/v1/jobs/{job_id}')
def job(job_id:str):
    return public_job(need('job',job_id))


@app.post('/api/v1/jobs/{job_id}/cancel')
def cancel(job_id:str):
    return cancel_job(need('job',job_id))


@app.get('/api/v1/jobs/{job_id}/audio')
def job_audio(job_id:str):
    j=need('job',job_id)
    v=store.get('voice',j['voice_id'])
    if v and v['status']=='revoked':
        raise ApiError(410,'voice_revoked','La voz fue revocada.')
    if j['status']!='completed':
        raise ApiError(409,'audio_not_ready','El audio todavía no está disponible.')
    path=Path(j.get('audio_path',''))
    if not path.is_file():
        raise ApiError(410,'audio_missing','El archivo fue eliminado o ya no está disponible.')
    return FileResponse(path,media_type='audio/wav',filename=f'alfred-{job_id}.wav',headers={'X-Audio-Delivery':'completed-file'})


@app.delete('/api/v1/jobs/{job_id}')
def delete_job(job_id:str):
    j=need('job',job_id)
    cancel_job(j)
    remove_job_files(job_id)
    for entry in store.all('cache'):
        if entry['job_id']==job_id:store.remove('cache',entry['id'])
    store.remove('job',job_id)
    for voice in store.all('voice'):
        if voice.get('preview_job_id')==job_id:
            voice['preview_job_id']=next((other['id'] for other in store.all('job') if other['voice_id']==voice['id'] and other['status']=='completed' and Path(other.get('audio_path','')).is_file()),None)
            store.put('voice',voice)
    return {'deleted':True}


@app.get('/api/v1/projects')
def projects():
    return store.all('project')


@app.post('/api/v1/projects',status_code=201)
async def project_create(request:Request):
    b=await object_body(request)
    return store.put('project',{'id':str(uuid.uuid4()),'name':validate_text(b.get('name'),80,'Proyecto'),'created_at':now()})


@app.delete('/api/v1/projects/{project_id}')
def project_delete(project_id:str):
    need('project',project_id)
    for j in store.all('job'):
        if j.get('project_id')==project_id:
            j['project_id']=None;store.put('job',j)
    store.remove('project',project_id)
    return {'deleted':True,'audio_preserved':True}


@app.get('/api/v1/settings')
def settings():
    return store.get('settings','local') or {'id':'local','retention_days':30}


@app.patch('/api/v1/settings')
async def settings_edit(request:Request):
    b=await object_body(request)
    if set(b)-{'retention_days'} or not isinstance(b.get('retention_days'),int) or not 1<=b['retention_days']<=3650:
        raise ApiError(422,'invalid_retention','La retención debe estar entre 1 y 3650 días.')
    value=settings();value.update(b);store.put('settings',value)
    return value


@app.post('/api/v1/retention/run')
def retention():
    cutoff=(datetime.now(timezone.utc)-timedelta(days=settings()['retention_days'])).isoformat()
    removed=0
    for j in store.all('job'):
        if j['created_at']<cutoff and j['status'] not in ('running','queued'):
            delete_job(j['id']);removed+=1
    for s in store.all('sample'):
        if store.get('sample',s['id']) and s['created_at']<cutoff:
            family=sample_family(s['id'])
            if not any(v.get('sample_id') in family and v['status']!='revoked' for v in store.all('voice')):
                delete_sample(s['id'])
    return {'jobs_removed':removed}


@app.get('/api/v1/events')
def get_events():
    return store.all('event')[:100]


@app.get('/api/v1/metrics')
def metrics():
    path=ROOT/f'METRICAS_VOZ_{ITERATION}.json'
    if not path.exists():path=ROOT/'METRICAS_VOZ_V2.json'
    if not path.exists():path=ROOT/'METRICAS_VOZ.json'
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {'status':'NOT_RUN'}


@app.post('/api/v1/playback-events')
async def playback_event(request:Request):
    body=await object_body(request)
    j=need('job',body.get('job_id'))
    if body.get('origin')!='studio' or body.get('event') not in ('first_byte','decoded','playing','paused','resumed','ended','stopped','software_stopped','output_signal','probe_unavailable','generation_received'):
        raise ApiError(422,'invalid_event','Evento de reproducción no admitido.')
    elapsed=body.get('client_elapsed_ms')
    if elapsed is not None and (not isinstance(elapsed,(int,float)) or not 0<=elapsed<3600000):
        raise ApiError(422,'invalid_elapsed','Duración no válida.')
    return store.put('playback',dict(id=str(uuid.uuid4()),job_id=j['id'],event=body['event'],origin='studio',
            client_elapsed_ms=elapsed,captured_at=now(),physical_listening_confirmed=False))


@app.get('/api/v1/playback-events')
def playback_events():
    return store.all('playback')


from server.v2_features import install_v2_routes
install_v2_routes(app,globals())
from server.local_chat import install_chat_routes
install_chat_routes(app,globals())
from server.local_asr import install_asr_routes
install_asr_routes(app,globals())

DIST=ROOT/'frontend'/'dist' 
if DIST.is_dir():
    app.mount('/',StaticFiles(directory=DIST,html=True),name='studio')

