"""Local synthetic waveforms only; routes do not import the application or any model."""
import copy
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

from server import studio_audio as audio


@pytest.fixture
def context(tmp_path):
    sr=8000;path=tmp_path/'final.wav'
    signal=np.concatenate([np.zeros(100),np.full(800,.1),np.zeros(1600),np.full(1600,.2),np.zeros(200)])
    sf.write(path,signal,sr,subtype='PCM_16')
    chunks=[dict(seq=i,segment_id=seq,kind=kind,frames=count) for i,(seq,kind,count) in enumerate([
        (0,'pause',100),(0,'speech',800),(0,'pause',1600),(1,'speech',1600),(1,'pause',200)])]
    job=dict(id='fixture',voice_id='voice',status='completed',chunks=copy.deepcopy(chunks),
             result={'chunks':chunks,'completion':{'assembled_frames':4300},'audio_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    records={('job','fixture'):job,('voice','voice'):{'id':'voice','status':'available'}}
    def error(status,code,message):return HTTPException(status,detail={'code':code,'message':message})
    def need(kind,ident):
        item=records.get((kind,ident))
        if not item:raise error(404,'missing','Missing fixture')
        return item
    authorization=[]
    def job_audio(ident):
        authorization.append(ident);row=need('job',ident)
        if records[('voice','voice')]['status']=='revoked':raise error(410,'voice_revoked','Revoked')
        if row['status']!='completed':raise error(409,'audio_not_ready','Not complete')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=row['result']['audio_sha256']:raise error(410,'audio_changed','Changed')
        return FileResponse(path)
    c=dict(app=FastAPI(),ApiError=error,job_audio=job_audio,need=need,DATA=tmp_path,
           store=SimpleNamespace(get=lambda kind,ident:records.get((kind,ident))))
    audio.install_audio_routes(c)
    return SimpleNamespace(client=TestClient(c['app']),c=c,path=path,job=job,records=records,authorization=authorization)


def test_segment_bounds_exclude_only_bordering_pauses(context):
    assert audio.segment_bounds(context.job,0)==(100,800)
    assert audio.segment_bounds(context.job,1)==(2500,1600)


@pytest.mark.parametrize('seq',[-1,2,True,'0'])
def test_invalid_segment_rejected(context,seq):
    with pytest.raises(ValueError):audio.segment_bounds(context.job,seq)


def test_segment_download_uses_final_wav_and_cleans_temporary(context,monkeypatch):
    created=[];original=audio.export_audio
    def capture(*args,**kwargs):
        path=original(*args,**kwargs);created.append(path);return path
    monkeypatch.setattr(audio,'export_audio',capture)
    response=context.client.get('/api/v1/jobs/fixture/segments/1/audio')
    assert response.status_code==200 and response.headers['content-type']=='audio/wav'
    actual,rate=sf.read(io.BytesIO(response.content),dtype='int16')
    with sf.SoundFile(context.path) as source:
        source.seek(2500);expected=source.read(1600,dtype='int16')
    assert rate==8000 and np.array_equal(actual,expected)
    assert created and all(not p.exists() for p in created)
    assert context.authorization==['fixture']


def test_mp3_is_real_local_encoding_and_preserves_source(context,monkeypatch):
    before=context.path.read_bytes();created=[];original=audio.export_audio
    def capture(*args,**kwargs):
        path=original(*args,**kwargs);created.append(path);return path
    monkeypatch.setattr(audio,'export_audio',capture)
    response=context.client.get('/api/v1/jobs/fixture/audio.mp3')
    assert response.status_code==200 and response.headers['content-type']=='audio/mpeg'
    info=sf.info(io.BytesIO(response.content))
    assert info.format=='MP3' and info.frames>0 and info.samplerate==8000
    assert context.path.read_bytes()==before and all(not p.exists() for p in created)


@pytest.mark.parametrize('suffix',['audio.mp3','segments/0/audio','analysis'])
def test_routes_use_canonical_authorization_before_work(context,monkeypatch,suffix):
    context.records[('voice','voice')]['status']='revoked'
    def forbidden(*args,**kwargs):raise AssertionError('Unauthorized audio processing')
    monkeypatch.setattr(audio,'export_audio',forbidden);monkeypatch.setattr(audio,'analyze_file',forbidden)
    assert context.client.get('/api/v1/jobs/fixture/'+suffix).status_code==410
    assert context.authorization==['fixture']


def test_missing_or_changed_inventory_never_downloads_other_segment(context):
    context.job['result']['chunks'][2]['frames']+=1
    assert context.client.get('/api/v1/jobs/fixture/segments/0/audio').status_code==422


def test_low_frequency_drift_is_not_500_hz(tmp_path):
    path=tmp_path/'drift.wav'
    sf.write(path,.4*np.sin(2*np.pi*12*np.arange(24000)/24000),24000)
    assert audio.analyze_file(path)['pitch']['median_hz'] is None


def test_studio_soft_knee_does_not_depend_on_callback_sizes():
    from server.engines.fidelity import qwen_pcm16
    x=np.linspace(-2,2,1000,dtype=np.float32)
    settings={'interpret_quoted_emotions':True}
    v=qwen_pcm16(x,settings)
    assert v==qwen_pcm16(x[:101],settings)+qwen_pcm16(x[101:],settings)
    assert max(abs(np.frombuffer(v,dtype='<i2')))<.986*32768
    assert qwen_pcm16(x[310:690],settings)==qwen_pcm16(x[310:690],{})
    assert qwen_pcm16(x,{})==(np.clip(x,-1,32767/32768)*32768).astype('<i2').tobytes()


def test_acoustic_analysis_measures_tone_silence_and_clipping(tmp_path):
    sr=16000;t=np.arange(sr)/sr
    path=tmp_path/'synthetic.wav'
    sf.write(path,np.concatenate([.2*np.sin(2*np.pi*220*t),np.zeros(sr//2),np.ones(sr//5)]),sr,subtype='PCM_16')
    result=audio.analyze_file(path)
    assert result['duration_seconds']==pytest.approx(1.7)
    assert result['clipping']['fraction']==pytest.approx(.2/1.7)
    assert result['pauses']['longest_seconds']==pytest.approx(.5,abs=.02)
    assert result['pitch']['median_hz']==pytest.approx(220,abs=4)
    assert result['pitch']['sampled_windows']<=audio.PITCH_WINDOWS
    assert result['speaker_identity_verified'] is None and result['human_quality_verified'] is False


def test_opposite_stereo_channels_are_not_reported_as_silence(tmp_path):
    tone=.2*np.sin(2*np.pi*220*np.arange(8000)/8000)
    path=tmp_path/'stereo.wav';sf.write(path,np.column_stack((tone,-tone)),8000,subtype='PCM_16')
    result=audio.analyze_file(path)
    assert result['pauses']['count']==0
    assert result['pitch']['median_hz']==pytest.approx(220,abs=4)


def test_analysis_compares_verified_original_without_identity_claim(context):
    original=context.c['DATA']/'originals';original.mkdir()
    reference=original/'sample.bin'
    sf.write(reference,np.sin(2*np.pi*200*np.arange(8000)/8000)*.15,8000,format='WAV',subtype='PCM_16')
    context.records[('voice','voice')]['sample_id']='sample'
    context.records[('sample','sample')]={'id':'sample','original_sha256':hashlib.sha256(reference.read_bytes()).hexdigest()}
    response=context.client.get('/api/v1/jobs/fixture/analysis')
    assert response.status_code==200
    data=response.json();comparison=data['reference_comparison']
    assert comparison['available'] and comparison['source']=='original_uploaded_reference'
    assert comparison['identity_verified'] is None and comparison['similarity_score'] is None
    assert data['segments'][1]['start_seconds']==2500/8000
    assert 'sample_path' not in response.text and str(context.c['DATA']) not in response.text
    reference.write_bytes(b'changed')
    assert context.client.get('/api/v1/jobs/fixture/analysis').json()['reference_comparison']['available'] is False


def test_reads_remain_bounded_for_export_and_analysis(tmp_path,monkeypatch):
    path=tmp_path/'long.wav';sf.write(path,np.zeros(audio.BLOCK_FRAMES*4+127),8000,subtype='PCM_16')
    original=sf.SoundFile.read;reads=[]
    def bounded(self,frames=-1,*args,**kwargs):
        assert 0<frames<=audio.BLOCK_FRAMES
        reads.append(frames);return original(self,frames,*args,**kwargs)
    monkeypatch.setattr(sf.SoundFile,'read',bounded)
    metrics=audio.analyze_file(path);exported=audio.export_audio(path,'WAV')
    try:
        assert sf.info(exported).frames==sf.info(path).frames
        assert metrics['frames']==sf.info(path).frames and len(reads)>8
    finally:exported.unlink(missing_ok=True)


def test_failed_export_removes_temporary_file(tmp_path,monkeypatch):
    path=tmp_path/'source.wav';sf.write(path,np.zeros(20),8000,subtype='PCM_16')
    original=audio.tempfile.NamedTemporaryFile;created=[]
    def capture(*args,**kwargs):
        result=original(*args,**kwargs);created.append(Path(result.name));return result
    monkeypatch.setattr(audio.tempfile,'NamedTemporaryFile',capture)
    with pytest.raises(ValueError):audio.export_audio(path,'WAV',10,100)
    assert created and all(not item.exists() for item in created)
