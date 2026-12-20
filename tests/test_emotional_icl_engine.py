"""Conditioning, accounting and cache contract tests; no model or DLL is loaded."""
import ctypes as c
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from server.engines.qwen_cpp import (
    FP, TTS, MAX_REFERENCE_CACHE, QwenCpp, reference_for_segment, sampling_variation,
)


def request_fixture(tmp_path, engine='qwen_cpp'):
    texts=['Me alegra verte. ', 'Aqui seguimos. ', 'Terminamos.']
    parts=[];position=0
    for seq,text in enumerate(texts):
        parts.append(dict(seq=seq,start=position,end=position+len(text),text=text,
                          text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                          style='entusiasmo' if seq==0 else 'neutral',pause_after_ms=0))
        position+=len(text)
    base=dict(id='base',reference_mode='speaker_embedding_only',sample_path=str(tmp_path/'base.wav'),transcript='')
    refs={str(i):dict(id=f'ref-{i}',parent_voice_id='base',style=parts[i]['style'],
                     sample_path=str(tmp_path/f'ref-{i}.wav'),transcript=f'Referencia {i}.',reference_mode='icl') for i in (0,1)}
    return dict(text=''.join(texts),engine_id=engine,voice=base,model_path='fixture.gguf',
                output=str(tmp_path/'output.wav'),settings={'_speech_plan':{'segments':parts},
                '_style_references':refs,'pause_seconds':.25})


def native_fixture(events):
    engine=QwenCpp.__new__(QwenCpp)
    engine.handle=None;engine.talker=Path('fixture.gguf');engine.codec=Path('codec.gguf')
    engine.use_fa=True;engine.eos_steps=[]
    def reference(voice):
        index={'ref-0':10,'ref-1':20,'base':30}[voice['id']]
        return np.full(1024,index,dtype=np.float32),np.full(16,index,dtype=np.int32),1,'fixture',0
    engine.reference=reference
    class Native:
        def qt_tts_default_params(self,p):
            params=c.cast(p,c.POINTER(TTS)).contents
            params.abi_version=6;params.temperature=.9
        def qt_audio_free(self,p):pass
        def qt_version(self):return b'fixture-no-model'
        def qt_synthesize(self,handle,p,audio):
            params=c.cast(p,c.POINTER(TTS)).contents
            events.append(dict(kind='generate',text=params.text.decode(),speaker=params.ref_spk_emb[0],
                               code=params.ref_codes[0] if params.ref_codes else None,
                               transcript=params.ref_text,frames=params.ref_T,
                               instruct=params.instruct,temperature=params.temperature))
            engine.eos_steps.append(10)
            samples=np.full(100,.01,dtype=np.float32)
            callback=c.CFUNCTYPE(c.c_bool,FP,c.c_int,c.c_void_p)(params.on_chunk)
            assert callback(samples.ctypes.data_as(FP),len(samples),None)
            return 0
    engine.lib=Native()
    return engine


@pytest.mark.parametrize('variation',[None,.45])
def test_native_icl_switches_emotional_and_neutral_references_without_leak(tmp_path,variation):
    request=request_fixture(tmp_path);events=[];engine=native_fixture(events)
    if variation is not None:request['settings']['variation']=variation
    request['_authorize_execution']=lambda item:events.append({'kind':'authorize',**item})
    result=engine.synthesize(request,lambda event:None)
    calls=[event for event in events if event['kind']=='generate']
    assert [event['kind'] for event in events]==['authorize','generate']*3
    assert [call['text'] for call in calls]==[s['text'] for s in request['settings']['_speech_plan']['segments']]
    assert [call['speaker'] for call in calls]==[10,20,30]
    assert [call['code'] for call in calls]==[10,20,None]
    assert [call['transcript'] for call in calls]==[b'Referencia 0.',b'Referencia 1.',None]
    assert [call['frames'] for call in calls]==[1,1,0]
    assert all(call['instruct'] is None for call in calls)
    assert all(call['temperature']==pytest.approx(.9 if variation is None else variation) for call in calls)
    assert [s['conditioning']['reference_id'] for s in result['segments']]==['ref-0','ref-1','base']
    assert [chunk['frames'] for chunk in result['chunks'] if chunk['kind']=='pause']==[6000,6000]
    assert result['completion']['linguistic_content_verified'] is None


def test_native_explicit_pause_overrides_global_pause(tmp_path):
    request=request_fixture(tmp_path)
    request['settings']['_speech_plan']['segments'][0]['pause_after_ms']=100
    result=native_fixture([]).synthesize(request,lambda event:None)
    assert [chunk['frames'] for chunk in result['chunks'] if chunk['kind']=='pause']==[2400,6000]


@pytest.mark.parametrize('change',['missing','wrong_parent','wrong_style','empty_transcript','embedding_only'])
def test_bad_reference_rejected_before_any_native_execution(tmp_path,change):
    request=request_fixture(tmp_path);events=[]
    reference=request['settings']['_style_references']['0']
    if change=='missing':request['settings']['_style_references'].pop('0')
    elif change=='wrong_parent':reference['parent_voice_id']='other-voice'
    elif change=='wrong_style':reference['style']='tristeza'
    elif change=='empty_transcript':reference['transcript']=' '
    else:reference['reference_mode']='speaker_embedding_only'
    with pytest.raises(ValueError):native_fixture(events).synthesize(request,lambda event:None)
    assert events==[]


def test_accounting_failure_still_blocks_native_synthesis(tmp_path):
    request=request_fixture(tmp_path);events=[]
    def deny(item):raise RuntimeError('No execution budget')
    request['_authorize_execution']=deny
    with pytest.raises(RuntimeError,match='No execution budget'):
        native_fixture(events).synthesize(request,lambda event:None)
    assert events==[]


def test_native_reference_cache_is_lru_bounded_without_extracting_features(tmp_path):
    engine=QwenCpp.__new__(QwenCpp);engine.references={};engine.cache_model_key='fixture-model'
    samples=tmp_path/'samples';samples.mkdir()
    cache=tmp_path/'voice-features';cache.mkdir()
    voices=[]
    for i in range(MAX_REFERENCE_CACHE+1):
        path=samples/f'{i}.wav';path.write_bytes(f'fixture {i}'.encode())
        voice={'id':str(i),'sample_path':str(path)};voices.append(voice)
        key=hashlib.sha256((voice['id']+hashlib.sha256(path.read_bytes()).hexdigest()+engine.cache_model_key).encode()).hexdigest()
        prefix=hashlib.sha256(voice['id'].encode()).hexdigest()
        np.savez(cache/f'{prefix}.{key}.npz',speaker=np.zeros(1024,dtype=np.float32),codes=np.zeros(16,dtype=np.int32),frames=1)
    for voice in voices[:-1]:assert engine.reference(voice)[3]=='disk'
    assert engine.reference(voices[0])[3]=='memory'
    engine.reference(voices[-1])
    assert len(engine.references)==MAX_REFERENCE_CACHE
    assert engine.reference(voices[0])[3]=='memory'
    assert engine.reference(voices[1])[3]=='disk'
    assert len(engine.references)==MAX_REFERENCE_CACHE


@pytest.mark.parametrize('value',[True,None,'0.5',float('nan'),float('inf'),0,.09,1.01])
def test_invalid_variation_rejected(value):
    with pytest.raises(ValueError):sampling_variation({'variation':value})


def test_python_qwen_passes_selected_prompts_and_counts_each_generation(tmp_path,monkeypatch):
    from server.engines import worker
    request=request_fixture(tmp_path,'qwen');request['settings']['variation']=.4
    for reference in [request['voice'],*request['settings']['_style_references'].values()]:
        Path(reference['sample_path']).write_bytes(b'fixture, not actual audio')
    events=[];worker.prompts.clear()
    class Model:
        def create_voice_clone_prompt(self,**kwargs):return kwargs
        def generate_voice_clone(self,**kwargs):
            events.append({'kind':'generate',**kwargs});return [np.full(100,.01)],24000
    monkeypatch.setattr(worker,'load',lambda request:(Model(),False,0))
    monkeypatch.setattr(worker,'wire',lambda item:events.append({'kind':'authorize',**item}) if item.get('event')=='engine_execution' else None)
    monkeypatch.setattr(worker.sys,'stdin',io.StringIO(''.join(json.dumps({'event':'execution_ack','segment_id':i,'allowed':True})+'\n' for i in range(3))))
    result=worker.run(request)
    calls=[event for event in events if event['kind']=='generate']
    assert [event['kind'] for event in events]==['authorize','generate']*3
    assert [Path(call['voice_clone_prompt']['ref_audio']).stem for call in calls]==['ref-0','ref-1','base']
    assert [call['voice_clone_prompt']['x_vector_only_mode'] for call in calls]==[False,False,True]
    assert all(call['temperature']==.4 for call in calls)
    assert [chunk['frames'] for chunk in result['chunks'] if chunk['kind']=='pause']==[6000,6000]
    worker.prompts.clear()


def test_python_prompt_cache_is_lru_bounded_and_refreshes_transcript(tmp_path):
    from server.engines import worker
    worker.prompts.clear();calls=[]
    class Model:
        def create_voice_clone_prompt(self,**kwargs):calls.append(kwargs);return kwargs
    model=Model();path=tmp_path/'reference.wav';path.write_bytes(b'fixture')
    voices=[dict(id=str(i),sample_path=str(path),transcript='Uno.',reference_mode='icl') for i in range(MAX_REFERENCE_CACHE+1)]
    for voice in voices[:-1]:worker.clone_prompt(model,voice)
    worker.clone_prompt(model,voices[0]);worker.clone_prompt(model,voices[-1]);worker.clone_prompt(model,voices[0])
    assert len(calls)==MAX_REFERENCE_CACHE+1 and len(worker.prompts)==MAX_REFERENCE_CACHE
    worker.clone_prompt(model,voices[1]);assert len(calls)==MAX_REFERENCE_CACHE+2
    worker.clone_prompt(model,{**voices[1],'transcript':'Dos.'})
    assert calls[-1]['ref_text']=='Dos.' and len(worker.prompts)==MAX_REFERENCE_CACHE
    worker.prompts.clear()


@pytest.mark.parametrize('variation',[None,.3])
def test_piper_variation_reaches_synthesis_config(tmp_path,monkeypatch,variation):
    from server.engines import worker
    request=request_fixture(tmp_path,'piper');request['settings']['_style_references']={}
    for segment in request['settings']['_speech_plan']['segments']:segment['style']='neutral'
    if variation is not None:request['settings']['variation']=variation
    configs=[]
    class Session:
        def get_session_options(self):return SimpleNamespace(intra_op_num_threads=2)
    class Model:
        config=SimpleNamespace(sample_rate=24000)
        session=Session()
        def synthesize(self,text,syn_config):
            configs.append(syn_config);yield SimpleNamespace(sample_rate=24000,audio_int16_bytes=b'\0\0'*100)
    monkeypatch.setattr(worker,'load',lambda request:(Model(),False,0))
    monkeypatch.setattr(worker,'wire',lambda item:None)
    worker.run(request)
    assert len(configs)==3 and all(config.noise_scale==variation for config in configs)


@pytest.mark.parametrize('engine_id',['qwen','qwen_cpp'])
@pytest.mark.parametrize('transcript,mode',[('','speaker_embedding_only'),('  ','speaker_embedding_only'),('Solo esta toma.','icl')])
def test_clone_creation_selects_metadata_without_starting_worker(tmp_path,engine_id,transcript,mode):
    from server.engines.registry import EngineRegistry
    registry=EngineRegistry.__new__(EngineRegistry)
    registry.model_dir=tmp_path;registry.qwen_path=str(tmp_path/'fixture-base')
    registry.capabilities=lambda:[{'id':engine_id,'available':True}]
    def forbidden(*args,**kwargs):raise AssertionError('Metadata creation must not launch inference')
    registry._spawn=forbidden;registry.synthesize=forbidden
    native=tmp_path/'qwentts-cpp';native.mkdir()
    (native/'qwen-talker-0.6b-base-Q4_K_M.gguf').write_bytes(b'metadata fixture, not model weights')
    # The nonexistent sample proves this phase neither reads nor encodes audio.
    sample=tmp_path/'unread-reference.wav'
    result=registry.create_voice(engine_id,{'id':'fixture-clone'},sample,transcript)
    assert result['reference_mode']==mode and result['transcript']==transcript
    assert result['sample_path']==str(sample) and result['status']=='preparing'
    assert result['verification']=='awaiting_novel_phrase' and not sample.exists()
