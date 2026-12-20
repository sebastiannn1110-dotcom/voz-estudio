"""Verify runtime eligibility and memory estimates without creating any models."""
import hashlib
import threading
import pytest
from server.engines import compact
from server.engines import registry as engine

@pytest.fixture()
def profile(tmp_path,monkeypatch):
    path=tmp_path/'qwentts-cpp'
    path.mkdir()
    for name in (compact.MODEL,'qwen-tokenizer-12hz-Q8_0.gguf'):
        (path/name).write_bytes(b'weights fixture')
    dll=tmp_path/'fixture.bin';dll.write_bytes(b'compact')
    monkeypatch.setattr(compact,'DLL',dll)
    monkeypatch.setattr(compact,'DLL_SHA256',hashlib.sha256(b'compact').hexdigest())
    for key in ('AVS_CPP_DEVICE','AVS_CPP_BUILD','AVS_CPP_MAX_NEW_TOKENS'):
        monkeypatch.delenv(key,raising=False)
    monkeypatch.setenv('AVS_MODEL_DIR',str(tmp_path))
    registry=engine.EngineRegistry(tmp_path)
    # This fixture exercises admission and binary verification without installed runtimes.
    monkeypatch.setattr(registry,'capabilities',lambda:[dict(id='qwen_cpp',available=True)])
    voice=dict(engine_id='qwen_cpp',model=compact.MODEL,reference_mode='speaker_embedding_only')
    plan=dict(versions={'normalizer':'tts-es-4'},segments=[dict(style='neutral',text='Una frase corta.')],compact_cpu=True)
    return registry,voice,plan

def test_eligibility_and_hashes(profile,monkeypatch):
    _,v,p=profile
    assert compact.eligible(v,p)
    for key,value in [('engine_id','qwen'),('model','Q8'),('reference_mode','icl')]:
        assert not compact.eligible({**v,key:value},p)
    assert not compact.eligible(v,{**p,'style_reference_ids':{'0':'sample'}})
    assert not compact.eligible(v,{**p,'versions':{'normalizer':'tts-es-2'}})
    for edit in [dict(style='calma'),dict(intensity=70),dict(text='ü'*71),dict(text='a '*23)]:
        assert not compact.eligible(v,{**p,'segments':[{**p['segments'][0],**edit}]})
    with monkeypatch.context() as env:
        env.setenv('AVS_CPP_DEVICE','Vulkan')
        assert not compact.eligible(v,p)
    compact.DLL.write_bytes(b'other build')
    assert not compact.eligible(v,p)

def test_short_profile_preserves_reserve_and_commit_checks(profile,monkeypatch):
    r,v,p=profile
    mib=2**20
    obs=dict(ram_total_bytes=14*1024*mib,ram_available_bytes=1650*mib,
             commit_available_bytes=16*1024*mib,commit_limit_bytes=32*1024*mib)
    monkeypatch.setattr(engine,'snapshot',lambda:obs)
    path=r.model_dir/'qwentts-cpp'/v['model']
    standard=r.cpp_admission(path)
    small=r.cpp_admission(path,True)
    assert standard['decision']=='WAIT' and small['decision']=='ADMIT'
    assert standard['required_available_ram_bytes']-small['required_available_ram_bytes']==672*mib
    assert standard['ram_reserve_bytes']==small['ram_reserve_bytes']==512*mib
    assert not r.voice_readiness(v)['ready']
    assert r.voice_readiness({**v,'_studio_compact':True})['ready']
    obs['commit_available_bytes']=5*mib
    assert r.cpp_admission(path,True)['decision']=='WAIT'
    obs['commit_available_bytes']=16*1024*mib
    obs['ram_available_bytes']=500*mib
    assert r.cpp_admission(path,True)['decision']=='WAIT'
    monkeypatch.setattr(r,'_spawn',lambda *a:pytest.fail('No worker may start'))
    with pytest.raises(engine.EngineError) as err:
        r.synthesize('qwen_cpp',v,'',None,dict(_speech_plan=p),threading.Event())
    assert err.value.code=='resource_admission'

def test_changed_dll_prevents_dispatch(profile,monkeypatch):
    r,v,p=profile
    compact.DLL.write_bytes(b'changed')
    monkeypatch.setattr(r,'_spawn',lambda *a:pytest.fail('No worker may start'))
    with pytest.raises(engine.EngineError) as err:
        r.synthesize('qwen_cpp',v,'',None,dict(_speech_plan=p),threading.Event())
    assert err.value.code=='compact_unavailable'
