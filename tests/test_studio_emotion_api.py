"""Authenticated local client and a disposable store. No worker is started."""
from test_tts_api import client, create, m, reset


def test_preview_then_explicit_neutral_job_and_no_cross_request_consent():
    text='Trae la llave "emoción". Continúa.'
    settings={'interpret_quoted_emotions':True}
    def preview():
        return client.post('/api/v1/speech/preview',json={'text':text,'voice_id':'fixture','settings':settings}).json()
    assert preview()['spoken_text']=='Trae la llave. Continúa.'
    assert not preview()['ready']
    assert create(text,settings).json()['error']['code']=='unsupported_style'
    assert m.store.all('attempt')==[]
    accepted=create(text,{**settings,'emotion_fallback':'neutral'}).json()
    assert accepted['status']=='queued' and accepted['original_text']==text
    assert accepted['voice_id']=='fixture'
    # Studio v4 keeps emoción distinct so references cannot cross style banks.
    assert [p['requested_style'] for p in accepted['speech_plan']['segments']]==['emocion','neutral']
    assert len(m.store.all('attempt'))==2
    assert create(text,settings).status_code==422 and not preview()['ready']
    assert client.put('/api/v1/speech/settings',json={'emotion_fallback':'neutral'}).status_code==422
    legacy=client.post('/api/v1/speech/preview',json={'text':text,'voice_id':'fixture'}).json()
    assert legacy['spoken_text']==text and legacy['versions']['normalizer']=='tts-es-2'
