"""Real cache and settings routes, fixture PCM and a disposable local store."""
from test_astra3_revisions import process
from test_tts_api import client, create, m, reset


def test_equal_words_and_voice_with_different_sentence_emotions_do_not_share_cached_wav(monkeypatch):
    # Equal marker lengths keep code-point offsets identical too.
    options={'interpret_quoted_emotions':True,'emotion_fallback':'neutral','use_cache':True}
    a='Guarda la llave "furia".'
    b='Guarda la llave "calma".'
    source=create(a,options).json()
    process(monkeypatch)
    replay=create(a,options).json()
    changed=create(b,options).json()
    assert source['spoken_text']==changed['spoken_text']=='Guarda la llave.'
    assert source['voice_id']==changed['voice_id']
    assert [s['style'] for s in source['speech_plan']['segments']]==['neutral']
    assert [s['style'] for s in changed['speech_plan']['segments']]==['neutral']
    assert source['cache_key']==replay['cache_key']!=changed['cache_key']
    assert source['speech_plan']['plan_sha256']!=changed['speech_plan']['plan_sha256']
    assert replay['result']['cache_hit'] and replay['result']['source_job_id']==source['id']
    assert changed['status']=='queued' and changed['result'] is None
    assert len(m.store.all('attempt'))==2


def test_shared_dictionary_respects_voice_scope_and_legacy_policy():
    entry={'source':'ALFRED','target':'Álfred','scope':'voice','voice_id':'fixture','language':'es'}
    assert client.put('/api/v1/pronunciations',json={'entries':[entry]}).status_code==200
    assert client.put('/api/v1/speech/settings',json={'reading_mode':'literal'}).status_code==200
    text='ALFRED tiene 21 mensajes "calma".'
    def preview(settings):
        response=client.post('/api/v1/speech/preview',json={'text':text,'voice_id':'fixture','settings':settings})
        assert response.status_code==200
        return response.json()
    legacy=preview({})
    prepared=preview({'interpret_quoted_emotions':True,'reading_mode':'natural','emotion_fallback':'neutral'})
    assert legacy['spoken_text']=='Álfred tiene 21 mensajes "calma".'
    assert prepared['spoken_text']=='Álfred tiene veintiún mensajes.'
    assert legacy['versions']['dictionary']==prepared['versions']['dictionary']==1
    # Explicit reference/intensity selection changes only the opt-in Studio plan.
    assert legacy['versions']['normalizer']=='tts-es-2' and prepared['versions']['normalizer']=='tts-es-4'
    assert preview({})['plan_sha256']==legacy['plan_sha256']
    policy=client.get('/api/v1/speech/settings').json()['settings']
    assert policy['reading_mode']=='literal' and 'interpret_quoted_emotions' not in policy and 'emotion_fallback' not in policy
    assert m.store.all('attempt')==[]
