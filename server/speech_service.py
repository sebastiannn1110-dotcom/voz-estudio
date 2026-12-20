"""Shared reading policy and cache identity for Studio and Electron callers."""
import hashlib,json,os
from importlib.metadata import version,PackageNotFoundError
from pathlib import Path
from server.speech_plan import prepare_speech,validate_reading_settings,DEFAULTS,READING_KEYS
from server.studio_references import by_voice,reference_map,bind_references
from server.engines import compact

_digests={}
def file_identity(path):
    p=Path(path)
    if not p.is_file():return {'present':False,'name':p.name}
    stat=p.stat();key=(str(p),stat.st_mtime_ns,stat.st_size)
    if key not in _digests:
        h=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
        _digests[key]=h.hexdigest()
    return {'name':p.name,'sha256':_digests[key]}

def policy(store,studio=False):
    item=store.get('speech-settings','studio') if studio else None
    return {**DEFAULTS,**(item or store.get('speech-settings','local') or {}).get('settings',{})}

def plan_for(store,text,voice,settings,*,preview=False):
    dictionary=store.get('dictionary','local') or {'entries':[],'version':0}
    studio='interpret_quoted_emotions' in settings
    merged={**policy(store,studio),**settings}
    if settings.get('language','es').startswith('en') and 'locale' not in settings:merged['locale']='en-US'
    rows=by_voice(store,voice) if studio else []
    effects=studio and settings.get('emotion_fallback')=='effects'
    reading={**merged,'emotion_fallback':'neutral'} if effects else merged
    plan=prepare_speech(text,reading,settings.get('pronunciations',dictionary['entries']),dictionary['version'],voice['engine_id'],voice,preview=preview,style_references=reference_map(rows))
    if rows:bind_references(plan,rows)
    if effects:
        from server.segment_effects import add_effects
        add_effects(plan,voice,merged)
    if studio and voice.get('engine_id')=='qwen_cpp':
        from server.engines.compact_references import annotate_plan
        annotate_plan(plan,voice,rows)
        plan['compact_cpu']=compact.eligible(voice,plan)
    return plan,merged

def cache_identity(root,registry,voice,plan,settings):
    engine=voice['engine_id'];model=voice.get('model','es_MX-ald-medium')
    files=[root/'server/engines/worker.py',root/'server/engines/fidelity.py',root/'server/engines/qwen_cpp.py',root/'server/audio_processing.py',root/'server/speech_plan.py',root/'server/reading_context.py',root/'server/speech_revision.py']
    if 'sentences' in plan:
        files.append(root/'server/quoted_emotions.py')
    if plan.get('versions',{}).get('effects'):files.extend([root/'server/segment_effects.py',root/'server/interpretation.py'])
    if plan.get('compact_cpu'):
        files.extend([root/'server/engines/compact.py',compact.DLL])
        if compact.rows_available(registry.model_dir/'qwentts-cpp'/model):files.append(compact.ROWS_DLL)
        if plan.get('compact_icl'):files.append(root/'server/engines/compact_references.py')
    if engine=='piper':files += [registry.model_dir/(model+'.onnx'),registry.model_dir/(model+'.onnx.json')]
    elif engine=='qwen_cpp':files += [registry.model_dir/'qwentts-cpp'/model,registry.model_dir/'qwentts-cpp/qwen-tokenizer-12hz-Q8_0.gguf',root/'.engines'/os.getenv('AVS_CPP_BUILD','qwentts-cpp-cpu')/'libqwen.dll']
    else:files += [Path(registry.qwen_path)/'model.safetensors',Path(registry.qwen_path)/'config.json']
    dependencies={}
    for package in ('piper-tts','onnxruntime','numpy') if engine=='piper' else ():
        try:dependencies[package]=version(package)
        except PackageNotFoundError:dependencies[package]=None
    body=dict(spoken_text=plan['spoken_text'],plan_sha256=plan['plan_sha256'],voice_id=voice['id'],voice_version=voice['version'],
              speaker_id=voice.get('speaker_id'),reference=file_identity(voice['sample_path']) if voice.get('sample_path') else None,
              transcript_sha256=hashlib.sha256(voice.get('transcript','').encode()).hexdigest(),reference_mode=voice.get('reference_mode'),
              engine=engine,files=[file_identity(p) for p in files],settings=settings,
              runtime={k:os.getenv(k) for k in ('AVS_PIPER_CPU_THREADS','AVS_CPP_BUILD','AVS_CPP_DEVICE','AVS_CPP_MAX_NEW_TOKENS','AVS_CPP_FLASH_ATTN')},
              format='wav-mono-pcm16',postprocessing='peak-rms-normalization-v1' if settings.get('normalize') else 'none',seed=42 if engine=='qwen_cpp' else None,dependencies=dependencies)
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
