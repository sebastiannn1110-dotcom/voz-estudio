"""Local WAV transcription, owned process, shared inference lane and continuous ledger."""
import asyncio, base64, hashlib, io, json, math, os, re, subprocess, threading, time, uuid, wave
from pathlib import Path
import numpy as np
import psutil
from server.iteration import ITERATION, DEVELOPMENT_LIMIT
from server.studio_budget import voice_limit
from server.resources_v3 import snapshot, assess_load, Watchdog
from server.store import now

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'Systran/faster-whisper-small'
REVISION = '536b0662742c02347bc0e980a01041f333bce120'
WEIGHT_HASH = '3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671'

def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', value):
        raise ValueError('Identificador inválido.')
    return value

def validate(body):
    if set(body) != {'request_id', 'audio_base64', 'mime', 'capture'}:
        raise ValueError('Campos ASR no admitidos.')
    identifier(body['request_id'])
    encoded = body['audio_base64']
    if body['mime'] != 'audio/wav' or not isinstance(encoded, str) or len(encoded) > 16*2**20:
        raise ValueError('Se requiere WAV PCM local, máximo 12 MiB.')
    try:
        raw = base64.b64decode(encoded, validate=True)
        with wave.open(io.BytesIO(raw)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if width != 2 or channels not in (1,2) or rate not in (16000,24000,44100,48000) or not .2 <= frames/rate <= 90:
                raise ValueError('WAV debe ser PCM16, mono/estéreo, entre 0,2 y 90 segundos.')
            pcm = w.readframes(frames)
            if len(pcm) != frames*channels*width: raise ValueError('WAV truncado.')
    except (wave.Error, EOFError, ValueError) as exc:
        raise ValueError('Audio WAV inválido: '+str(exc)) from exc
    capture = body['capture']
    if not isinstance(capture,dict) or set(capture)-{'id','source','device_id','device_label','started_ms','ended_ms'}:
        raise ValueError('Metadatos de captura inválidos.')
    identifier(capture.get('id'))
    if capture.get('source') not in ('microphone','file'): raise ValueError('Indique origen de micrófono o archivo.')
    for key in ('device_id','device_label'):
        if not isinstance(capture.get(key,''),str) or len(capture.get(key,''))>500: raise ValueError('Dispositivo inválido.')
    for key in ('started_ms','ended_ms'):
        v=capture.get(key)
        if v is not None and (not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) or v<0): raise ValueError('Reloj de captura inválido.')
    if capture.get('started_ms') is not None and capture.get('ended_ms') is not None and capture['ended_ms']<capture['started_ms']: raise ValueError('Duración de captura inválida.')
    return raw, {'sample_rate':rate,'channels':channels,'duration_seconds':frames/rate,
                 'peak':float(np.max(np.abs(np.frombuffer(pcm,dtype='<i2').astype(np.float32)))/32768)}

class LocalAsr:
    def __init__(self,data,store,registry,chat=None):
        self.data=Path(data); self.store=store; self.registry=registry; self.chat=chat
        self.private=self.data/'private-v6'; self.private.mkdir(exist_ok=True)
        self.captures=self.private/'captures'; self.captures.mkdir(exist_ok=True)
        self.python=ROOT/'.engines/asr/Scripts/python.exe'; self.model=ROOT/'models/faster-whisper-small'
        self.flags={}; self.process_lock=threading.RLock(); self.active=None; self.proc=None; self.created=None; self.closing=False
        for a in store.all('attempt'):
            if a.get('engine')=='faster-whisper' and a.get('continuation')=='V6' and a['status'] in ('queued','running'):
                a.update(status='failed',finished_at=now(),error={'message':'Servidor reiniciado; intento conservado, sin repetir.'}); store.put('attempt',a)
                r=store.get('local-asr',a['request_id'])
                if r: r.update(status='failed',error=a['error'],completed_at=now()); store.put('local-asr',r)
    def status(self):
        ready=self.python.is_file() and (self.model/'model.bin').is_file()
        return {'available':ready,'model':MODEL,'revision':REVISION,'device':'cpu','compute_type':'int8',
                'local_only':True,'downloads_enabled':False,'reason':None if ready else 'Falta el ASR local ya instalado; no hay descarga automática.'}
    def stop_runtime(self,rid=None):
        with self.process_lock:
            if rid is not None and self.active!=rid:return
            proc=self.proc
            if proc and proc.poll() is None:
                try:
                    parent=psutil.Process(proc.pid)
                    if parent.create_time()!=self.created: raise RuntimeError('Identidad de proceso ASR cambió.')
                    family=parent.children(recursive=True)+[parent]
                    for p in family:
                        try:p.terminate()
                        except psutil.NoSuchProcess:pass
                    _,alive=psutil.wait_procs(family,timeout=3)
                    for p in alive:
                        try:p.kill()
                        except psutil.NoSuchProcess:pass
                    _,alive=psutil.wait_procs(alive,timeout=3)
                    if alive:raise RuntimeError('El proceso ASR no ha liberado recursos.')
                except psutil.NoSuchProcess:pass
                proc.wait(timeout=5)
            self.proc=None; self.created=None
    def cancel(self,rid):
        identifier(rid)
        with self.store.lock:
            self.store.put('asr-cancel',{'id':rid,'captured_at':now()})
            flag=self.flags.get(rid)
            if flag:flag.set()
        self.stop_runtime(rid)
        return {'request_id':rid,'cancel_requested':True,'owned_runtime_stopped':self.active!=rid or self.proc is None}
    def reserve(self,body):
        raw,info=validate(body); rid=body['request_id']; audio_hash=hashlib.sha256(raw).hexdigest()
        fingerprint=hashlib.sha256(json.dumps({'audio':audio_hash,'capture':body['capture'],'revision':REVISION},sort_keys=True).encode()).hexdigest()
        with self.store.lock:
            if self.closing:raise ValueError('ASR cerrándose.')
            previous=self.store.get('local-asr',rid)
            if previous:
                if previous['fingerprint']!=fingerprint:raise ValueError('request_id ya usado para otra captura.')
                return previous,False
            if len(self.flags)>=3:raise ValueError('Demasiadas transcripciones pendientes.')
            if len([a for a in self.store.all('attempt') if a.get('iteration')==ITERATION])>=voice_limit(self.store,ITERATION,DEVELOPMENT_LIMIT):raise ValueError('Presupuesto de desarrollo agotado.')
            aid='asr-'+str(uuid.uuid4()); source=self.captures/(aid+'.wav'); source.write_bytes(raw)
            record={'id':rid,'attempt_id':aid,'fingerprint':fingerprint,'status':'queued','created_at':now(),'capture':body['capture'],
                    'capture_origin_is_client_declared':True,'audio_sha256':audio_hash,'audio_info':info,'private_audio_path':str(source),'result':None,'error':None}
            attempt={'id':aid,'request_id':rid,'iteration':ITERATION,'phase':'development','continuation':'V6','engine':'faster-whisper','model':MODEL,
                     'revision':REVISION,'status':'queued','reserved_at':now(),'inference_started':False,'counts_toward_budget':True,'retry_of':None,'input_sha256':audio_hash}
            self.store.put('attempt',attempt); self.store.put('local-asr',record); self.flags[rid]=threading.Event()
            if self.store.get('asr-cancel',rid):self.flags[rid].set()
        return record,True
    def execute(self,record):
        rid=record['id']; flag=self.flags[rid]; attempt=self.store.get('attempt',record['attempt_id'])
        acquired=False; watchdog=None; started=time.perf_counter(); output=self.private/(attempt['id']+'.json'); observations=[]
        try:
            while not acquired:
                if flag.is_set():raise InterruptedError('Transcripción cancelada antes de comenzar.')
                if time.perf_counter()-started>180:raise TimeoutError('Tiempo máximo esperando el motor.')
                acquired=self.registry.lock.acquire(timeout=.1)
            if flag.is_set():raise InterruptedError('Transcripción cancelada antes de comenzar.')
            self.registry.close()
            if self.chat:self.chat.stop_runtime()
            if record['audio_info']['peak']<.0001:raise ValueError('Audio vacío o silencio digital; no se envía al chat.')
            with (self.model/'model.bin').open('rb') as weights:
                weight_hash=hashlib.file_digest(weights,'sha256').hexdigest()
            if weight_hash!=WEIGHT_HASH:raise RuntimeError('Pesos ASR distintos de la revisión verificada.')
            admission=assess_load({'estimated_incremental_commit_bytes':483546902+1024*2**20,'estimate_uncertainty':'Model disk bytes plus 1 GiB runtime estimate; monitored.'},snapshot())
            if admission['decision']=='WAIT':raise RuntimeError('ASR en espera por recursos: '+'; '.join(admission['reasons']))
            env=dict(os.environ,HF_HUB_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',PYTHONUTF8='1')
            with self.process_lock:
                if flag.is_set():raise InterruptedError('Cancelado al preparar ASR.')
                self.active=rid
                with output.with_suffix('.log').open('w',encoding='utf-8') as log:
                    self.proc=subprocess.Popen([str(self.python),str(ROOT/'server/asr_worker_v6.py'),record['private_audio_path'],str(output),str(self.model)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.created=psutil.Process(self.proc.pid).create_time(); proc=self.proc
                watchdog=Watchdog(proc.pid,admission,180)
            attempt.update(status='running',started_at=now(),process_id=proc.pid,process_created_at=self.created)
            record['status']='running';self.store.put('attempt',attempt);self.store.put('local-asr',record)
            stage=Path(str(output)+'.stage')
            while proc.poll() is None:
                if stage.exists() and stage.read_text('utf-8') in ('inference_started','completed') and not attempt['inference_started']:
                    attempt['inference_started']=True; self.store.put('attempt',attempt)
                if flag.is_set():raise InterruptedError('Transcripción cancelada por el usuario.')
                reason=watchdog.sample()
                if reason:raise RuntimeError('ASR detenido por protección: '+reason)
                time.sleep(.1)
            code=proc.wait()
            if flag.is_set():raise InterruptedError('Resultado ASR descartado tras cancelar.')
            if code or not output.is_file():raise RuntimeError('ASR local falló; consulte su registro privado.')
            result=json.loads(output.read_text('utf-8'))
            result.update(request_id=rid,attempt_id=attempt['id'],capture=record['capture'],audio_sha256=record['audio_sha256'],
                          model=MODEL,revision=REVISION,model_process_exited=True,total_server_ms=(time.perf_counter()-started)*1000,
                          text_sha256=hashlib.sha256(result['text'].encode()).hexdigest())
            attempt.update(status='completed',inference_started=True,result={k:v for k,v in result.items() if k not in ('text','segments','capture')})
            record.update(status='completed',result=result)
        except Exception as exc:
            state='cancelled' if flag.is_set() or isinstance(exc,InterruptedError) else 'failed'
            record.update(status=state,error={'code':type(exc).__name__,'message':str(exc)[:500]});attempt.update(status=state,error=record['error'])
        finally:
            stage=Path(str(output)+'.stage')
            if stage.exists() and stage.read_text('utf-8') in ('inference_started','completed'):attempt['inference_started']=True
            if watchdog:observations=watchdog.observations;watchdog.close()
            if acquired:
                # Never hand the lane to another engine until the child really exits.
                self.stop_runtime(rid)
                with self.process_lock:self.active=None
                self.registry.lock.release()
            attempt['finished_at']=now();record['completed_at']=now()
            with self.store.lock:
                if flag.is_set() and record['status']=='completed':
                    record.update(status='cancelled',result=None,error={'code':'cancelled','message':'Resultado descartado antes de publicar.'})
                    attempt.update(status='cancelled',result=None,error=record['error'])
                self.store.put('attempt',attempt);self.store.put('local-asr',record);self.flags.pop(rid,None)
            (self.private/(attempt['id']+'-resources.json')).write_text(json.dumps({'request_id':rid,'observations':observations}),'utf-8')
        return record
    def review(self,body):
        if set(body)!={'asr_request_id','turn_id','submitted_text','mode'}:raise ValueError('Revisión inválida.')
        rid=identifier(body['asr_request_id']); turn=identifier(body['turn_id']); text=body['submitted_text']
        if not isinstance(text,str) or not 1<=len(text)<=12000 or body['mode'] not in ('chat','read'):raise ValueError('Texto revisado inválido.')
        r=self.store.get('local-asr',rid)
        if not r or r['status']!='completed' or self.store.get('asr-cancel',rid):raise ValueError('No existe transcripción completada vigente.')
        original=r['result']['text']; item={'id':turn,'asr_request_id':rid,'capture_id':r['capture']['id'],'recorded_at':now(),
             'original_asr_text':original,'submitted_text':text,'submitted_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
             'edited':text!=original,'mode':body['mode'],'explicit_send':True,'verbatim_human_transcript':None}
        prior=self.store.get('asr-review',turn)
        if prior:
            if prior['submitted_text_sha256']!=item['submitted_text_sha256'] or prior['asr_request_id']!=rid:raise ValueError('Turno ya revisado con otro contenido.')
            return prior
        return self.store.put('asr-review',item)

def install_asr_routes(app,context):
    from fastapi import Request
    asr=LocalAsr(context['DATA'],context['store'],context['registry'],context.get('local_chat'));context['local_asr']=asr
    @app.get('/api/v1/asr/status')
    def status():return asr.status()
    @app.post('/api/v1/asr/cancel-request')
    async def cancel(request:Request):
        try:return await asyncio.to_thread(asr.cancel,(await context['object_body'](request)).get('request_id'))
        except ValueError as exc:raise context['ApiError'](422,'asr_cancel',str(exc))
    @app.post('/api/v1/asr/review')
    async def review(request:Request):
        try:return asr.review(await context['object_body'](request))
        except ValueError as exc:raise context['ApiError'](422,'asr_review',str(exc))
    @app.post('/api/v1/asr')
    async def transcribe(request:Request):
        try:record,new=asr.reserve(await context['object_body'](request))
        except ValueError as exc:raise context['ApiError'](409,'asr_input_or_budget',str(exc))
        if not new:return record
        task=asyncio.create_task(asyncio.to_thread(asr.execute,record))
        while not task.done():
            if await request.is_disconnected():await asyncio.to_thread(asr.cancel,record['id'])
            await asyncio.wait([task],timeout=.15)
        return await task
    return asr
