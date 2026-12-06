import io
import numpy as np
import soundfile as sf

MAX_UPLOAD = 20 * 1024 * 1024

def analyze_audio(raw: bytes):
    if len(raw)>MAX_UPLOAD:
        raise ValueError('La muestra supera 20 MB.')
    valid = ((raw[:4]==b'RIFF' and raw[8:12]==b'WAVE') or raw[:4]==b'fLaC' or raw[:4]==b'OggS')
    if not valid:
        raise ValueError('Formato real no admitido. Use WAV, FLAC u Ogg; no basta renombrar un archivo.')
    try:
        info = sf.info(io.BytesIO(raw))
        if info.channels not in (1,2) or not 8000 <= info.samplerate <= 96000:
            raise ValueError('Use audio mono o estéreo entre 8 y 96 kHz.')
        duration = info.frames/info.samplerate
        if not 3 <= duration <= 60:
            raise ValueError('La muestra debe durar entre 3 y 60 segundos.')
        audio, sr = sf.read(io.BytesIO(raw),dtype='float32',always_2d=True)
    except (RuntimeError, sf.LibsndfileError) as exc:
        raise ValueError('No se pudo decodificar la muestra. Exporte un WAV PCM válido.') from exc
    if not np.isfinite(audio).all():
        raise ValueError('El audio contiene valores inválidos.')
    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(audio**2)))
    clipped = float(np.mean(np.abs(audio)>=.999))
    if rms<.001:
        raise ValueError('La señal es demasiado débil o silenciosa. Acerque el micrófono y vuelva a grabar.')
    warnings=[]
    if clipped>.005:
        warnings.append('Saturación estimada: reduzca la ganancia del micrófono y vuelva a grabar.')
    if rms<.02:
        warnings.append('Nivel bajo: conviene una toma más cercana y con menos ruido.')
    warnings.append('Presencia de voz y número de hablantes no verificados: escuche la muestra antes de usarla.')
    return {'duration_seconds':duration,'sample_rate':sr,'channels':info.channels,'format':info.format,
            'peak':peak,'rms':rms,'clipped_fraction':clipped,'speech_verified':None,'speaker_count':None,'warnings':warnings}, audio
