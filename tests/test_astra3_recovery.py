"""Persist terminal causes and exercise a next job through the ordinary queue."""
import pytest
from fastapi.testclient import TestClient
from test_tts_api import m,create,client,reset
from test_astra3_revisions import process


@pytest.mark.parametrize('cause',['resource_admission','generation_timeout','worker_stopped','cancelled'])
def test_terminal_cause_then_an_independent_job(monkeypatch,cause):
    job=create('No adelante el pago.').json()
    def failure(*args,**kwargs):
        m.closing.set()
        if cause=='cancelled':
            client.post('/api/v1/jobs/'+job['id']+'/cancel')
        raise m.EngineError(cause,'terminal fixture')
    monkeypatch.setattr(m.registry,'synthesize',failure)
    m.worker()
    failed=client.get('/api/v1/jobs/'+job['id']).json()
    assert failed['status']==('cancelled' if cause=='cancelled' else 'failed')
    if cause!='cancelled':
        assert failed['error']['code']==cause
    assert client.get('/api/v1/jobs/'+job['id']+'/audio').status_code==409
    next_job=create('Conserve este final.').json()
    process(monkeypatch)
    assert client.get('/api/v1/jobs/'+next_job['id']).json()['status']=='completed'
    assert client.get('/api/v1/jobs/'+next_job['id']+'/audio').content[:4]==b'RIFF'


def test_restart_marks_interrupted_job_and_preserves_completed_wav(monkeypatch):
    finished=create('Inicio y final.').json()
    process(monkeypatch)
    before=client.get('/api/v1/jobs/'+finished['id']+'/audio').content
    pending=create('Otra lectura.').json()
    pending=m.store.get('job',pending['id'])
    pending['status']='running'
    m.store.put('job',pending)
    m.closing.clear()
    monkeypatch.setattr(m.registry,'list_voices',lambda:[])
    with TestClient(m.app,base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+m.TOKEN}) as restarted:
        observed=restarted.get('/api/v1/jobs/'+pending['id']).json()
        assert observed['status']=='failed' and observed['error']['code']=='server_restarted'
        assert restarted.get('/api/v1/jobs/'+finished['id']+'/audio').content==before
        assert restarted.get('/api/v1/jobs/'+pending['id']+'/chunks').status_code==410
