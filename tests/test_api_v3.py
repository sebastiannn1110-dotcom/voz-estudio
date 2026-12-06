"""V3 policy regressions; no synthesis and no human data."""
import hashlib
from server import app as m
from server import v2_features
from fastapi.testclient import TestClient
client=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})

def test_independent_v3_budget_never_reuses_v2(monkeypatch):
 monkeypatch.setattr(m,'ITERATION','V3');monkeypatch.setattr(m,'DEVELOPMENT_LIMIT',200)
 monkeypatch.setattr(v2_features,'ITERATION','V3');monkeypatch.setattr(v2_features,'DEVELOPMENT_LIMIT',200)
 for i in range(40):m.store.put('attempt',{'id':'old-budget-fixture-'+str(i),'iteration':'V2','status':'completed'})
 voice={'id':'budget-v3-voice','name':'non-audio fixture','origin':'preset','engine_id':'piper','status':'available','archived':False,'version':'1','languages':['es']};m.store.put('voice',voice)
 for i in range(199):m.store.put('attempt',{'id':'new-budget-fixture-'+str(i),'iteration':'V3','status':'failed'})
 response=client.post('/api/v1/jobs',json={'voice_id':voice['id'],'text':'Solicitud de prueba sin trabajador activo.'});assert response.status_code==202
 job=response.json();assert m.store.get('attempt',job['id'])['iteration']=='V3'
 assert client.get('/api/v1/budget').json()['development_remaining']==0
 assert client.post('/api/v1/jobs',json={'voice_id':voice['id'],'text':'Debe bloquear el intento siguiente.'}).status_code==429
 for a in list(m.store.all('attempt')):
  if a['id'].startswith(('old-budget-fixture-','new-budget-fixture-')) or a['id']==job['id']:m.store.remove('attempt',a['id'])
 m.store.remove('job',job['id']);m.store.remove('voice',voice['id'])

def test_premium_requires_evidence_and_fast_never_switches_identity():
 voice={'id':'quality-v3-voice','name':'non-audio fixture','origin':'reference_clone','engine_id':'qwen_cpp','status':'preparing','archived':False,'version':'1','languages':['es']};m.store.put('voice',voice)
 assert client.post('/api/v1/jobs',json={'voice_id':voice['id'],'text':'Prueba.','settings':{'profile':'premium'}}).status_code==409
 assert client.post('/api/v1/jobs',json={'voice_id':voice['id'],'text':'Prueba.','settings':{'profile':'fast'}}).status_code==422
 m.store.remove('voice',voice['id'])

def test_reference_feature_erasure_is_scoped():
 folder=m.DATA/'voice-features';folder.mkdir(exist_ok=True);key=hashlib.sha256(b'revoke-v3').hexdigest();own=folder/(key+'.fixture.npz');other=folder/'other.fixture.npz';own.write_bytes(b'not-biometric');other.write_bytes(b'other-fixture')
 m.registry.delete_voice({'id':'revoke-v3'});assert not own.exists() and other.exists();other.unlink()
