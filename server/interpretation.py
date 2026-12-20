"""Offline, non-neural processing of an existing authorized recording.

Pitch-synchronous overlap/add keeps the original speech as the source. Profile
settings are listening hypotheses, never ground truth about expressed emotion.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import io
import math
import sys
import threading

import numpy as np
import soundfile as sf

ROOT=Path(__file__).resolve().parents[1]
LOCATION=ROOT/'.engines/praat-local'
VERSION='phonation-1'
LOCK=threading.Lock()
MAX_SECONDS=45

@dataclass(frozen=True)
class Color:
    # Five contour anchors in semitones, F0 range, five timing multipliers,
    # spectral slope dB/octave and presence dB, aspiration ratio, tremor, accent.
    melody:tuple
    span:float
    rhythm:tuple
    tilt:float
    presence:float
    aspiration:float
    flutter:float
    accent:float

STYLES={
    'alegria':Color((.4,2.3,1,2.8,.25),1.18,(.96,.90,.95,.91,1.02),.85,1.4,.013,.05,.13),
    'tristeza':Color((-.4,-.7,-1.4,-1.1,-2.2),.76,(1.04,1.11,1.10,1.13,1.32),-1.15,-1.6,.075,.22,-.08),
    'sorpresa':Color((.7,3.7,.8,1.8,4.8),1.25,(1.08,.82,.91,.87,1.22),1.05,2.1,.035,.13,.24),
    'furia':Color((1.4,2.4,1.9,2.6,-.9),1.24,(.90,.85,.98,.89,1.06),1.45,3.4,.009,.14,.35),
    'miedo':Color((1.2,2.9,1.9,3.1,1.8),1.14,(.91,.92,1.12,.82,1.18),-.32,.8,.118,.92,.08),
    'calma':Color((-.3,-.45,-.1,-.45,-.95),.65,(1.08,1.05,1.06,1.07,1.16),-.72,-.75,.021,.015,-.13),
    'nostalgia':Color((-.7,.8,.55,-.25,-1.7),.87,(1.02,1.13,.98,1.18,1.27),-.58,-.9,.060,.19,-.02),
    'entusiasmo':Color((.85,2.6,1.35,3.6,1.75),1.28,(.91,.82,.87,.95,1.08),1.17,2.35,.018,.08,.27),
}

def _praat():
    if str(LOCATION) not in sys.path:sys.path.insert(0,str(LOCATION))
    import parselmouth
    if parselmouth.__version__!='0.4.7' or Path(parselmouth.__file__).resolve().parent!=LOCATION.resolve():
        raise RuntimeError('La instalación de Praat no coincide con el perfil de escucha.')
    from parselmouth.praat import call
    return parselmouth,call


def _voiced_locations(times):
    """Local position and phrase index. Never count surrounding silence as speech."""
    phase=np.zeros_like(times);phrase=np.zeros(len(times),dtype=int)
    for number,ix in enumerate(np.split(np.arange(len(times)),np.where(np.diff(times)>.205)[0]+1)):
        a,b=times[ix[0]],times[ix[-1]]
        phase[ix]=(times[ix]-a+.04)/(b-a+.08)
        phrase[ix]=number
    return phase,phrase


def _quality(x,sr,times,amount,color,seed):
    """Change voiced source quality while preserving fricatives and formant locations."""
    win=max(256,2*round(.016*sr));hop=win//4
    taper=np.sqrt(np.hanning(win+1)[:-1])
    freq=np.fft.rfftfreq(win,1/sr)
    slope=np.clip(np.log2(np.maximum(140.,freq)/700.),-1.6,2.8)
    presence=np.exp(-.5*((freq-2700)/1100)**2)
    equalizer=10**(amount*(color.tilt*slope+color.presence*presence)/20)
    high=(freq/(freq+1300))*np.exp(-np.square(freq/8100))
    padded=np.pad(x,(win,win))
    out=np.zeros_like(padded)
    rng=np.random.default_rng(seed)
    for j in range(0,len(padded)-win+1,hop):
        center=(j+win*.5-win)/sr
        pos=np.searchsorted(times,center)
        nearest=min(abs(times[min(pos,len(times)-1)]-center),abs(times[max(pos-1,0)]-center))
        voiced=float(np.clip((.047-nearest)/.032,0,1))
        signal=padded[j:j+win]*taper
        if voiced>0 and np.max(np.abs(signal))>.0005:
            spec=np.fft.rfft(signal)
            # Whispery air follows the source's own spectral envelope, with
            # independent stochastic phase, higher noise in weak phonation.
            smooth=np.sqrt(np.convolve(np.abs(spec)**2,np.ones(11)/11,'same'))
            noise=(rng.normal(size=len(freq))+1j*rng.normal(size=len(freq)))*smooth*high
            spec=spec*(1+voiced*(equalizer-1))+amount*voiced*color.aspiration*noise
            signal=np.fft.irfft(spec,n=win)
            tremor=math.sin(2*math.pi*5.6*center+.21*math.sin(11*center))
            level=np.sqrt(np.mean(signal**2))
            gain=1+voiced*amount*(color.flutter*.12*tremor+color.accent*np.tanh(7*(level-.125)))
            signal*=gain
        out[j:j+win]+=signal*taper*.5
    return out[win:win+len(x)]


def transform(samples,sr,style,intensity):
    if style not in STYLES or type(intensity) is not int or not 1<=intensity<=100:
        raise ValueError('Estilo o intensidad fuera de rango.')
    if samples.ndim!=1 or not 16000<=sr<=48000 or not .25<=len(samples)/sr<=MAX_SECONDS or not np.isfinite(samples).all():
        raise ValueError('Elige una grabación mono de 0,25 a 45 segundos.')
    pm,call=_praat()
    sound=pm.Sound(samples,sr)
    manip=call(sound,'To Manipulation',.01,55,420)
    src=call(manip,'Extract pitch tier')
    n=call(src,'Get number of points')
    if n<8:raise ValueError('No se encontró suficiente voz para interpretar este fragmento.')
    times=np.array([call(src,'Get time from index',i+1) for i in range(n)])
    hz=np.array([call(src,'Get value at index',i+1) for i in range(n)])
    phase,group=_voiced_locations(times)
    amount=intensity/100
    color=STYLES[style]
    anchor=np.linspace(0,1,5)
    melody=np.interp(phase,anchor,color.melody)
    center=np.median(hz)
    deviation=np.clip(12*np.log2(hz/center),-6,6)
    tremor=np.sin(2*np.pi*5.6*times+.2*np.sin(11*times))+.20*np.sin(2*np.pi*12.4*times)
    offset=amount*(melody+(color.span-1)*deviation+.67*color.flutter*tremor)
    newhz=np.clip(hz*2**(np.clip(offset,-4,5.5)/12),53,450)
    duration=len(samples)/sr
    tier=call('Create PitchTier','voice',0,duration)
    speed=call('Create DurationTier','timing',0,duration)
    call(speed,'Add point',0.,1.)
    rates=1+amount*(np.interp(phase,anchor,color.rhythm)-1)
    for i,(t,h,ratio) in enumerate(zip(times,newhz,rates)):
        if i>0 and group[i]!=group[i-1]:
            call(speed,'Add point',float(times[i-1]+.04),1.)
            call(speed,'Add point',float(t-.04),1.)
        if i==0 and t>.06:call(speed,'Add point',float(t-.04),1.)
        call(tier,'Add point',float(t),float(h))
        call(speed,'Add point',float(t),float(ratio))
    if duration-times[-1]>.06:call(speed,'Add point',float(times[-1]+.04),1.)
    call(speed,'Add point',duration,1.)
    call([tier,manip],'Replace pitch tier')
    call([speed,manip],'Replace duration tier')
    voice=call(manip,'Get resynthesis (overlap-add)').values[0].copy()
    if not (.7*len(samples)<len(voice)<1.4*len(samples)) or not np.isfinite(voice).all():
        raise ValueError('No se pudo conservar la duración de la frase.')
    # Map voicing into the output clock with the integral of the duration tier.
    boundaries=np.r_[0.,times,duration]
    factor=np.r_[1.,rates,1.]
    wide=np.diff(boundaries)>.205
    increments=np.diff(boundaries)*np.where(wide,1.,.5*(factor[:-1]+factor[1:]))
    mapped=np.cumsum(increments)[:-1]*(len(voice)/sr)/increments.sum()
    seed=int.from_bytes(hashlib.sha256(samples.tobytes()+style.encode()).digest()[:8],'big')
    out=_quality(voice,sr,mapped,amount,color,seed)
    old_rms=float(np.mean(samples**2)**.5)
    rms=float(np.mean(out**2)**.5)
    if not np.isfinite(out).all() or rms<.0005:raise ValueError('La versión local resultó inaudible.')
    out*=min(old_rms/rms,1.3)
    high=np.abs(out)>.82
    out[high]=np.sign(out[high])*(.82+.135*np.tanh((np.abs(out[high])-.82)/.135))
    return out


def process(path,style,intensity,bounds=None,fmt='wav'):
    if fmt not in ('wav','mp3'):raise ValueError('Usa WAV o MP3.')
    with sf.SoundFile(path) as audio:
        sr=audio.samplerate
        if audio.channels!=1 or not 16000<=sr<=48000 or not .25<=audio.frames/sr<=MAX_SECONDS:
            raise ValueError('Se necesita un clip mono de hasta 45 s.')
        x=audio.read(dtype='float64')
    start,count=bounds if bounds is not None else (0,len(x))
    if start<0 or count<1 or start+count>len(x):raise ValueError('Inventario de audio inválido.')
    y=transform(x[start:start+count],sr,style,intensity)
    if bounds is not None:
        # Preserve every sample outside the chosen fragment.
        fade=min(round(.012*sr),len(y)//4,count//4)
        f=np.linspace(0,1,fade)
        y[:fade]=y[:fade]*f+x[start:start+fade]*(1-f)
        y[-fade:]=y[-fade:]*(1-f)+x[start+count-fade:start+count]*f
        y=np.concatenate([x[:start],y,x[start+count:]])
    data=io.BytesIO()
    sf.write(data,y,sr,format=fmt.upper(),subtype='PCM_16' if fmt=='wav' else 'MPEG_LAYER_III')
    return data.getvalue()
