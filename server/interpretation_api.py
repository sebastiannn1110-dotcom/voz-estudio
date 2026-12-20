"""Authorized, in-memory listening versions. No model or automatic rating."""
import uuid
from fastapi.responses import Response
import psutil
from server.interpretation import VERSION,STYLES,LOCK,process,MAX_SECONDS
from server.studio_audio import segment_bounds
from server.store import now


def install_interpretation_routes(context):
    app=context['app']
    Error=context['ApiError']
    base='/api/v1/jobs/{job_id}'

    def check(job_id,style,intensity,seq):
        original=context['job_audio'](job_id)
        job=context['need']('job',job_id)
        voice=context['need']('voice',job['voice_id'])
        if voice.get('origin')!='reference_clone' or voice.get('status')!='available' or voice.get('archived'):
            raise Error(409,'clone_required','Elige una grabación de tu clon activo.')
        if (not isinstance(style,str) or style not in STYLES or type(intensity) is not int
            or not 1<=intensity<=100 or (seq is not None and (type(seq) is not int or seq<0))):
            raise Error(422,'invalid_interpretation','Elige un estilo, una intensidad de 1 a 100 y un fragmento válido.')
        if not .25<=(job['result'].get('duration_seconds') or 0)<=MAX_SECONDS:
            raise Error(422,'short_audio_required','Elige una grabación de hasta 45 segundos.')
        try:bounds=segment_bounds(job,seq) if seq is not None else None
        except ValueError as e:raise Error(422,'bad_segment',str(e))
        return original.path,job,bounds

    @app.get(base+'/interpretation/{style}')
    def preview(job_id:str,style:str,intensity:int=75,format:str='wav',segment_id:int|None=None):
        if format not in ('mp3','wav'):raise Error(422,'bad_format','Usa WAV o MP3.')
        path,job,bounds=check(job_id,style,intensity,segment_id)
        if not LOCK.acquire(timeout=6):raise Error(409,'preview_busy','Espera a que termine la versión anterior.')
        try:
            if psutil.virtual_memory().available<704*2**20:
                raise Error(409,'preview_memory','Espera a que haya más memoria disponible.')
            if not context['registry'].lock.acquire(blocking=False):
                raise Error(409,'engine_busy','Espera a que termine la tarea de voz.')
            try:
                raw=process(path,style,intensity,bounds,format)
            except (ValueError,RuntimeError,ImportError,OSError) as e:
                raise Error(422,'interpretation_failed','No se pudo procesar esta toma con Praat. Prueba otro clip con voz clara.') from e
            finally:context['registry'].lock.release()
            # Recheck that the clip was not revoked or deleted while processing.
            check(job_id,style,intensity,segment_id)
            return Response(raw,media_type='audio/wav' if format=='wav' else 'audio/mpeg',
                            headers={'Content-Disposition':f'inline; filename="voz-{style}-{intensity}.{format}"',
                            'X-Interpretation-Method':VERSION,'Cache-Control':'private, no-store'})
        finally:LOCK.release()

    @app.post(base+'/interpretation-review',status_code=201)
    def review(job_id:str,body:dict):
        style=body.get('style');level=body.get('intensity');seq=body.get('segment_id')
        _,job,_=check(job_id,style,level,seq)
        recognized,notes=body.get('recognized_style'),body.get('notes','')
        if body.get('heard_confirmed') is not True:
            raise Error(422,'listening_required','Confirma la escucha de las dos pistas.')
        if (any(type(body.get(k)) is not int or not 1<=body[k]<=10 for k in ('naturalness','similarity'))
            or not isinstance(recognized,str) or not 1<=len(recognized.strip())<=100
            or not isinstance(notes,str) or len(notes)>1000):
            raise Error(422,'invalid_rating','Revisa las puntuaciones y la emoción percibida.')
        rating=dict(id=str(uuid.uuid4()),job_id=job_id,segment_id=seq,method=VERSION,
                    original_sha256=job['result'].get('audio_sha256'),style=style,intensity=level,
                    naturalness=body['naturalness'],similarity=body['similarity'],
                    recognized_style=recognized.strip(),notes=notes.strip(),heard_confirmed=True,
                    blinded=False,created_at=now())
        context['store'].put('interpretation-review',rating)
        return {'id':rating['id'],'created_at':rating['created_at']}
