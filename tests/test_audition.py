"""Integration with a synthetic source only. No inference or private fixtures."""
import io,hashlib
import numpy as np
import soundfile as sf
import pytest
from server.interpretation import process,STYLES
from server.engines import compact
from test_tts_api import client,m,reset

@pytest.fixture()
def clip(tmp_path,monkeypatch):
    path=tmp_path/'clip.wav'
    sr=24000
    x=np.arange(2*sr)/sr
    sf.write(path,(.24*np.sin(220*np.pi*x)+.1*np.sin(440*np.pi*x)),sr,subtype='PCM_16')
    voice=dict(id='sample',origin='reference_clone',engine_id='qwen_cpp',status='available')
    m.store.put('voice',voice)
    chunks=[dict(seq=i,segment_id=i,kind='speech',frames=sr) for i in range(2)]
    m.store.put('job',dict(id='clip',voice_id='sample',status='completed',audio_path=str(path),
        result=dict(duration_seconds=2,chunks=chunks,audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest())))
    from types import SimpleNamespace
    monkeypatch.setattr('server.interpretation_api.psutil.virtual_memory',lambda:SimpleNamespace(available=3*2**30))
    return path


def test_styles_real_dsp(clip):
    by={}
    for style in STYLES:
        data=process(clip,style,75)
        x,sr=sf.read(io.BytesIO(data))
        assert sr==24000 and .7<len(x)/48000<1.4 and np.isfinite(x).all() and .02<np.max(abs(x))<.98
        by[style]=hashlib.sha256(data).hexdigest()
    assert len(set(by.values()))==8
    assert not m.store.all('attempt')


def test_segment_keeps_every_other_sample(clip):
    old,sr=sf.read(clip,dtype='int16')
    data=process(clip,'miedo',84,(24000,24000))
    y,_=sf.read(io.BytesIO(data),dtype='int16')
    assert np.array_equal(old[:24000],y[:24000])
    assert not np.array_equal(old[24000:],y[24000:])


def test_previews_not_accepted_ratings(clip):
    base='/api/v1/jobs/clip/interpretation'
    original=clip.read_bytes()
    response=client.get(base+'/calma?format=mp3&segment_id=1')
    assert response.status_code==200 and response.headers['content-type']=='audio/mpeg'
    assert sf.info(io.BytesIO(response.content)).duration>1
    assert client.get(base+'/miedo?intensity=0').status_code==422
    assert client.get(base+'/otro').status_code==422
    assert client.get(base+'/furia?segment_id=5').status_code==422
    assert client.get(base+'/sorpresa?format=txt').status_code==422
    assert client.post(base+'-review',json=dict(style='furia',intensity=90)).status_code==422
    assert not m.store.all('interpretation-review')
    assert not m.store.all('attempt')
    assert original==clip.read_bytes()


def test_revoked_voice_is_not_available(clip):
    v=m.store.get('voice','sample');v.update(status='revoked');m.store.put('voice',v)
    assert client.get('/api/v1/jobs/clip/interpretation/tristeza').status_code==410


def test_rows_profile_uses_exact_weights(tmp_path):
    assert not compact.rows_available(tmp_path/'other.gguf')
    f=tmp_path/compact.MODEL
    f.write_bytes(b'not a model')
    assert not compact.rows_available(f)


def test_no_memory_never_starts_preview(clip,monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr('server.interpretation_api.psutil.virtual_memory',lambda:SimpleNamespace(available=400*2**20))
    assert client.get('/api/v1/jobs/clip/interpretation/sorpresa').status_code==409
    assert not m.store.all('attempt')
