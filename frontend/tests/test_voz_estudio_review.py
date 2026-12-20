"""Exercise only the score contract. All jobs and submissions exist in test memory."""
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from server.v2_features import install_v2_routes


@pytest.mark.parametrize('clarity,pauses,expected',[(4,2,201),(None,None,201),(0,4,422),(True,4,422),(4,6,422)])
def test_comparison_score_contract(clarity,pauses,expected):
    rows = {}
    class MemoryStore:
        def put(self,kind,row):
            rows[kind]=row
    async def body(request):
        return await request.json()
    def job(_kind,key):
        return dict(id=key,status='completed',voice_id='fixture',voice_snapshot={'origin':'preset'},text='Prueba.')
    app=FastAPI()
    install_v2_routes(app,dict(store=MemoryStore(),DATA=None,registry=None,need=job,object_body=body,
                               ApiError=lambda status,code,message:HTTPException(status,detail=code),
                               validate_text=lambda text,*_:text,public_job=lambda _:{'audio_missing':False}))
    r=TestClient(app).post('/api/v1/evaluation/comparisons',json={
        'before_job_id':'a','after_job_id':'b','listener_id':'automated-contract-fixture','heard_confirmed':True,
        'emotion_clarity':clarity,'pauses':pauses})
    assert r.status_code==expected
    if expected==201:
        scores=rows['comparison-review']['scores']
        assert scores['emotion_clarity']==clarity and scores['pauses']==pauses
        assert scores['naturalness'] is None
    else:
        assert not rows
