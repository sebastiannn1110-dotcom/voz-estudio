"""Pure ICL admission tests with temporary PCM containers, no model or app."""
from copy import deepcopy
import json
import wave

import pytest

from server.engines.compact_references import annotate_plan, fits_plan, validate_encoded_take
from server.quoted_emotions import CANONICAL_STYLES
from server.speech_plan import prepare_speech
from server.studio_references import bind_references, reference_map


VOICE = dict(id='voice-A', engine_id='qwen_cpp', origin='reference_clone',
             reference_mode='speaker_embedding_only', model='qwen-talker-0.6b-base-Q4_K_M.gguf')


def _write(path, samples, rate=24000):
    with wave.open(str(path), 'wb') as w:
        w.setparams((1, 2, rate, 0, 'NONE', ''))
        w.writeframes(b'\x00\x00' * samples)


@pytest.fixture()
def take(tmp_path):
    path = tmp_path/'header-only-test.wav'
    _write(path, 24000*4)
    return dict(id='take-A', parent_voice_id='voice-A', style='calma', intensity=50,
                reference_mode='icl', confirmed=True, sample_path=str(path),
                transcript='Un cielo claro sobre Medellín.')


def _plan(rows, text='Respira «calma:50». La puerta sigue abierta.'):
    p = prepare_speech(text, dict(interpret_quoted_emotions=True),
                       engine_id='qwen_cpp', voice=VOICE, style_references=reference_map(rows))
    bind_references(p, rows)
    return annotate_plan(p, VOICE, rows)


@pytest.mark.parametrize('style', CANONICAL_STYLES)
def test_one_authenticatable_icl_binding_per_style_then_reset(take, style):
    take['style'] = style
    plan = _plan([take], f'Ahora «{style}:50». Espera un segundo.')
    assert plan['spoken_text'] == 'Ahora. Espera un segundo.'
    assert plan['style_reference_ids'] == {'0': take['id']}
    assert plan['segments'][1]['intensity'] is None
    assert fits_plan(VOICE, plan, 1024, 512)
    assert not fits_plan(dict(VOICE, id='voice-B'), plan, 1024, 512)
    assert take['sample_path'] not in json.dumps(plan, ensure_ascii=False)
    assert take['transcript'] not in json.dumps(plan, ensure_ascii=False)
    validate_encoded_take(plan, plan['segments'][0], take, 50)
    assert plan['coverage']['audio_content_verified'] is None


def test_icl_frames_and_kv_boundary_ignore_rounded_duration(take):
    _write(take['sample_path'], 24000*30)
    take['duration_seconds'] = 3
    p = _plan([take], 'Continúa «calma».')
    assert p['compact_icl']['takes']['take-A']['codes'] == 375
    assert fits_plan(VOICE, p, 897, 512)
    assert not fits_plan(VOICE, p, 896, 512)
    assert fits_plan(VOICE, p, 513, 128)
    assert not fits_plan(VOICE, p, 512, 128)


def test_multiple_segments_use_distinct_slots_in_sequence(take):
    _write(take['sample_path'], 24000*30)
    other = dict(take, id='take-B', style='sorpresa', intensity=75)
    p = _plan([take, other], 'Ven «calma». ¡Llegó! «sorpresa:75» Sigue «calma».')
    assert fits_plan(VOICE, p, 897, 512)
    assert p['style_reference_ids'] == {'0':'take-A', '1':'take-B', '2':'take-A'}
    p['style_reference_ids']['0'] = 'take-B'
    assert not fits_plan(VOICE, p, 897, 512)


def test_non_aligned_reference_is_floored_by_the_native_extractor(take):
    _write(take['sample_path'], 24000*3)
    p = _plan([take])
    assert p['compact_icl']['takes']['take-A']['codes'] == 37
    validate_encoded_take(p,p['segments'][0],take,37)
    with pytest.raises(ValueError):
        validate_encoded_take(p,p['segments'][0],take,38)


def test_text_tail_has_its_own_decoding_budget(take):
    take['transcript'] = 'Había una vez en el sur de Bogotá. '*8
    p = _plan([take], 'Respira «calma».')
    upper = p['compact_icl']['takes']['take-A']['text_bound']
    assert upper >= len(take['transcript'].encode('utf-8'))
    assert not fits_plan(VOICE, p, 1024, 96)
    assert fits_plan(VOICE, p, 4096, 2048)
    take['transcript'] = 'é'*500
    assert not fits_plan(VOICE, _plan([take]), 1024, 512)


@pytest.mark.parametrize('change', [dict(confirmed=False),dict(parent_voice_id='voice-B'),
                                   dict(reference_mode='speaker_embedding_only'),
                                   dict(transcript=' '),dict(transcript='A\0B')])
def test_only_attested_takes_for_this_voice(take, change):
    p = _plan([take])
    assert not fits_plan(VOICE, annotate_plan(p,VOICE,[dict(take,**change)]),1024,512)


@pytest.mark.parametrize('samples,rate',[(24000*3-1,24000),(24000*30+1,24000),(24000*4,16000)])
def test_invalid_header_disqualifies_compact_icl(take,samples,rate):
    _write(take['sample_path'], samples, rate)
    assert not fits_plan(VOICE, _plan([take]),1024,512)


def test_truncated_or_missing_take_cannot_enable_compact(take):
    from pathlib import Path
    path=Path(take['sample_path'])
    p=_plan([take])
    path.write_bytes(path.read_bytes()[:-2])
    assert not fits_plan(VOICE,annotate_plan(p,VOICE,[take]),1024,512)
    path.unlink()
    assert not fits_plan(VOICE,annotate_plan(p,VOICE,[take]),1024,512)


@pytest.mark.parametrize('edit', [dict(id='other'),dict(parent_voice_id='other'),dict(style='furia'),
                                   dict(intensity=51),dict(transcript='Otra transcripción')])
def test_encoded_features_must_match_take_and_plan(take,edit):
    p=_plan([take])
    with pytest.raises(ValueError):
        validate_encoded_take(p,p['segments'][0],dict(take,**edit),50)


def test_neutral_and_inconsistent_bindings(take):
    p=_plan([take], 'Primera oración. Otra más.')
    assert fits_plan(VOICE,p,1024,512)
    assert not fits_plan(VOICE,p,56,51)
    for patch in [dict(style='calma'),dict(intensity=50),dict(seq=9)]:
        changed=deepcopy(p)
        changed['segments'][0].update(patch)
        assert not fits_plan(VOICE,changed,1024,512)
    p['style_reference_ids']={'99':'take-A'}
    assert not fits_plan(VOICE,p,1024,512)
