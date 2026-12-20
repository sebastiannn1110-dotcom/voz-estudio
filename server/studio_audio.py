"""Bounded local audio exports and acoustic measurements; no inference or identity score."""
import hashlib
import math
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

BLOCK_FRAMES=16384
PITCH_WINDOWS=64
PAUSE_LIMIT=100


def _segment_ranges(job):
    chunks=(job.get('result') or {}).get('chunks') or job.get('chunks') or []
    position=0;previous=-1;ranges={}
    if not chunks:raise ValueError('No hay inventario verificado de segmentos.')
    for index,chunk in enumerate(chunks):
        seq=chunk.get('segment_id');count=chunk.get('frames')
        if (chunk.get('seq')!=index or type(seq) is not int or seq<0 or seq<previous
                or type(count) is not int or count<=0 or chunk.get('kind') not in ('speech','pause')):
            raise ValueError('El inventario de segmentos no es válido.')
        if chunk['kind']=='speech':
            first,_=ranges.get(seq,(position,0));ranges[seq]=(first,position+count-first)
        previous=seq;position+=count
    if set(ranges)!=set(range(previous+1)):raise ValueError('Falta audio de un segmento.')
    expected=(job.get('result') or {}).get('completion',{}).get('assembled_frames')
    if expected is not None and expected!=position:raise ValueError('El inventario no coincide con el audio verificado.')
    return ranges,position


def segment_bounds(job,seq):
    """Final-WAV frame offset and count, excluding the segment's leading/trailing pauses."""
    if type(seq) is not int or seq<0:raise ValueError('Seleccione un segmento válido.')
    ranges,_=_segment_ranges(job)
    if seq not in ranges:raise ValueError('El segmento no existe.')
    return ranges[seq]


def export_audio(source,format_name,start=0,count=None):
    """Encode in bounded blocks to a temporary file; caller owns its removal."""
    if format_name not in ('WAV','MP3'):raise ValueError('Formato no admitido.')
    subtype='PCM_16' if format_name=='WAV' else 'MPEG_LAYER_III'
    if not sf.check_format(format_name,subtype):raise ValueError('El codificador local no dispone de este formato.')
    with tempfile.NamedTemporaryFile(prefix='voz-studio-',suffix='.'+format_name.lower(),delete=False) as handle:
        target=Path(handle.name)
    try:
        with sf.SoundFile(source) as audio:
            if not 1<=audio.channels<=2 or audio.frames<1:raise ValueError('Formato de audio no compatible.')
            remaining=audio.frames-start if count is None else count
            if type(start) is not int or type(remaining) is not int or start<0 or remaining<=0 or start+remaining>audio.frames:
                raise ValueError('El segmento queda fuera del WAV final.')
            audio.seek(start)
            with sf.SoundFile(target,'w',samplerate=audio.samplerate,channels=audio.channels,format=format_name,subtype=subtype) as output:
                while remaining:
                    block=audio.read(min(BLOCK_FRAMES,remaining),dtype='float32',always_2d=True)
                    if len(block)==0 or not np.isfinite(block).all():raise ValueError('Audio incompleto o inválido.')
                    output.write(block);remaining-=len(block)
        return target
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _db(value):
    return 20*math.log10(value) if value>0 else None


def _pitch(audio):
    size=round(audio.samplerate*.06)
    if audio.frames<size:return dict(median_hz=None,estimated_windows=0,sampled_windows=0)
    count=min(PITCH_WINDOWS,max(1,audio.frames//size));values=[]
    for start in np.linspace(0,audio.frames-size,count,dtype=np.int64):
        audio.seek(int(start));channels=audio.read(size,dtype='float32',always_2d=True)
        x=channels[:,int(np.argmax(np.mean(channels*channels,axis=0)))]
        if np.sqrt(np.mean(x*x))<.005:continue
        step=max(1,audio.samplerate//12000);x=x[::step];rate=audio.samplerate/step
        # A low-pass envelope or DC drift can peak at the edge of the search
        # band. Require an actual local maximum and normalize overlapping energy.
        x=x.astype(np.float64)-x.mean()
        x=np.sign(x)*np.maximum(0,np.abs(x)-.15*np.max(np.abs(x)))
        spectrum=np.fft.rfft(x,n=1<<(2*len(x)-1).bit_length())
        correlation=np.fft.irfft(spectrum*np.conj(spectrum))[:len(x)]
        low=max(1,int(rate/500));high=min(len(x)-1,int(rate/60))
        if high<=low or correlation[0]<=0:continue
        energy=np.r_[0.,np.cumsum(x*x)]
        lags=np.arange(high+2)
        normal=np.sqrt(energy[len(x)-lags]*np.maximum(0,energy[-1]-energy[lags]))
        score=correlation[:high+2]/np.maximum(normal,1.e-12)
        peaks=np.flatnonzero((score[1:-1]>score[:-2]) & (score[1:-1]>=score[2:]))+1
        peaks=peaks[(peaks>=low)&(score[peaks]>=.55)]
        if not len(peaks):continue
        lag=next(int(p) for p in peaks if score[p]>=.9*max(score[peaks]))
        values.append(rate/lag)
    return dict(median_hz=float(np.median(values)) if values else None,
                minimum_hz=float(min(values)) if values else None,maximum_hz=float(max(values)) if values else None,
                estimated_windows=len(values),sampled_windows=count,range_hz=[60,500],
                method='Autocorrelación en hasta 64 ventanas de 60 ms; estimación acústica, no identificación de voz.')


def analyze_file(path):
    """Whole-file levels and energy pauses; memory does not grow with audio duration."""
    with sf.SoundFile(path) as audio:
        sr=audio.samplerate;channels=audio.channels;frames=audio.frames
        if not 8000<=sr<=192000 or channels not in (1,2) or frames<1:raise ValueError('Audio no compatible con el análisis.')
        square_sum=0.;peak=0.;clipped=0;read_frames=0
        window=max(1,round(sr*.02));pending=np.empty(0,dtype=np.float32)
        silent_frames=0;run=0;pauses=0;pause_frames=0;longest=0;durations=[]
        def finish_pause():
            nonlocal run,pauses,pause_frames,longest
            if run>=round(sr*.2):
                pauses+=1;pause_frames+=run;longest=max(longest,run)
                if len(durations)<PAUSE_LIMIT:durations.append(run/sr)
            run=0
        def energy(samples):
            nonlocal run,silent_frames
            if np.sqrt(np.mean(samples.astype(np.float64)**2))<10**(-45/20):
                run+=len(samples);silent_frames+=len(samples)
            else:finish_pause()
        while True:
            block=audio.read(BLOCK_FRAMES,dtype='float32',always_2d=True)
            if not len(block):break
            if not np.isfinite(block).all():raise ValueError('El audio contiene muestras inválidas.')
            read_frames+=len(block);absolute=np.abs(block)
            peak=max(peak,float(absolute.max()));clipped+=int(np.count_nonzero(absolute>=.999))
            square_sum+=float(np.sum(block.astype(np.float64)**2))
            mono=np.concatenate((pending,np.sqrt(np.mean(block*block,axis=1))))
            stop=len(mono)//window*window
            for start in range(0,stop,window):energy(mono[start:start+window])
            pending=mono[stop:].copy()
        if len(pending):energy(pending)
        finish_pause()
        if read_frames!=frames:raise ValueError('El WAV está truncado.')
        rms=math.sqrt(square_sum/(frames*channels))
        return dict(duration_seconds=frames/sr,frames=frames,sample_rate=sr,channels=channels,
                    level=dict(rms=rms,rms_dbfs=_db(rms),peak=peak,peak_dbfs=_db(peak)),
                    clipping=dict(threshold=.999,sample_count=clipped,fraction=clipped/(frames*channels)),
                    pauses=dict(count=pauses,total_seconds=pause_frames/sr,longest_seconds=longest/sr,
                                durations_seconds=durations,durations_truncated=pauses>PAUSE_LIMIT,
                                low_energy_fraction=silent_frames/frames,threshold_dbfs=-45,minimum_seconds=.2,
                                method='Energía en ventanas de 20 ms; incluye silencios iniciales/finales y no verifica habla.'),
                    pitch=_pitch(audio),human_quality_verified=False,speaker_identity_verified=None)


def _sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def _reference_comparison(c,job,output):
    store=c['store'];voice=store.get('voice',job['voice_id'])
    sample=store.get('sample',voice.get('sample_id')) if voice and voice.get('sample_id') else None
    root=store.get('sample',sample.get('root_sample_id',sample['id'])) if sample else None
    if not root:return dict(available=False,reason='No hay referencia original vinculada.',identity_verified=None)
    path=Path(c['DATA'])/'originals'/(root['id']+'.bin')
    if not path.is_file() or not root.get('original_sha256') or _sha(path)!=root['original_sha256']:
        return dict(available=False,reason='La referencia original falta o cambió.',identity_verified=None)
    try:reference=analyze_file(path)
    except (ValueError,RuntimeError):return dict(available=False,reason='La referencia original no se puede analizar.',identity_verified=None)
    differences={}
    for key in ('rms_dbfs','peak_dbfs'):
        a,b=output['level'][key],reference['level'][key];differences[key]=a-b if a is not None and b is not None else None
    a,b=output['pitch']['median_hz'],reference['pitch']['median_hz']
    differences['median_pitch_hz']=a-b if a is not None and b is not None else None
    return dict(available=True,source='original_uploaded_reference',reference=reference,differences=differences,
                identity_verified=None,similarity_score=None,
                interpretation='Diferencias de nivel y tono entre señales con textos posiblemente distintos; no miden identidad ni calidad.')


def install_audio_routes(c):
    app=c['app'];Error=c['ApiError']
    def authorized(job_id):
        response=c['job_audio'](job_id)
        return c['need']('job',job_id),Path(response.path)
    def download(path,media,filename):
        return FileResponse(path,media_type=media,filename=filename,
                            headers={'Cache-Control':'no-store'},background=BackgroundTask(path.unlink,missing_ok=True))

    @app.get('/api/v1/jobs/{job_id}/audio.mp3')
    def mp3(job_id:str):
        _,source=authorized(job_id)
        try:target=export_audio(source,'MP3')
        except (ValueError,RuntimeError) as exc:raise Error(422,'mp3_unavailable',str(exc))
        return download(target,'audio/mpeg','voz-estudio.mp3')

    @app.get('/api/v1/jobs/{job_id}/segments/{seq}/audio')
    def segment_audio(job_id:str,seq:int):
        job,source=authorized(job_id)
        try:
            start,count=segment_bounds(job,seq)
            if _segment_ranges(job)[1]!=sf.info(source).frames:raise ValueError('El inventario no coincide con el WAV final.')
            target=export_audio(source,'WAV',start,count)
        except (ValueError,RuntimeError) as exc:raise Error(422,'segment_unavailable',str(exc))
        return download(target,'audio/wav',f'voz-estudio-segmento-{seq+1}.wav')

    @app.get('/api/v1/jobs/{job_id}/analysis')
    def analysis(job_id:str):
        job,source=authorized(job_id)
        try:output=analyze_file(source)
        except (ValueError,RuntimeError) as exc:raise Error(422,'analysis_unavailable',str(exc))
        segments=[]
        try:
            ranges,total=_segment_ranges(job)
            if total!=output['frames']:raise ValueError('Inventario distinto del WAV final.')
            segments=[dict(seq=seq,start_seconds=start/output['sample_rate'],duration_seconds=count/output['sample_rate']) for seq,(start,count) in ranges.items()]
        except ValueError:pass
        return dict(job_id=job_id,output=output,segments=segments,
                    reference_comparison=_reference_comparison(c,job,output),
                    limitations=['Las métricas no verifican palabras, emoción, identidad ni naturalidad.'])
