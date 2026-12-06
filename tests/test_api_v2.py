"""API policy tests in a disposable data directory. Fixtures are not human clones."""
import os,tempfile,io,uuid,json
from pathlib import Path
os.environ['AVS_DATA_DIR']=tempfile.mkdtemp(prefix='avs-v2-api-')
from fastapi.testclient import TestClient
from server import app as m
client=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})

def test_private_routes_require_auth():
 for route in ('voices','jobs','samples','budget','evaluation','pronunciations','events','playback-events'):
  assert TestClient(m.app,base_url='http://127.0.0.1:8765').get('/api/v1/'+route).status_code==401

def test_origins_and_cookie_policy():
 assert client.get('/api/v1/voices',headers={'Origin':'https://outside.invalid'}).status_code==403
 c=TestClient(m.app,base_url='http://127.0.0.1:8765');r=c.post('/api/v1/auth/session',json={'token':m.TOKEN});assert r.status_code==200
 assert 'httponly' in r.headers['set-cookie'].lower() and 'samesite=strict' in r.headers['set-cookie'].lower()
 assert c.patch('/api/v1/settings',json={'retention_days':30}).status_code==403

def test_invalid_inputs_no_inference():
 for payload in ([],None,{}, {'text':'Hola','settings':[]}):
  assert client.post('/api/v1/jobs',json=payload).status_code in (422,404)
 assert client.post('/api/v1/samples',files={'file':('corrupt.wav',b'RIFF0000WAVEbad','audio/wav')}).status_code==422
 assert client.post('/api/v1/voices',json={'consent':[]}).status_code==422
 assert client.post('/api/v1/auth/session',json={'token':'contraseña errónea'}).status_code==401
 assert not m.store.all('attempt')

def test_no_human_rating_without_hearing():
 m.store.put('job',{'id':'rating-fixture','created_at':m.now(),'status':'completed','voice_id':'v','voice_snapshot':{'origin':'preset'},'audio_path':'absent.wav'})
 assert client.post('/api/v1/evaluation',json={'job_id':'rating-fixture','listener_id':'fixture','heard_confirmed':False,'naturalness':5}).status_code==422
 result=client.get('/api/v1/evaluation').json();assert result['listener_count']==0 and result['means']['naturalness'] is None

def test_dictionary_protects_numbers_and_negation():
 for text in ('no','not','12','9.5'):
  assert client.put('/api/v1/pronunciations',json={'entries':[{'source':text,'target':'yes'}]}).status_code==422
 r=client.post('/api/v1/pronunciations/preview',json={'text':'ALFRED confirma a Sebastián.','entries':[{'source':'ALFRED','target':'Álfred'}]});assert r.status_code==200 and r.json()['spoken_text']=='Álfred confirma a Sebastián.'

def test_revoke_family_invalidates_siblings_cache_and_jobs():
 family=['root-fixture','child-fixture','grandchild-fixture']
 for sid in family:
  file=m.DATA/'samples'/f'{sid}.wav';file.write_bytes(b'fixture-only-not-audio');(m.DATA/'originals'/f'{sid}.bin').write_bytes(b'fixture')
  m.store.put('sample',{'id':sid,'root_sample_id':family[0],'sample_path':str(file)})
 for i,sid in enumerate(family):
  v={'id':'fixture-voice-'+str(i),'origin':'reference_clone','status':'preparing','sample_id':sid,'engine_id':'qwen','name':'Policy fixture, never synthesized','archived':False};m.store.put('voice',v)
  j={'id':'fixture-job-'+str(i),'voice_id':v['id'],'status':'queued','iteration':'V2','created_at':m.now()};m.store.put('job',j)
  m.store.put('attempt',{'id':j['id'],'iteration':'V2','status':'queued'})
  m.store.put('cache',{'id':'fixture-cache-'+str(i),'voice_id':v['id'],'job_id':j['id']})
 assert client.delete('/api/v1/samples/root-fixture').status_code==409
 r=client.post('/api/v1/voices/fixture-voice-1/revoke');assert r.status_code==200
 assert len(r.json()['affected_voice_ids'])==3
 assert all(m.store.get('voice','fixture-voice-'+str(i))['status']=='revoked' for i in range(3))
 assert all(m.store.get('job','fixture-job-'+str(i))['status']=='cancelled' for i in range(3))
 assert all(m.store.get('attempt','fixture-job-'+str(i))['status']=='cancelled' for i in range(3))
 assert not m.store.all('cache')
 assert all(not m.store.get('sample',s) and not (m.DATA/'samples'/f'{s}.wav').exists() for s in family)
 assert client.get('/api/v1/jobs/fixture-job-1/chunks').status_code==410
 assert client.post('/api/v1/jobs',json={'text':'Nueva frase','voice_id':'fixture-voice-1'}).status_code==409

def test_delete_voice_retains_authorization_tombstone():
 assert client.delete('/api/v1/voices/fixture-voice-1').status_code==200
 v=m.store.get('voice','fixture-voice-1');assert v['revoked'] and v['deleted']

def test_contract_health_separates_load_generation():
 required=('capabilities','listVoices','createVoice','getVoiceStatus','synthesize','stream','cancel','deleteVoice','health')
 assert all(callable(getattr(m.registry,name,None)) for name in required)
 health=m.registry.health();assert all(not e['process_alive'] and not e['model_loaded'] and e['can_generate'] is None for e in health)
 from server.engines.registry import EngineError
 import pytest
 with pytest.raises(EngineError,match='frase'):m.registry.stream()
 assert m.registry.capabilities()[0]['streaming_kind']=='sentence_generation'

def test_retention_removes_originals_chunks_cache_and_updates_preview():
 ident='expired-fixture';voice={'id':'expired-voice','status':'available','origin':'preset','preview_job_id':ident};m.store.put('voice',voice)
 files=[m.DATA/'audio'/(ident+suffix) for suffix in ('.wav','.original.wav','.chunk-0000.wav')]
 for p in files:p.write_bytes(b'non-biometric fixture')
 m.store.put('job',{'id':ident,'voice_id':voice['id'],'status':'completed','created_at':'2000-01-01T00:00:00+00:00','audio_path':str(files[0])})
 m.store.put('cache',{'id':'expired-cache','job_id':ident,'voice_id':voice['id']})
 for sid in ('expired-root','expired-child'):
  file=m.DATA/'samples'/f'{sid}.wav';file.write_bytes(b'fixture');original=m.DATA/'originals'/f'{sid}.bin';original.write_bytes(b'original')
  m.store.put('sample',{'id':sid,'root_sample_id':'expired-root','sample_path':str(file),'created_at':'2000-01-01T00:00:00+00:00'})
 r=client.post('/api/v1/retention/run');assert r.status_code==200
 assert not any(p.exists() for p in files) and m.store.get('cache','expired-cache') is None
 assert m.store.get('voice',voice['id'])['preview_job_id'] is None
 assert not m.store.get('sample','expired-root') and not m.store.get('sample','expired-child')
