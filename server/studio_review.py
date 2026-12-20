"""Word-level QA of the actual saved waveform, sharing the local ASR ledger."""
import base64
import hashlib
import io
import re
import unicodedata
from pathlib import Path

import soundfile as sf
from fastapi import Request

from server.local_asr import REVISION
from server.resources_v3 import assess_load, snapshot
from server.speech_plan import prepare_speech
from server.studio_references import resample_mono
from server.studio_audio import segment_bounds


def words(value):
    # Compare spoken forms. Keep accents and ñ so a stress change is visible for review.
    if re.search(r'\d',value):
        try:
            value=prepare_speech(value,dict(interpret_quoted_emotions=False,apply_dictionary=False),
                                 preview=True)['spoken_text']
        except ValueError:
            pass
    return re.findall(r'[^\W_]+',unicodedata.normalize('NFC',value).casefold())


def compare_words(expected,transcript):
    a,b=words(expected),words(transcript)
    if not a or len(a)*len(b)>4_000_000:
        raise ValueError('Selecciona un segmento más corto con texto.')
    # Keep just one row of distances and one byte of backtrace per pair of words.
    trace=[bytearray([3])*(len(b)+1)]
    old=list(range(len(b)+1))
    for i,word in enumerate(a,1):
        row=[i]
        direction=bytearray([2])
        for j,heard in enumerate(b,1):
            if word==heard:cost,op=old[j-1],0
            else:
                best=min(old[j-1],old[j],row[-1])
                cost,op=best+1,1 if best==old[j-1] else 2 if best==old[j] else 3
            row.append(cost)
            direction.append(op)
        old=row
        trace.append(direction)
    differences=[]
    i,j=len(a),len(b)
    while i or j:
        op=trace[i][j]
        if op:
            repeat=op==3 and ((j>1 and b[j-2]==b[j-1]) or (j<len(b) and b[j]==b[j-1]))
            kind='repetición' if repeat else ('','sustitución','omisión','adición')[op]
            differences.append(dict(kind=kind,expected=a[i-1] if op!=3 else '',
                                    heard=b[j-1] if op!=2 else '',position=i if op!=3 else i+1))
        i-=int(op!=3)
        j-=int(op!=2)
    return dict(expected=expected,transcript=transcript,word_count=len(a),
                wer=len(differences)/len(a),differences=differences[::-1],listening_score=None)


def capture(path,job,seq):
    with sf.SoundFile(path) as f:
        if seq is None:
            start,count=0,len(f)
            expected=job.get('spoken_text') or job['text']
        else:
            start,count=segment_bounds(job,seq)
            expected=job['speech_plan']['segments'][seq]['text']
        if not .2<=count/f.samplerate<=90 or start<0 or start+count>len(f):
            raise ValueError('Selecciona un fragmento de 0,2 a 90 segundos con límites válidos.')
        f.seek(start)
        audio=f.read(count,dtype='float32',always_2d=True).mean(axis=1)
        rate=f.samplerate
    if rate not in (16000,24000,44100,48000):
        audio=resample_mono(audio,rate,16000)
        rate=16000
    output=io.BytesIO()
    sf.write(output,audio,rate,format='WAV',subtype='PCM_16')
    return expected,output.getvalue()


def install_review_routes(c):
    app,Error,asr=c['app'],c['ApiError'],c['local_asr']

    @app.post('/api/v1/jobs/{job_id}/verify')
    def verify(job_id:str,body:dict):
        seq=body.get('segment_id')
        if set(body)-{'segment_id'} or seq is not None and (type(seq) is not int or seq<0):
            raise Error(422,'invalid_segment','Selecciona un fragmento válido.')
        path=c['job_audio'](job_id).path
        job=c['need']('job',job_id)
        if seq is not None and seq>=len((job.get('speech_plan') or {}).get('segments',[])):
            raise Error(422,'invalid_segment','Este audio no tiene ese fragmento.')
        try:expected,raw=capture(path,job,seq)
        except (ValueError,KeyError,IndexError,RuntimeError,OSError) as exc:
            raise Error(422,'review_audio',str(exc))
        rid='review-'+hashlib.sha256(f'{job_id}/{seq}/{REVISION}'.encode()+raw).hexdigest()
        previous=c['store'].get('local-asr',rid)
        if not previous:
            status=asr.status()
            if not status['available']:raise Error(409,'missing_asr',status['reason'])
            admission=assess_load({'estimated_incremental_commit_bytes':483546902+1024*2**20},snapshot())
            if admission['decision']=='WAIT':
                raise Error(409,'resource_admission','No hay memoria suficiente para transcribir. No se reservó ningún intento.')
            c['storage_check'](len(raw)+2**20)
        try:
            record,fresh=asr.reserve(dict(request_id=rid,audio_base64=base64.b64encode(raw).decode('ascii'),
                                          mime='audio/wav',capture=dict(id=rid,source='file')))
        except ValueError as exc:
            raise Error(429 if 'presupuesto' in str(exc).lower() else 409,'asr_reservation',str(exc))
        if fresh:
            try:record=asr.execute(record)
            finally:
                # This private, derived copy is never the saved WAV or a microphone recording.
                temp=asr.captures/(record['attempt_id']+'.wav')
                if temp==Path(record['private_audio_path']):temp.unlink(missing_ok=True)
        if record['status']!='completed':
            detail=(record.get('error') or {}).get('message') or 'La revisión ya está en curso.'
            raise Error(409,'asr_incomplete',detail)
        c['job_audio'](job_id)
        try:result=compare_words(expected,record['result']['text'])
        except ValueError as exc:raise Error(422,'review_text',str(exc))
        return dict(**result,segment_id=seq,reused=not fresh,attempt_id=record['attempt_id'],
                    audio_sha256=record['audio_sha256'],asr_revision=REVISION)
