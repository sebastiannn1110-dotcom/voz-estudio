"""Local, explicitly attested acting takes. Paths and transcripts stay out of job plans."""
import hashlib
import io
import re
import shutil
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import File, Form, UploadFile, Request
from fastapi.responses import FileResponse

from server.audio import MAX_UPLOAD, analyze_audio
from server.quoted_emotions import CANONICAL_STYLES, SpeechPlanError
from server.store import now

KIND = 'studio-style-reference'


def supported(voice):
    return (voice.get('engine_id') in ('qwen_cpp','qwen') and voice.get('origin')=='reference_clone'
            and voice.get('status') in ('available','preparing') and not voice.get('archived')
            and not voice.get('revoked') and bool(voice.get('sample_path')))


def by_voice(store,voice):
    if not supported(voice):return []
    return [r for r in store.all(KIND) if r['parent_voice_id']==voice['id'] and r['confirmed']]


def resample_mono(x,sr,target):
    """Band-limited windowed sinc, bounded working sets even on a 30s take."""
    if sr==target:return x
    n=round(len(x)*target/sr)
    output=np.empty(n,dtype=np.float32)
    cutoff=min(1.,target/sr)*.96
    radius=int(np.ceil(16/cutoff))
    steps=np.arange(-radius+1,radius+1)
    for start in range(0,n,4096):
        times=np.arange(start,min(start+4096,n))*(sr/target)
        locations=np.floor(times).astype(np.int64)[:,None]+steps
        delta=locations-times[:,None]
        weights=np.sinc(delta*cutoff)*np.sinc(delta/radius)
        weights/=weights.sum(axis=1,keepdims=True)
        output[start:start+len(times)]=(x[locations.clip(0,len(x)-1)]*weights).sum(axis=1)
    return output


def reference_map(rows):
    available={}
    for row in rows:
        if Path(row['sample_path']).is_file():
            available.setdefault(row['style'],[]).append(row['intensity'])
    return {key:sorted(set(vals)) for key,vals in available.items()}


def bind_references(plan,rows):
    """Bind the exact immutable take selected during planning, never a different take on retry."""
    linked={}
    for s in plan['segments']:
        style=s.get('style','neutral')
        if style=='neutral' and not s.get('intensity'):continue
        ref=next((x for x in rows if x['style']==style and x['intensity']==s.get('intensity')),None)
        if not ref:
            if not plan['ready']:continue
            raise SpeechPlanError('reference_missing','Falta la toma de la misma voz y la intensidad elegida. Revisa el banco de interpretación.')
        linked[str(s['seq'])]=ref['id']
    if linked:
        plan['style_reference_ids']=linked
        plan['plan_sha256']=hashlib.sha256((plan['plan_sha256']+repr(sorted(linked.items()))).encode()).hexdigest()
    return plan


def resolve_references(store,voice,plan):
    linked=plan.get('style_reference_ids',{})
    result={}
    for seq,ident in linked.items():
        record=store.get(KIND,ident)
        s=plan['segments'][int(seq)]
        if (not supported(voice) or not record or not record.get('confirmed')
                or record['parent_voice_id']!=voice['id'] or record['style']!=s['style']
                or record['intensity']!=s['intensity']):
            raise SpeechPlanError('reference_missing','La toma elegida ya no está disponible para esta voz.')
        path=Path(record['sample_path'])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record['audio_sha256']:
            raise SpeechPlanError('reference_changed','La toma cambió o falta. Vuelve a incorporarla con su transcripción.')
        result[seq]={k:record[k] for k in ('id','parent_voice_id','sample_path','transcript','reference_mode','style','intensity')}
    return result


def remove_take(context,record):
    # Only files managed by this bank. Never follow a stored user-provided path.
    data=context['DATA']
    ident=str(uuid.UUID(record['id']))
    for folder,ext in [('style-takes','.wav'),('style-originals','.wav')]:
        (data/folder/(ident+ext)).unlink(missing_ok=True)
    context['registry'].delete_voice({'id':ident})
    context['store'].remove(KIND,ident)


def install_reference_routes(app,c):
    Error,need,store,data=c['ApiError'],c['need'],c['store'],c['DATA']
    prefix='/api/v1/voices/{voice_id}/style-references'
    def expose(row):
        return {k:row[k] for k in ('id','style','intensity','duration_seconds','transcript','created_at')}
    def get_take(voice_id,ref_id):
        v=need('voice',voice_id)
        r=need(KIND,ref_id)
        if not supported(v) or r['parent_voice_id']!=voice_id:
            raise Error(404,'reference_missing','La toma no pertenece a esta voz activa.')
        return r

    @app.get(prefix)
    def list_takes(voice_id:str):
        voice=need('voice',voice_id)
        return dict(supported=supported(voice),reason='' if supported(voice) else 'Elige un clon Qwen Base activo. Las voces predefinidas no admiten muestras propias.',
                    references=[expose(r) for r in by_voice(store,voice)],styles=list(CANONICAL_STYLES))

    @app.post(prefix,status_code=201)
    async def save_take(voice_id:str,file:UploadFile=File(...),style:str=Form(...),intensity:int=Form(...),
                        transcript:str=Form(...),confirmed:bool=Form(...)):
        if not supported(need('voice',voice_id)):
            raise Error(422,'unsupported_voice','Selecciona un clon Qwen activo.')
        transcript=transcript.strip()
        if not confirmed or style not in CANONICAL_STYLES or not 1<=intensity<=100:
            raise Error(422,'reference_consent','Confirma que es la misma persona y elige una interpretación e intensidad válidas.')
        if not transcript or len(transcript)>600 or re.search(r'[\x00<>\[\]]',transcript):
            raise Error(422,'reference_transcript','Transcribe solo lo dicho en la grabación, sin etiquetas, hasta 600 caracteres.')
        raw=await file.read(MAX_UPLOAD+1)
        try:
            meta,channels=analyze_audio(raw)
            if meta['format']!='WAV' or sf.info(io.BytesIO(raw)).subtype!='PCM_16' or meta['duration_seconds']>30:
                raise ValueError('Usa un WAV PCM de 16 bits de 3 a 30 segundos.')
            if meta['clipped_fraction']>.005:raise ValueError('La toma está saturada. Reduce la ganancia y graba de nuevo.')
            mono=channels.mean(axis=1)
            if np.sqrt(np.mean(mono**2))<.001:raise ValueError('El canal mono queda en silencio. Revisa la grabación estéreo.')
        except (ValueError,RuntimeError) as exc:raise Error(422,'invalid_style_take',str(exc))
        import asyncio
        signal=await asyncio.to_thread(resample_mono,mono,meta['sample_rate'],24000)
        peak=float(np.max(np.abs(signal)))
        if peak>.995:signal*=.995/peak
        with store.lock:
            voice=need('voice',voice_id)
            if not supported(voice):raise Error(409,'voice_unavailable','La voz ha cambiado.')
            rows=by_voice(store,voice)
            if any(r['style']==style and r['intensity']==intensity for r in rows):
                raise Error(409,'duplicate_take','Ya existe una toma para esa intensidad. Selecciona otra intensidad o elimina la toma anterior.')
            if len(rows)>=90:raise Error(409,'reference_limit','Hay 90 tomas para esta voz. Revisa las que quieras conservar.')
            size=len(raw)+len(signal)*2+4096
            c['storage_check'](size)
            if shutil.disk_usage(data).free<size+64*2**20:raise Error(507,'storage_limit','Espacio libre insuficiente para esta toma.')
            ident=str(uuid.uuid4())
            original=data/'style-originals'/(ident+'.wav')
            path=data/'style-takes'/(ident+'.wav')
            for p in (path,original):p.parent.mkdir(exist_ok=True)
            try:
                original.write_bytes(raw)
                sf.write(path,signal,24000,subtype='PCM_16')
                r=dict(id=ident,style=style,intensity=intensity,parent_voice_id=voice_id,reference_mode='icl',
                       duration_seconds=len(signal)/24000,original_sha256=hashlib.sha256(raw).hexdigest(),
                       audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),sample_path=str(path),
                       transcript=transcript,confirmed=True,created_at=now(),identity_verified_by_engine=None)
                store.put(KIND,r)
            except Exception:
                original.unlink(missing_ok=True);path.unlink(missing_ok=True);raise
            return expose(r)

    @app.get(prefix+'/{ref_id}/audio')
    def hear_take(voice_id:str,ref_id:str):
        r=get_take(voice_id,ref_id)
        if not Path(r['sample_path']).is_file():raise Error(410,'reference_missing','Falta la toma local.')
        return FileResponse(r['sample_path'],media_type='audio/wav')

    @app.delete(prefix+'/{ref_id}')
    def delete_take(voice_id:str,ref_id:str):
        with store.lock:
            r=get_take(voice_id,ref_id)
            if any(j['status'] in ('running','queued') for j in store.all('job')) or c['registry'].lock.locked():
                raise Error(409,'engine_busy','Espera a que termine el trabajo antes de quitar una toma.')
            remove_take(c,r)
            return {'deleted':True,'historical_audio_retained':True}
