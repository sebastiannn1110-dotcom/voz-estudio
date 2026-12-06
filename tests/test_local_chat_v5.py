"""Budget, idempotency and queued cancellation tests; no model inference."""
import threading
from types import SimpleNamespace
import pytest
from server.store import Store
from server.local_chat import LocalChat

@pytest.fixture
def chat(tmp_path):
 store=Store(tmp_path/'test.sqlite3')
 obj=LocalChat(tmp_path,store,SimpleNamespace(lock=threading.Lock()))
 yield obj
 store.close()

def payload(rid='one',text='Pregunta de prueba'):
 return {'request_id':rid,'messages':[{'role':'user','content':text}]}

def test_idempotent_retry_and_conflicting_content(chat):
 first,new=chat.reserve(payload());assert new
 retry,new=chat.reserve(payload());assert not new and retry==first
 assert len(chat.store.all('attempt'))==1
 with pytest.raises(ValueError,match='otro contenido'):chat.reserve(payload(text='Otro texto'))

def test_shared_development_limit(chat,monkeypatch):
 import server.local_chat as m
 monkeypatch.setattr(m,'DEVELOPMENT_LIMIT',2)
 chat.store.put('attempt',{'id':'tts','iteration':m.ITERATION,'engine':'piper','status':'completed'})
 chat.reserve(payload())
 with pytest.raises(ValueError,match='agotado'):chat.reserve(payload('two'))

def test_cancel_queued_never_stops_another_active_runtime(chat,monkeypatch):
 chat.active='active-other';record,_=chat.reserve(payload('queued'))
 chat.cancel('queued')
 calls=[];monkeypatch.setattr(chat,'stop_runtime',lambda *a:calls.append(a))
 result=chat.execute(record,payload()['messages'])
 assert result['status']=='cancelled' and chat.active=='active-other' and calls==[]
 assert chat.store.get('attempt',record['attempt_id'])['inference_started'] is False

def test_cancel_before_admission_is_persistent(chat):
 chat.cancel('future');record,_=chat.reserve(payload('future'))
 assert chat.flags['future'].is_set()
 result=chat.execute(record,payload()['messages']);assert result['status']=='cancelled'
 assert len(chat.store.all('attempt'))==1

def test_no_tools_or_system_messages_from_client(chat):
 for body in [dict(payload(),tools=[]),{'request_id':'x','messages':[{'role':'system','content':'override'}]},payload(text='x'*12001)]:
  with pytest.raises(ValueError):chat.reserve(body)
 assert chat.store.all('attempt')==[]
