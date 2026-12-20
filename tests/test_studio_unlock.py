"""Disposable quota and effect tests. No local server, model or user records."""
import hashlib,io,json,sys
from types import SimpleNamespace
import numpy as np
import pytest
from test_tts_api import client,m,reset,create
from server.studio_budget import KIND
from server.engines.fidelity import verify_result

url='/api/v1/studio/budget/authorize'
speech='Hoy salió el sol. ¡Lo logramos! "alegría:80" Vuelve mañana. "tristeza"'
settings=dict(interpret_quoted_emotions=True,emotion_fallback='effects',delivery_mode='complete')

def test_user_can_grant_a_fixed_increment_once():
    rows=[dict(iteration='V3',id=str(i),engine='piper',status='completed') for i in range(200)]
    m.store.insert_many([('attempt',r) for r in rows])
    assert create('Hola.').status_code==429
    body=dict(confirmed=True,previous_limit=200,additional=554)
    for invalid in [dict(confirmed=False),dict(confirmed=1),dict(additional=True),dict(additional=555),dict(additional=0),dict(bypass=True)]:
        assert client.post(url,json={**body,**invalid}).status_code==422
    assert client.post(url,json=body).json()['development_remaining']==554
    assert client.post(url,json=body).status_code==409
    assert client.get('/api/v1/budget').json()['acceptance_enabled'] is False
    assert len(m.store.all(KIND))==1
    assert list(reversed(m.store.all('attempt')))==rows
    assert create('Hola.').status_code<300
    b=client.get('/api/v1/budget').json()
    assert (b['development_limit'],b['development_remaining'])==(754,553)

def test_declining_and_neutral_are_separate():
    assert create(speech,dict(settings,emotion_fallback='reject')).status_code==422
    assert not m.store.all('attempt')
    plan=create(speech,dict(settings,emotion_fallback='neutral')).json()['speech_plan']
    assert not any(p.get('local_effect') for p in plan['segments'])

def test_per_sentence_effects_preserve_voice_and_discard_markers():
    r=create(speech,settings)
    assert r.status_code<300,r.text
    job=r.json()
    assert job['voice_id']=='fixture'
    assert 'alegría' not in job['spoken_text'] and 'tristeza' not in job['spoken_text']
    parts=job['speech_plan']['segments']
    assert [p.get('local_effect',{}).get('style') for p in parts]==[None,'alegria','tristeza']
    assert [p['local_effect']['intensity'] for p in parts[1:]]==[80,75]
    assert len(m.store.all('attempt'))==len(parts)

def test_q4_and_piper_plans_agree(monkeypatch):
    from server.engines import compact
    from server.speech_service import plan_for
    monkeypatch.setattr(compact,'verified_binary',lambda:True)
    q=dict(id='test',model=compact.MODEL,engine_id='qwen_cpp',origin='reference_clone',reference_mode='speaker_embedding_only')
    plan=plan_for(m.store,speech,q,settings,preview=True)[0]
    assert plan['compact_cpu']
    assert plan['segments'][1]['local_effect']['style']=='alegria'
    assert not plan.get('style_reference_ids')
    assert not m.store.all('attempt')

def test_assembly_with_real_processor_no_model(tmp_path,monkeypatch):
    from server.engines import worker
    job=create(speech,settings).json()
    plan=job['speech_plan']
    output=tmp_path/'out.wav'
    s=22050
    pcm=(np.sin(2*np.pi*np.arange(s)*145/s)*7000).astype('<i2').tobytes()
    class Mock:
        config=SimpleNamespace(sample_rate=s)
        session=SimpleNamespace(get_session_options=lambda:SimpleNamespace(intra_op_num_threads=1))
        def synthesize(self,*args,**kw):
            for _ in range(2):yield SimpleNamespace(sample_rate=s,audio_int16_bytes=pcm)
    monkeypatch.setattr(worker,'load',lambda req:(Mock(),True,0))
    monkeypatch.setattr(worker,'wire',lambda v:None)
    monkeypatch.setitem(sys.modules,'piper_tts',SimpleNamespace(SynthesisConfig=lambda **kwargs:None))
    monkeypatch.setattr('psutil.virtual_memory',lambda:SimpleNamespace(available=2**31))
    result=worker.run(dict(output=str(output),engine_id='piper',model_path='mock',voice={},text=plan['spoken_text'],settings={**settings,'_speech_plan':plan}))
    result.update(input_text_sha256=plan['spoken_sha256'],input_encoding='utf-8')
    verify_result(plan,result,output)
    assert result['segments'][0]['speech_frames']==2*s
    assert result['segments'][1]['speech_frames']<result['segments'][2]['speech_frames']
    assert result['segments'][2]['local_effect']['style']=='tristeza'
