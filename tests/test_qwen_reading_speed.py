"""Synthetic PCM and worker doubles only: no inference, DLL or model downloads."""
import ctypes as c
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from server.engines.fidelity import qwen_reading_speed, stretch_pcm16, verify_result
from server.engines.qwen_cpp import FP, TTS, QwenCpp
from server.speech_plan import prepare_speech


SR = 24000


def tone(hz=220, frames=SR):
    return (.4*np.sin(2*np.pi*hz*np.arange(frames)/SR)).astype(np.float32)


def pcm16(samples):
    return (np.clip(samples,-1,32767/32768)*32768).astype('<i2').tobytes()


def read_pcm(path):
    with wave.open(str(path),'rb') as audio:
        assert (audio.getnchannels(),audio.getsampwidth(),audio.getframerate()) == (1,2,SR)
        return audio.readframes(audio.getnframes())


@pytest.mark.parametrize('speed',[1,1.0])
def test_unity_is_an_exact_bytes_object_bypass(speed):
    raw=np.arange(-32768,32768,dtype='<i2').tobytes()
    assert stretch_pcm16(raw,SR,speed) is raw


@pytest.mark.parametrize('speed',[.8,.9,1.1,1.25])
@pytest.mark.parametrize('hz',[120,220,440])
def test_synthetic_pitch_duration_edges_and_amplitude(speed,hz):
    original=pcm16(tone(hz,SR*2))
    changed=stretch_pcm16(original,SR,speed)
    samples=np.frombuffer(changed,dtype='<i2').astype(float)
    assert len(samples) == round(SR*2/speed)
    assert changed[:64] == original[:64] and changed[-64:] == original[-64:]
    middle=samples[SR//4:-SR//4]
    spectrum=np.abs(np.fft.rfft(middle*np.hanning(len(middle))))
    frequency=np.argmax(spectrum)*SR/len(middle)
    assert abs(frequency-hz)<.6
    assert np.max(np.abs(samples))<=np.max(np.abs(np.frombuffer(original,dtype='<i2').astype(float)))
    # Waveform overlap does not add hard jumps at frame boundaries.
    assert np.max(np.abs(np.diff(samples)))<1.05*np.max(np.abs(np.diff(np.frombuffer(original,dtype='<i2').astype(float))))


@pytest.mark.parametrize('speed',[.8,1.25])
def test_silence_and_tiny_segments_are_finite_and_have_exact_length(speed):
    assert stretch_pcm16(b'\0\0'*SR,SR,speed) == b'\0\0'*round(SR/speed)
    short=pcm16(tone(frames=100))
    assert len(stretch_pcm16(short,SR,speed)) == 2*round(100/speed)


@pytest.mark.parametrize('speed',[True,None,'1.1',float('nan'),float('inf'),.79,1.26,0])
def test_invalid_speed_is_rejected(speed):
    with pytest.raises(ValueError):qwen_reading_speed({'engine_id':'qwen','settings':{'speed':speed}})


@pytest.mark.parametrize('engine',['qwen','qwen_cpp'])
def test_nonunity_is_limited_to_complete_delivery_before_model_load(monkeypatch,engine):
    from server.engines import worker
    monkeypatch.setattr(worker,'load',lambda request:(_ for _ in ()).throw(AssertionError('Must not load a model')))
    with pytest.raises(ValueError,match='complete delivery'):
        worker.run({'operation':'preload','engine_id':engine,'settings':{'speed':1.2,'delivery_mode':'sentence'}})
    assert qwen_reading_speed({'engine_id':engine,'settings':{'speed':1,'delivery_mode':'sentence'}})==1
    assert qwen_reading_speed({'engine_id':'piper','settings':{'speed':1.5}})==1


def make_request(tmp_path,engine,speed,text='[pausa=50ms]Primera.[pausa=125ms]Segunda.'):
    plan=prepare_speech(text)
    return dict(text=plan['spoken_text'],engine_id=engine,voice={},model_path='fixture-no-model',
                output=str(tmp_path/'output.wav'),settings={'_speech_plan':plan,'speed':speed,'delivery_mode':'complete'})


def native_engine(samples,events,mode='ok'):
    engine=QwenCpp.__new__(QwenCpp)
    engine.handle=None;engine.talker=Path('fixture-no-model');engine.codec=Path('fixture-codec')
    engine.use_fa=False;engine.eos_steps=[]
    engine.reference=lambda voice:(np.zeros(1024,dtype=np.float32),np.zeros(16,dtype=np.int32),1,'fixture',0.)
    class Native:
        def qt_tts_default_params(self,p):c.cast(p,c.POINTER(TTS)).contents.abi_version=6
        def qt_audio_free(self,p):pass
        def qt_version(self):return b'fixture-no-model'
        def qt_last_error(self):return b'fixture failure'
        def qt_synthesize(self,handle,p,audio):
            params=c.cast(p,c.POINTER(TTS)).contents
            events.append('generate')
            callback=c.CFUNCTYPE(c.c_bool,FP,c.c_int,c.c_void_p)(params.on_chunk)
            for piece in np.array_split(samples,2):
                assert callback(piece.ctypes.data_as(FP),len(piece),None)
            events.append('native_complete')
            if mode!='missing_eos':engine.eos_steps.append(10)
            return 0
    engine.lib=Native()
    return engine


def run_fixture(request,monkeypatch,samples,events,mode='ok'):
    if request['engine_id']=='qwen_cpp':
        return native_engine(samples,events,mode).synthesize(request,lambda event:events.append(event))
    from server.engines import worker
    class Model:
        def generate_voice_clone(self,**kwargs):events.append('generate');return [samples],SR
    monkeypatch.setattr(worker,'load',lambda request:(Model(),False,0.))
    monkeypatch.setattr(worker,'clone_prompt',lambda model,voice:None)
    monkeypatch.setattr(worker,'wire',lambda event:events.append(event))
    reused=request['settings'].get('_reuse_segments',{})
    acks=''.join(json.dumps(dict(event='execution_ack',segment_id=s['seq'],allowed=True))+'\n'
                 for s in request['settings']['_speech_plan']['segments'] if str(s['seq']) not in reused)
    monkeypatch.setattr(worker.sys,'stdin',io.StringIO(acks))
    return worker.run(request)


@pytest.mark.parametrize('engine',['qwen','qwen_cpp'])
@pytest.mark.parametrize('speed',[1,.8,1.25])
def test_workers_adjust_only_new_speech_and_keep_pauses_exact(tmp_path,monkeypatch,engine,speed):
    request=make_request(tmp_path,engine,speed);samples=tone();events=[]
    result=run_fixture(request,monkeypatch,samples,events)
    expected=stretch_pcm16(pcm16(samples),SR,speed)
    assert read_pcm(request['output'])==b'\0\0'*1200+expected+b'\0\0'*3000+expected
    assert [s['speech_frames'] for s in result['segments']]==[len(expected)//2]*2
    assert [c['frames'] for c in result['chunks'] if c['kind']=='pause']==[1200,3000]
    assert events.count('generate')==2
    for segment in result['segments']:
        if speed==1:assert 'speed_processing' not in segment
        else:assert segment['speed_processing']==dict(method='wsola_pcm16_v1',speed=speed,source_frames=SR,output_frames=round(SR/speed),pitch_preserving=True)
    result.update(input_encoding='utf-8',input_text_sha256=request['settings']['_speech_plan']['spoken_sha256'])
    assert verify_result(request['settings']['_speech_plan'],result,request['output'])
    if engine=='qwen_cpp':
        first_speech=next(i for i,item in enumerate(events) if isinstance(item,dict) and item.get('event')=='chunk' and item['chunk']['kind']=='speech')
        assert (first_speech<events.index('native_complete')) == (speed==1)
        assert len([c for c in result['chunks'] if c['kind']=='speech']) == (4 if speed==1 else 2)
        assert result['streaming_kind']==('native_progressive' if speed==1 else 'completed_file')


@pytest.mark.parametrize('engine',['qwen','qwen_cpp'])
def test_revisions_preserve_already_adjusted_pcm_without_double_processing(tmp_path,monkeypatch,engine):
    request=make_request(tmp_path,engine,1.25);samples=tone();events=[]
    original=run_fixture(request,monkeypatch,samples,events)
    original_pcm=read_pcm(request['output'])
    manifest=[]
    for chunk in original['chunks']:
        if chunk['segment_id']==0:
            path=Path(request['output']).with_name(f'output.chunk-{chunk["seq"]:04d}.wav')
            manifest.append({**chunk,'path':str(path)})
    request['settings']['_reuse_segments']={'0':manifest}
    request['output']=str(tmp_path/'revision.wav');events=[]
    revised=run_fixture(request,monkeypatch,samples,events)
    assert read_pcm(request['output'])==original_pcm
    assert revised['segments'][0]['reused'] is True
    assert revised['segments'][0]['speech_frames']==round(SR/1.25)
    assert events.count('generate')==1
    assert len([s for s in revised['segments'] if 'speed_processing' in s])==1


@pytest.mark.parametrize('mode',['missing_eos','limit'])
def test_native_speed_checks_original_completion_before_emitting_speech(tmp_path,monkeypatch,mode):
    monkeypatch.setenv('AVS_CPP_MAX_NEW_TOKENS','64')
    request=make_request(tmp_path,'qwen_cpp',1.25,text='Una frase.')
    samples=tone(frames=63*1920 if mode=='limit' else SR);events=[]
    with pytest.raises(RuntimeError,match='token_limit|completion_unverified'):
        run_fixture(request,monkeypatch,samples,events,mode)
    assert not any(isinstance(item,dict) and item.get('event')=='chunk' for item in events)
    assert not Path(request['output']).exists()


def test_piper_keeps_native_speed_and_never_enters_wsola(tmp_path,monkeypatch):
    from server.engines import worker, fidelity
    request=make_request(tmp_path,'piper',1.25,text='Una frase.')
    configs=[];source=pcm16(tone())
    class Model:
        config=SimpleNamespace(sample_rate=SR)
        session=SimpleNamespace(get_session_options=lambda:SimpleNamespace(intra_op_num_threads=2))
        def synthesize(self,text,syn_config):
            configs.append(syn_config);yield SimpleNamespace(sample_rate=SR,audio_int16_bytes=source)
    monkeypatch.setattr(worker,'load',lambda request:(Model(),False,0.))
    monkeypatch.setattr(worker,'wire',lambda event:None)
    monkeypatch.setattr(fidelity,'stretch_pcm16',lambda *args:(_ for _ in ()).throw(AssertionError('Piper must bypass WSOLA')))
    result=worker.run(request)
    assert read_pcm(request['output'])==source
    assert configs[0].length_scale==.8
    assert 'speed_processing' not in result['segments'][0]
