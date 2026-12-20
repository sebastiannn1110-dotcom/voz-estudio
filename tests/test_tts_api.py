"""Run this file independently: all persistent state lives in a disposable fixture."""
import os,tempfile,queue,threading,time
os.environ['AVS_DATA_DIR']=tempfile.mkdtemp(prefix='tts-api-fixture-')
os.environ['AVS_ITERATION']='V3'
from fastapi.testclient import TestClient
import pytest
from server import app as m
from server.engines.fidelity import PcmAssembly
client=TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN})

@pytest.fixture(autouse=True)
def reset():
    assert 'tts-api-fixture-' in str(m.DATA)
    m.store.conn.execute('DELETE FROM records');m.store.conn.commit()
    m.work=queue.Queue();m.closing=threading.Event();m.signals.clear()
    m.store.put('voice',dict(id='fixture',name='Fixture, no real engine',engine_id='piper',origin='preset',version='1',status='available',archived=False,languages=['es']))

def create(text,settings=None,rid=None):
    return client.post('/api/v1/jobs',json=dict(text=text,voice_id='fixture',settings=settings or {},request_id=rid))

def test_preview_never_reserves_and_original_is_exact():
    text='  Tengo 21 mensajes.\n'
    p=client.post('/api/v1/speech/preview',json=dict(text=text,voice_id='fixture')).json()
    assert p['original_text']==text and 'veintiún' in p['spoken_text']
    assert not m.store.all('attempt')
    j=create(text).json();assert j['text']==text==j['original_text']

def test_unresolved_ambiguity_and_emotion_block_without_spending():
    assert create('Cuesta $50').status_code==422
    assert create('[emocion=alegría]Hola[/emocion]').json()['error']['code']=='unsupported_style'
    assert not m.store.all('attempt')

def test_shared_reading_policy_and_dictionary():
    client.put('/api/v1/pronunciations',json={'entries':[dict(source='ALFRED',target='Álfred',enabled=False)]})
    client.put('/api/v1/speech/settings',json={'reading_mode':'literal'})
    j=create('ALFRED tiene 21 mensajes').json();assert j['spoken_text']=='ALFRED tiene 21 mensajes'
    client.put('/api/v1/speech/settings',json={'reading_mode':'natural'})
    assert create('ALFRED tiene 21 mensajes').json()['spoken_text']=='ALFRED tiene veintiún mensajes'

def test_each_segment_reserves_and_cancel_preserves_all_attempts():
    j=create('Hola.[pausa=500ms]Adiós.').json()
    assert len(m.store.all('attempt'))==2
    client.post('/api/v1/jobs/'+j['id']+'/cancel')
    assert len(m.store.all('attempt'))==2
    assert all(a['status']=='cancelled' for a in m.store.all('attempt'))

def test_global_budget_blocks_multi_segment_before_any_reservation(monkeypatch):
    monkeypatch.setattr(m,'DEVELOPMENT_LIMIT',1)
    assert create('Hola.[pausa=500ms]Adiós.').status_code==429
    assert not m.store.all('attempt')

def test_cache_changes_with_dictionary_and_effective_policy():
    first=create('ALFRED tiene 21 mensajes',rid='same').json()
    assert create('ALFRED tiene 21 mensajes',rid='same').json()['id']==first['id']
    client.put('/api/v1/pronunciations',json={'entries':[dict(source='ALFRED',target='Álfred')]})
    second=create('ALFRED tiene 21 mensajes').json()
    assert first['cache_key']!=second['cache_key']
    assert create('ALFRED tiene 21 mensajes',{'reading_mode':'literal'}).json()['cache_key']!=second['cache_key']

@pytest.mark.parametrize('fail',[False,True,'budget'])
def test_worker_records_every_execution_and_retains_partial_evidence(monkeypatch,fail):
    j=create('Hola.[pausa=500ms]Adiós.').json()
    if fail=='budget':monkeypatch.setattr(m,'DEVELOPMENT_LIMIT',2)
    def fake(engine,voice,text,output,settings,signal,on_chunk,on_execution):
        assembly=PcmAssembly(output,24000,lambda event:on_chunk(event['chunk']),time.perf_counter());results=[]
        try:
            for s in settings['_speech_plan']['segments']:
                on_execution(dict(engine=engine,segment_id=s['seq'],text_sha256=s['text_sha256']))
                if fail is True and s['seq']==1:raise m.EngineError('fixture_failure','No real model used')
                assembly.append(b'\x11\x00'*100,s['seq']);assembly.pause(s['pause_after_ms'],s['seq'])
                on_execution(dict(engine=engine,segment_id=s['seq'],text_sha256=s['text_sha256'],sub_execution=1))
                results.append(dict(segment_id=s['seq'],text_sha256=s['text_sha256'],speech_frames=100))
            result=assembly.finish(settings['_speech_plan']['segments'],results)
            result.update(input_text_sha256=settings['_speech_plan']['spoken_sha256'],input_encoding='utf-8')
            return result
        finally:m.closing.set()
    monkeypatch.setattr(m.registry,'synthesize',fake)
    m.worker();after=m.store.get('job',j['id'])
    if fail!='budget':assert all(a['execution_started'] for a in m.store.all('attempt'))
    if fail=='budget':assert len(m.store.all('attempt'))==2 and after['error']['code']=='iteration_budget'
    if fail:
        assert after['status']=='failed' and after['chunks']
        assert list((m.DATA/'incomplete').glob(j['id']+'*.wav'))
        assert client.get('/api/v1/jobs/'+j['id']+'/audio').status_code==409
    else:assert after['status']=='completed' and after['result']['completion']['assembly_verified']
