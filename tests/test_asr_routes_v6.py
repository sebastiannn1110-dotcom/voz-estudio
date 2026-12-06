"""ASR auth, body validation and pre-cancel transport; disposable DB, no model."""
import os,tempfile
import pytest
os.environ['AVS_DATA_DIR']=tempfile.mkdtemp(prefix='avs-v6-routes-')
from fastapi.testclient import TestClient
from server import app as m
from server.store import Store
client=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})

@pytest.fixture
def asr_store(tmp_path,monkeypatch):
    store=Store(tmp_path/'routes.sqlite3');monkeypatch.setattr(m.local_asr,'store',store)
    yield store
    store.close()

def test_asr_auth_and_validation(asr_store):
    anonymous=TestClient(m.app,base_url='http://127.0.0.1:8765')
    for path in ('status','review','cancel-request'):
        result=anonymous.get('/api/v1/asr/'+path) if path=='status' else anonymous.post('/api/v1/asr/'+path,json={})
        assert result.status_code==401
    assert client.get('/api/v1/asr/status').json()['local_only']
    for body in ({},[],{'request_id':'x','audio_base64':'not audio','mime':'audio/wav','capture':{}}):
        assert client.post('/api/v1/asr',json=body).status_code in (409,422)
    assert client.post('/api/v1/asr/cancel-request',json={'request_id':'../bad'}).status_code==422
    assert not asr_store.all('attempt')

def test_pre_cancelled_request_routes_without_inference(asr_store):
    import base64,io,wave
    data=io.BytesIO()
    with wave.open(data,'wb') as w:w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(b'\0\x10'*16000)
    rid='route-cancel-fixture';assert client.post('/api/v1/asr/cancel-request',json={'request_id':rid}).status_code==200
    body={'request_id':rid,'audio_base64':base64.b64encode(data.getvalue()).decode(),'mime':'audio/wav','capture':{'id':rid,'source':'file'}}
    r=client.post('/api/v1/asr',json=body);assert r.status_code==200 and r.json()['status']=='cancelled'
    assert client.post('/api/v1/asr',json=body).json()==r.json()
    assert client.post('/api/v1/asr/review',json={'asr_request_id':rid,'turn_id':'turn','submitted_text':'No debe enviarse','mode':'chat'}).status_code==422
    assert len(asr_store.all('attempt'))==1 and not asr_store.all('attempt')[0]['inference_started']
