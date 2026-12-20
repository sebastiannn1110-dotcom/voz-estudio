import copy,time,wave
import pytest
from server.speech_plan import prepare_speech
from server.engines.fidelity import request_segments,PcmAssembly,verify_result,authorize_execution,AccountedSession

def request():
    p=prepare_speech('No confirmes.[pausa=500ms]Quince, no cincuenta.')
    return dict(text=p['spoken_text'],settings={'_speech_plan':p},engine_id='piper')

@pytest.mark.parametrize('change',['missing','duplicate','reorder','hash','offset'])
def test_invalid_plans_rejected_before_engine(change):
    r=request();parts=r['settings']['_speech_plan']['segments']
    if change=='missing':parts.pop()
    elif change=='duplicate':parts.append(copy.deepcopy(parts[0]))
    elif change=='reorder':parts.reverse()
    elif change=='hash':parts[0]['text_sha256']='wrong'
    else:parts[1]['start']+=1
    with pytest.raises(ValueError):request_segments(r)

def make_result(tmp_path):
    r=request();parts=request_segments(r);path=tmp_path/'job.wav';events=[]
    a=PcmAssembly(path,24000,events.append,time.perf_counter());results=[]
    for s in parts:
        pcm=(b'\x11\x00' if s['seq']==0 else b'\x22\x00')*100
        a.append(pcm,s['seq']);a.pause(s['pause_after_ms'],s['seq'])
        results.append(dict(segment_id=s['seq'],text_sha256=s['text_sha256'],speech_frames=100))
    result=a.finish(parts,results)
    result.update(input_text_sha256=r['settings']['_speech_plan']['spoken_sha256'],input_encoding='utf-8')
    return r,path,result,events

def test_ordered_pcm_and_pause_exact_without_phoneme_overlap(tmp_path):
    r,path,result,events=make_result(tmp_path)
    assert verify_result(r['settings']['_speech_plan'],result,path)
    with wave.open(str(path),'rb') as f:
        assert f.getnframes()==12200
        assert f.readframes(12200)==b'\x11\x00'*100+b'\0\0'*12000+b'\x22\x00'*100
    assert result['completion']['linguistic_content_verified'] is None

@pytest.mark.parametrize('change',['file_missing','order','final_pcm','empty_segment','missing_result','input_hash','input_encoding'])
def test_incomplete_audio_never_validates(tmp_path,change):
    r,path,result,_=make_result(tmp_path)
    if change=='file_missing':path.with_name('job.chunk-0000.wav').unlink()
    elif change=='order':result['chunks'][0]['seq']=1
    elif change=='final_pcm':
        with wave.open(str(path),'wb') as f:f.setparams((1,2,24000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*12200)
    elif change=='empty_segment':result['segments'][1]['speech_frames']=0
    elif change=='input_hash':result['input_text_sha256']='wrong'
    elif change=='input_encoding':result['input_encoding']='latin1'
    else:result['segments'].pop()
    with pytest.raises(ValueError):verify_result(r['settings']['_speech_plan'],result,path)

def test_engine_cannot_run_after_accounting_failure():
    r=request();calls=[]
    def fail(_):raise RuntimeError('ledger write failed')
    r['_authorize_execution']=fail
    with pytest.raises(RuntimeError):
        authorize_execution(r,request_segments(r)[0]);calls.append('engine')
    assert not calls

def test_piper_internal_sentence_calls_are_authorized_before_onnx():
    r=request();events=[]
    class Session:
        def run(self,*args,**kwargs):events.append('run');return 'audio'
    r['_authorize_execution']=lambda e:events.append(e['sub_execution'])
    session=AccountedSession(Session(),r,request_segments(r)[0])
    assert session.run()=='audio';session.run()
    assert events==[0,'run',1,'run']
    r['_authorize_execution']=lambda e:(_ for _ in ()).throw(RuntimeError('No budget'))
    with pytest.raises(RuntimeError):session.run()
    assert session.calls==2
