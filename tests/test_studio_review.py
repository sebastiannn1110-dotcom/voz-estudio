"""Disposable route tests. No models or user recordings."""
import hashlib
import io
import numpy as np
import soundfile as sf
import pytest
from test_tts_api import m,reset,client,create
from server.studio_review import compare_words
from server.studio_references import resolve_references


def wav(seconds=4):
    b=io.BytesIO()
    t=np.arange(int(24000*seconds))/24000
    sf.write(b,.24*np.sin(2*np.pi*210*t),24000,format='WAV',subtype='PCM_16')
    return b.getvalue()


def test_word_alignment():
    assert compare_words('Dos días, 21 cajas.','dos días veintiuna cajas')['wer']==0
    assert [d['kind'] for d in compare_words('No olvides la cita.','Olvides la cita')['differences']]==['omisión']
    assert compare_words('Nada pasó','Nada nada pasó')['differences'][0]['kind']=='repetición'
    assert compare_words('sí','si')['wer']==1
    assert compare_words('uno dos','')['wer']==1
    assert compare_words('a','a b c')['wer']==2


def test_settings_isolation():
    local=client.get('/api/v1/speech/settings').json()
    path='/api/v1/studio/reading-settings'
    assert client.put(path,json={'style':'alegría','date_order':'MDY'}).status_code==200
    assert client.get(path).json()['settings']['style']=='alegria'
    assert client.get('/api/v1/speech/settings').json()==local
    assert client.put(path,json={'reading_overrides':[]}).status_code==422
    assert not m.store.all('attempt')


def test_oneshot_launch():
    ticket=client.post('/api/v1/studio/launch').json()['ticket']
    assert ticket!=m.TOKEN
    path='/open-studio/'+ticket
    r=client.get(path,follow_redirects=False)
    assert r.status_code==303 and 'HttpOnly' in r.headers['set-cookie']
    assert client.get(path,follow_redirects=False).status_code==403


def test_style_take_binding_before_reservation(tmp_path,monkeypatch):
    p=tmp_path/'root.wav';p.write_bytes(wav())
    voice=dict(id='clon',origin='reference_clone',name='Fixture',sample_path=str(p),engine_id='qwen_cpp',status='available',
               languages=['es'],version='1',model='uninstalled-fixture.gguf',reference_mode='speaker_embedding_only')
    m.store.put('voice',voice)
    m.store.put('voice',{**voice,'id':'different'})
    path='/api/v1/voices/clon/style-references'
    def send(flag,raw=None):
        return client.post(path,files={'file':('take.wav',raw or wav(),'audio/wav')},
                           data=dict(confirmed=flag,style='alegria',intensity=70,transcript='Frase sintética de prueba.'))
    assert send('false').status_code==422
    assert send('true',wav(2)).status_code==422
    r=send('true')
    assert r.status_code==201,r.text
    assert send('true').status_code==409
    assert 'sample_path' not in r.text
    ident=r.json()['id']
    data=dict(voice_id='clon',settings=dict(interpret_quoted_emotions=True),text='Ganamos «alegría:70». Ahora viene el descanso.')
    preview=client.post('/api/v1/speech/preview',json=data).json()
    assert preview['ready'] and preview['style_reference_ids']=={'0':ident}
    assert 'alegría' not in preview['spoken_text'] and 'sintética' not in str(preview)
    assert resolve_references(m.store,voice,preview)['0']['reference_mode']=='icl'
    assert client.post('/api/v1/jobs',json={**data,'voice_id':'different'}).status_code==422
    monkeypatch.setattr(m.registry,'voice_readiness',lambda v:dict(ready=False,message='RAM'))
    assert client.post('/api/v1/jobs',json=data).status_code==409
    assert not m.store.all('attempt')
    monkeypatch.setattr(m.registry,'voice_readiness',lambda v:dict(ready=True))
    job=client.post('/api/v1/jobs',json=data)
    assert job.status_code==202 and len(m.store.all('attempt'))==2,job.text
    assert 'sintética' not in job.text
    assert client.delete(path+'/'+ident).status_code==409
    client.post('/api/v1/jobs/'+job.json()['id']+'/cancel')
    assert client.delete(path+'/'+ident).status_code==200
    assert p.read_bytes()==wav()
    with pytest.raises(ValueError):resolve_references(m.store,voice,preview)


def test_asr_review_once_and_revoke(tmp_path,monkeypatch):
    # Other tests intentionally close a lifespan in this shared disposable module.
    monkeypatch.setattr(m.local_asr,'closing',False)
    j=create('Tenemos una cita.').json()
    raw=wav(1)
    path=tmp_path/'review.wav';path.write_bytes(raw)
    j.update(status='completed',audio_path=str(path),result=dict(audio_sha256=hashlib.sha256(raw).hexdigest()))
    m.store.put('job',j)
    monkeypatch.setattr(m.local_asr,'status',lambda:dict(available=True))
    monkeypatch.setattr('server.studio_review.assess_load',lambda *_:dict(decision='ADMIT'))
    def execute(record):
        record.update(status='completed',result=dict(text='Tenemos cita.'))
        m.store.put('local-asr',record)
        return record
    monkeypatch.setattr(m.local_asr,'execute',execute)
    url='/api/v1/jobs/'+j['id']+'/verify'
    assert client.post(url,json=dict(segment_id=-1)).status_code==422
    result=client.post(url,json={})
    assert result.status_code==200,result.text
    assert result.json()['differences'][0]['expected']=='una'
    assert client.post(url,json={}).json()['reused']
    assert len(m.store.all('attempt'))==2
    assert not list(m.local_asr.captures.glob('*.wav'))
    path.write_bytes(raw+b'changed')
    assert client.post(url,json={}).status_code==410
