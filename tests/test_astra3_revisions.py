"""Exercise the queue, ledger, reuse and invalidation with deterministic PCM."""
import time
from pathlib import Path
import pytest

from test_tts_api import m, create, client, reset
from server.engines.fidelity import PcmAssembly
from server.speech_revision import reuse_segment


def process(monkeypatch):
    m.closing.clear()
    def synthesize(engine,voice,text,output,settings,signal,on_chunk,on_execution):
        plan=settings['_speech_plan']
        assembly=PcmAssembly(output,24000,lambda e:on_chunk(e['chunk']),time.perf_counter())
        rows=[]
        try:
            for s in plan['segments']:
                reused=reuse_segment(assembly,s,settings.get('_reuse_segments',{}))
                if reused:
                    rows.append(reused)
                    continue
                on_execution(dict(engine=engine,segment_id=s['seq'],text_sha256=s['text_sha256']))
                pcm=(b'\x12\x00' if 'final' in s['text'] else b'\x09\x00')*12
                assembly.append(pcm,s['seq'])
                assembly.pause(s.get('pause_after_ms',0),s['seq'])
                rows.append(dict(segment_id=s['seq'],speech_frames=len(pcm)//2,text_sha256=s['text_sha256']))
            result=assembly.finish(plan['segments'],rows)
            return dict(result,input_text_sha256=plan['spoken_sha256'],input_encoding='utf-8')
        finally:
            m.closing.set()
    monkeypatch.setattr(m.registry,'synthesize',synthesize)
    m.worker()


def test_versioned_segment_roundtrip_and_revocation(monkeypatch):
    original='Inicio.[pausa=80ms]Ahora termina.'
    source=create(original,{'normalize':True,'use_cache':True}).json()
    process(monkeypatch)
    route='/api/v1/jobs/'+source['id']
    assert client.get(route).json()['can_revise_segments']
    before=client.get(route+'/audio').content
    # Cached audio must also deliver the preserved pre-normalization WAV.
    cached=create(original,{'normalize':True,'use_cache':True}).json()
    assert cached['result']['cache_hit']
    assert client.get('/api/v1/jobs/'+cached['id']+'/original').content==client.get(route+'/original').content
    start=original.index('termina')
    payload=dict(segment_id=1,request_id='one-revision',reading_overrides=[
        dict(start=start,end=start+len('termina.'),original='termina.',replacement='finaliza.')])
    assert client.post(route+'/revisions',json={**payload,'segment_id':0}).status_code==422
    assert len(m.store.all('attempt'))==2
    child=client.post(route+'/revisions',json=payload)
    assert child.status_code==202, child.text
    assert client.post(route+'/revisions',json=payload).json()['id']==child.json()['id']
    process(monkeypatch)
    updated=client.get('/api/v1/jobs/'+child.json()['id']).json()
    assert updated['status']=='completed' and updated['revision']['reused_segments']==[0]
    assert len(m.store.all('attempt'))==3
    assert updated['result']['segments'][0]['reused']
    assert updated['chunks'][0]['sha256']==client.get(route).json()['chunks'][0]['sha256']
    assert updated['result']['completion']['newly_synthesized_segments']==1
    assert client.get(route+'/audio').content==before
    assert updated['spoken_text'].endswith('finaliza.') and updated['original_text']==original
    assert client.get('/api/v1/jobs/'+updated['id']+'/audio').content!=before
    v=m.store.get('voice','fixture')
    v.update(origin='reference_clone',sample_id='test-only',can_delete=True)
    m.store.put('voice',v)
    assert client.post('/api/v1/voices/fixture/revoke').status_code==200
    for j in (source,cached,updated):
        assert client.get('/api/v1/jobs/'+j['id']+'/audio').status_code in (409,410)
        assert client.get('/api/v1/jobs/'+j['id']+'/original').status_code==410
    assert client.post(route+'/revisions',json=payload).status_code in (409,410)


def test_missing_reused_pcm_never_publishes_partial_version(monkeypatch):
    original='Inicio.[pausa=50ms]Cierre.'
    source=create(original).json()
    process(monkeypatch)
    row=m.store.get('job',source['id'])
    Path(row['audio_path']).with_name(source['id']+'.chunk-0000.wav').write_bytes(b'changed')
    pos=original.index('Cierre')
    result=client.post('/api/v1/jobs/'+source['id']+'/revisions',json=dict(segment_id=1,
        reading_overrides=[dict(start=pos,end=pos+6,original='Cierre',replacement='Final')]))
    assert result.status_code==202
    process(monkeypatch)
    child=client.get('/api/v1/jobs/'+result.json()['id']).json()
    assert child['status']=='failed'
    assert client.get('/api/v1/jobs/'+child['id']+'/audio').status_code==409
    assert client.get('/api/v1/jobs/'+source['id']+'/audio').status_code==200
