"""Coordination/validation only. No speech model and no real development ledger."""
import base64, hashlib, io, json, sys, threading, time, wave
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import pytest
import server.local_asr as mod
from server.local_asr import LocalAsr
from server.local_chat import LocalChat
from server.store import Store

def payload(rid='one',silent=False):
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes((b'\0\0' if silent else b'\0\x10')*16000)
    return {'request_id':rid,'mime':'audio/wav','audio_base64':base64.b64encode(out.getvalue()).decode(),'capture':{'id':'capture-'+rid,'source':'file'}}

@pytest.fixture
def asr(tmp_path):
    store=Store(tmp_path/'fixture.sqlite3');registry=SimpleNamespace(lock=threading.Lock(),close=lambda:None)
    obj=LocalAsr(tmp_path,store,registry)
    yield obj
    obj.stop_runtime();store.close()

def test_idempotent_and_invalid_audio_do_not_add_attempts(asr):
    first,new=asr.reserve(payload());assert new
    assert asr.reserve(payload())==(first,False)
    changed=payload();changed['capture']['source']='microphone'
    with pytest.raises(ValueError,match='otra captura'):asr.reserve(changed)
    for body in [dict(payload('bad'),audio_base64='??'),dict(payload('bad'),mime='audio/webm')]:
        with pytest.raises(ValueError):asr.reserve(body)
    assert len(asr.store.all('attempt'))==1

def test_shared_last_slot_is_atomic_with_chat(asr,monkeypatch):
    import server.local_chat as chatmod
    monkeypatch.setattr(mod,'DEVELOPMENT_LIMIT',1);monkeypatch.setattr(chatmod,'DEVELOPMENT_LIMIT',1)
    chat=LocalChat(asr.data,asr.store,asr.registry);barrier=threading.Barrier(2)
    def reserve(kind):
        barrier.wait()
        try:return (asr.reserve(payload()) if kind=='asr' else chat.reserve({'request_id':'chat','messages':[{'role':'user','content':'Fixture'}]}))[1]
        except ValueError:return False
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(reserve,['asr','chat']))
    assert sum(results)==1 and len(asr.store.all('attempt'))==1

def test_cancel_queued_does_not_stop_other_owner(asr):
    asr.active='other';r,_=asr.reserve(payload());asr.cancel('one');r=asr.execute(r)
    assert r['status']=='cancelled' and asr.active=='other'
    assert asr.store.get('attempt',r['attempt_id'])['inference_started'] is False

def test_tombstone_before_request_and_silence(asr):
    asr.cancel('future');r,_=asr.reserve(payload('future'));assert asr.execute(r)['status']=='cancelled'
    r,_=asr.reserve(payload('silence',True));assert asr.execute(r)['status']=='failed'
    assert all(not a['inference_started'] for a in asr.store.all('attempt'))

def fixture_worker(asr,tmp_path,monkeypatch,code):
    root=tmp_path/'runtime';(root/'server').mkdir(parents=True);(root/'server/asr_worker_v6.py').write_text(code,'utf-8')
    model=root/'model';model.mkdir();(model/'model.bin').write_bytes(b'fixture-no-weights')
    asr.model=model;asr.python=__import__('pathlib').Path(sys.executable)
    monkeypatch.setattr(mod,'ROOT',root);monkeypatch.setattr(mod,'WEIGHT_HASH',hashlib.sha256(b'fixture-no-weights').hexdigest())

def test_real_owned_subprocess_cancel_releases_lane(asr,tmp_path,monkeypatch):
    fixture_worker(asr,tmp_path,monkeypatch,"import time;time.sleep(60)")
    r,_=asr.reserve(payload());result=[];t=threading.Thread(target=lambda:result.append(asr.execute(r)));t.start()
    deadline=time.time()+10
    while asr.proc is None and t.is_alive() and time.time()<deadline:time.sleep(.01)
    assert asr.proc is not None;proc=asr.proc
    asr.cancel('one');t.join(10)
    assert not t.is_alive() and proc.poll() is not None and result[0]['status']=='cancelled'
    assert asr.registry.lock.acquire(False);asr.registry.lock.release()

def test_worker_exit_and_review_preserve_original(asr,tmp_path,monkeypatch):
    fixture_worker(asr,tmp_path,monkeypatch,"import sys,json;from pathlib import Path;Path(sys.argv[2]).write_text(json.dumps({'text':'Son quince.','segments':[],'segments_fully_consumed':True}))")
    r,_=asr.reserve(payload());r=asr.execute(r);assert r['status']=='completed' and r['result']['model_process_exited']
    item=asr.review({'asr_request_id':'one','turn_id':'turn','submitted_text':'Son cincuenta.','mode':'chat'})
    assert item['original_asr_text']=='Son quince.' and item['edited'] and item['verbatim_human_transcript'] is None
    asr.cancel('one')
    with pytest.raises(ValueError,match='vigente'):asr.review({'asr_request_id':'one','turn_id':'turn2','submitted_text':'x','mode':'chat'})

def test_failed_worker_counts_without_retry(asr,tmp_path,monkeypatch):
    fixture_worker(asr,tmp_path,monkeypatch,'raise RuntimeError("controlled fixture")')
    r,_=asr.reserve(payload());r=asr.execute(r)
    assert r['status']=='failed' and len(asr.store.all('attempt'))==1 and asr.proc is None
    assert asr.reserve(payload())==(r,False)
