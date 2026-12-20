"""Read-only admission and terminal resource causes, no engines or private data."""
import os,tempfile
os.environ['AVS_DATA_DIR']=tempfile.mkdtemp(prefix='avs-readiness-fixture-')
from fastapi.testclient import TestClient
from server import app as m
from server.engines.registry import EngineRegistry

def test_readiness_is_authenticated_and_never_reserves_attempt(monkeypatch):
 voice={'id':'readiness-fixture','engine_id':'qwen_cpp','status':'available','archived':False}
 m.store.put('voice',voice)
 expected={'ready':False,'decision':'WAIT','available_ram_bytes':2016100352,'required_ram_bytes':3067539328,'message':'Insufficient fixture memory'}
 monkeypatch.setattr(m.registry,'voice_readiness',lambda _:expected)
 anon=TestClient(m.app,base_url='http://127.0.0.1:8765')
 assert anon.get('/api/v1/voices/readiness-fixture/readiness').status_code==401
 c=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})
 before=m.store.all('attempt')
 response=c.get('/api/v1/voices/readiness-fixture/readiness')
 assert response.status_code==200 and response.json()==expected
 assert m.store.all('attempt')==before and not m.store.all('job')

def test_revoked_voice_does_not_receive_readiness(monkeypatch):
 m.store.put('voice',{'id':'revoked-readiness','engine_id':'qwen_cpp','status':'revoked'})
 monkeypatch.setattr(m.registry,'voice_readiness',lambda _:(_ for _ in ()).throw(AssertionError('Must not reach admission')))
 c=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})
 assert c.get('/api/v1/voices/revoked-readiness/readiness').status_code==409

def test_cpp_worker_rejects_before_spawning_when_admission_waits(monkeypatch,tmp_path):
 from server.engines.registry import EngineError
 import threading,pytest
 r=EngineRegistry(tmp_path)
 monkeypatch.setattr(r,'capabilities',lambda:[{'id':'qwen_cpp','available':True}])
 monkeypatch.setattr(r,'cpp_admission',lambda _:{'decision':'WAIT','reasons':['fixture physical pressure']})
 monkeypatch.setattr(r,'_spawn',lambda _:(_ for _ in ()).throw(AssertionError('Must not spawn')))
 with pytest.raises(EngineError) as error:r.synthesize('qwen_cpp',{},'Fixture.',tmp_path/'unused.wav',{},threading.Event())
 assert error.value.code=='resource_admission'
 assert not (tmp_path/'unused.wav').exists()
