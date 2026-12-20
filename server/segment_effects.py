"""Opt-in rendering of sentence labels with the selected speaker, before assembly."""
import hashlib
import json
from server.speech_plan import SpeechPlanError

def add_effects(plan,voice,settings):
    from server.interpretation import STYLES,VERSION,_praat
    if voice.get('engine_id') not in ('piper','qwen_cpp') or settings.get('delivery_mode','complete')!='complete':
        raise SpeechPlanError('unsupported_processing','Los efectos locales requieren archivo completo y una voz Piper o Qwen GGUF.')
    if not settings.get('interpret_quoted_emotions'):
        raise SpeechPlanError('unsupported_processing','Activa las etiquetas de emoción para usar los efectos.')
    effects={}
    for sentence in plan['sentences']:
        style=sentence['requested_style']
        if sentence['acoustic_method']=='style_reference' or style=='neutral' and not sentence.get('requested_intensity'):continue
        style='entusiasmo' if style=='emocion' else style
        if style not in STYLES:
            raise SpeechPlanError('unsupported_style',f'El estilo {style} necesita una referencia. Elige otro efecto o registra tu interpretación.')
        effects[sentence['seq']]=dict(style=style,intensity=sentence.get('requested_intensity') or 75,version=VERSION)
        sentence['acoustic_method']='local_effect'
        sentence['local_effect']=effects[sentence['seq']]
    if not effects:
        raise SpeechPlanError('no_effects','No hay etiquetas que necesiten un efecto. Usa Generar voz.')
    try:_praat()
    except (OSError,ImportError,RuntimeError) as exc:
        raise SpeechPlanError('missing_processor','El procesador de voz local no está disponible.') from exc
    for segment in plan['segments']:
        fx=effects.get(segment['sentence_seq'])
        if fx:
            segment.update(local_effect=fx,acoustic_method='local_effect')
    plan['warnings']=[w for w in plan['warnings'] if not w.startswith('Eligió lectura neutra')]
    plan['warnings'].append('Se aplicarán efectos acústicos en las oraciones sin referencia. La interpretación requiere escucha.')
    plan['settings']['emotion_fallback']='effects'
    plan['versions']['effects']=VERSION
    plan['plan_sha256']=hashlib.sha256((plan['plan_sha256']+json.dumps(effects,sort_keys=True)).encode()).hexdigest()

def apply_effect(pcm,sr,segment):
    if not segment.get('local_effect'):return pcm
    import numpy as np
    import psutil
    from server.interpretation import transform,VERSION
    spec=segment['local_effect']
    if psutil.virtual_memory().available<704*2**20:
        raise RuntimeError('Memoria insuficiente para el efecto de voz.')
    if spec['version']!=VERSION:raise ValueError('El procesador ha cambiado. Revisa la vista previa.')
    samples=np.frombuffer(pcm,dtype='<i2').astype(np.float64)/32768.
    audio=transform(samples,sr,spec['style'],spec['intensity'])
    return np.clip(np.rint(audio*32768),-32768,32767).astype('<i2').tobytes()
