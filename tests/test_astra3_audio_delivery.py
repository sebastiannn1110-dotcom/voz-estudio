"""Downloads must honor voice authorization and the recorded file identities."""
import hashlib
import io
import wave

from test_tts_api import client, m, reset


def wav(sample):
    stream=io.BytesIO()
    with wave.open(stream,'wb') as output:
        output.setparams((1,2,24000,0,'NONE','not compressed'))
        output.writeframes(sample.to_bytes(2,'little')*12)
    return stream.getvalue()


def completed(normalize=False):
    audio=m.DATA/'audio'/'delivery-fixture.wav'
    raw=audio.with_name('delivery-fixture.original.wav')
    chunk=audio.with_name('delivery-fixture.chunk-0000.wav')
    raw.unlink(missing_ok=True)
    audio.write_bytes(wav(5))
    chunk.write_bytes(wav(3))
    result={'audio_sha256':hashlib.sha256(audio.read_bytes()).hexdigest()}
    if normalize:
        raw.write_bytes(wav(3))
        result['processing']={'original_preserved':True,'original_sha256':hashlib.sha256(raw.read_bytes()).hexdigest()}
    job=dict(id='delivery-fixture',voice_id='fixture',engine_id='piper',status='completed',audio_path=str(audio),
             settings={'normalize':normalize},result=result,
             chunks=[{'seq':0,'sha256':hashlib.sha256(chunk.read_bytes()).hexdigest()}])
    m.store.put('job',job)
    return '/api/v1/jobs/'+job['id'],audio,raw,chunk


def test_unavailable_voice_blocks_existing_final_original_and_chunks():
    route,*_=completed(normalize=True)
    endpoints=('/audio','/original','/chunks','/chunks/0/audio')
    assert [client.get(route+s).status_code for s in endpoints]==[200]*4
    m.store.remove('voice','fixture')
    assert [client.get(route+s).status_code for s in endpoints]==[410]*4


def test_normalized_output_cannot_be_downloaded_as_the_missing_original():
    route,audio,raw,_=completed(normalize=True)
    assert client.get(route+'/original').content==raw.read_bytes()!=audio.read_bytes()
    raw.write_bytes(audio.read_bytes())
    assert client.get(route+'/original').status_code==410
    raw.unlink()
    assert client.get(route+'/original').status_code==410
    assert client.get(route+'/audio').status_code==200


def test_post_completion_corruption_rejected_on_each_download_path():
    route,audio,_,chunk=completed()
    assert client.get(route+'/original').content==client.get(route+'/audio').content==audio.read_bytes()
    audio.write_bytes(audio.read_bytes()[:-2])
    chunk.write_bytes(chunk.read_bytes()[:-2])
    assert [client.get(route+s).status_code for s in ('/audio','/original','/chunks/0/audio')]==[410]*3


def test_historical_unprocessed_audio_without_hash_is_still_playable():
    route,audio,_,_=completed()
    job=m.store.get('job','delivery-fixture')
    job['result'].pop('audio_sha256')
    m.store.put('job',job)
    assert client.get(route+'/audio').content==client.get(route+'/original').content==audio.read_bytes()
