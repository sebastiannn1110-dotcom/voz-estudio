"""SQLite rollback and recovery with the private disposable TTS API fixture."""
import sqlite3

import pytest

from test_tts_api import client, create, m, reset


TEXT = 'Primera frase.[pausa=300ms]Segunda frase.'


@pytest.mark.parametrize('when', [
    "NEW.kind='attempt' AND NEW.id LIKE '%:segment:%'",
    "NEW.kind='job'",
])
def test_partial_reservation_is_rolled_back(when):
    old = dict(id='prior',iteration='V3',status='failed')
    m.store.put('attempt',old)
    db = m.store.conn
    db.execute(f"""CREATE TEMP TRIGGER abort_submission BEFORE INSERT ON records
                   WHEN {when} BEGIN SELECT RAISE(ABORT,'interrupted submission'); END""")
    try:
        with pytest.raises(sqlite3.IntegrityError,match='interrupted submission'):
            m.submit_job(dict(text=TEXT,voice_id='fixture',request_id='resume'))
        assert not db.in_transaction
        assert m.store.all('attempt') == [old]
        assert m.store.all('job') == m.store.all('event') == []
        assert m.work.empty()
    finally:
        db.execute('DROP TRIGGER abort_submission')
    job = create(TEXT,rid='resume').json()
    assert len(m.store.all('attempt')) == 3
    assert m.work.get_nowait() == job['id']
    assert m.work.empty()


def test_reservations_committed_before_dispatch(monkeypatch):
    def interrupted_dispatch(job_id):
        with sqlite3.connect(m.store.path) as independent:
            rows = independent.execute("SELECT kind,id FROM records WHERE kind IN ('attempt','job')")
            assert set(rows) == {('job',job_id),('attempt',job_id),('attempt',job_id+':segment:1')}
        raise RuntimeError('interrupted dispatch')
    monkeypatch.setattr(m.work,'put',interrupted_dispatch)
    with pytest.raises(RuntimeError,match='interrupted dispatch'):
        m.submit_job(dict(text=TEXT,voice_id='fixture',request_id='dispatch'))
    saved, = m.store.all('job')
    assert saved['status'] == 'queued'
    assert create(TEXT,rid='dispatch').json()['id'] == saved['id']
    assert len(m.store.all('attempt')) == 2


def test_pre_cancelled_job_is_terminal_in_the_same_commit():
    client.post('/api/v1/jobs/cancel-request',json={'request_id':'early'})
    job = create(TEXT,rid='early').json()
    attempts = m.store.all('attempt')
    assert job['status'] == 'cancelled' and len(attempts) == 2
    assert m.work.empty()
    assert all(a['status']=='cancelled' and a['finished_at']==job['completed_at']
               and a['counts_toward_budget'] and not a['inference_started'] for a in attempts)
    assert create(TEXT,rid='early').json()['id'] == job['id']
    assert m.store.all('attempt') == attempts


def test_colliding_id_preserves_the_original_record():
    old = dict(id='prior',iteration='V3',status='completed')
    m.store.put('attempt',old)
    with pytest.raises(sqlite3.IntegrityError):
        m.store.insert_many([('job',dict(id='uncommitted')),('attempt',dict(old,status='queued'))])
    assert m.store.all('job') == []
    assert m.store.all('attempt') == [old]
