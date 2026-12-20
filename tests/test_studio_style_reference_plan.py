"""Deterministic reference selection; no model, audio or server is started."""
import pytest

from server.quoted_emotions import CANONICAL_STYLES
from server.speech_plan import SpeechPlanError, prepare_speech


STUDIO = {'interpret_quoted_emotions': True}


def plan(text, references=None, engine='qwen_cpp', preview=False, **settings):
    return prepare_speech(text, {**STUDIO, **settings}, engine_id=engine,
                          preview=preview, style_references=references)


@pytest.mark.parametrize('style', CANONICAL_STYLES)
def test_each_canonical_style_selects_only_an_existing_reference(style):
    result = plan(f'Conserva la llave "{style} intensidad=70". Continúa.', {style: [70]})
    first, second = result['segments']
    assert result['ready']
    assert result['spoken_text'] == 'Conserva la llave. Continúa.'
    assert (first['style'], first['intensity']) == (style, 70)
    assert (second['style'], second['intensity']) == ('neutral', None)
    assert first['acoustic_method'] == 'style_reference'
    assert result['capabilities']['style_intensities'] == {style: [70]}
    assert result['capabilities']['human_emotion_verified'] is False


@pytest.mark.parametrize('engine', ['qwen', 'qwen_cpp'])
def test_default_intensity_uses_nearest_available_to_fifty_with_lower_tie(engine):
    result = plan('Respira «calma». Sigue.', {'calma': [80, 60, 40, 40]}, engine=engine)
    assert result['segments'][0]['requested_intensity'] is None
    assert result['segments'][0]['intensity'] == 40
    assert result['capabilities']['style_intensities'] == {'calma': [40, 60, 80]}


def test_explicit_intensity_never_rounds_or_interpolates():
    result = plan('Respira «calma:70».', {'calma': [50, 80]}, preview=True)
    assert not result['ready']
    assert result['segments'][0]['style'] is None
    assert result['segments'][0]['intensity'] is None
    assert result['generation_blockers'][0]['available_intensities'] == [50, 80]
    with pytest.raises(SpeechPlanError, match='intensidad 70') as exc:
        plan('Respira «calma:70».', {'calma': [50, 80]})
    assert exc.value.code == 'unsupported_style'


@pytest.mark.parametrize('references,engine', [(None, 'qwen_cpp'), ({}, 'qwen_cpp'),
                                            ({'calma': [50]}, 'piper')])
def test_missing_reference_or_engine_route_stays_blocked(references, engine):
    result = plan('Respira «calma».', references, engine=engine, preview=True)
    assert not result['ready']
    assert result['capabilities']['styles'] == ['neutral']
    assert result['generation_blockers'][0]['code'] == 'unsupported_style'


def test_explicit_neutral_fallback_retains_requested_metadata_and_supported_fragments():
    result = plan('Respira «calma:30». Grita «furia:80».', {'calma': [30]}, emotion_fallback='neutral')
    assert result['ready']
    assert [(s['style'], s['intensity']) for s in result['segments']] == [('calma', 30), ('neutral', None)]
    assert result['segments'][1]['requested_style'] == 'furia'
    assert result['segments'][1]['requested_intensity'] == 80
    assert result['warnings']


def test_blocks_inside_a_sentence_do_not_leak_into_adjacent_fragments():
    text = 'Antes [emocion=calma intensidad=30]respira[/emocion] después [emocion=furia intensidad=80]alto[/emocion].'
    result = plan(text, {'calma': [30], 'furia': [80]}, commands_enabled=False)
    assert result['original_text'] == text
    assert result['spoken_text'] == 'Antes respira después alto.'
    assert [(s['text'].strip(), s['style'], s['intensity']) for s in result['segments']] == [
        ('Antes', 'neutral', None), ('respira', 'calma', 30), ('después', 'neutral', None),
        ('alto.', 'furia', 80)]
    assert ''.join(s['text'] for s in result['segments']) == result['spoken_text']


def test_block_across_sentences_and_pause_keeps_style_and_resets_after_close():
    text = '[emocion=miedo intensidad=80]Uno.[pausa=150ms]Dos.[/emocion] Tres.'
    result = plan(text, {'miedo': [80]})
    assert [s['style'] for s in result['segments']] == ['miedo', 'miedo', 'neutral']
    assert [s['intensity'] for s in result['segments']] == [80, 80, None]
    assert sum(s['pause_after_ms'] for s in result['segments']) == 150


@pytest.mark.parametrize('tag', ['"narración cinematográfica intensidad=65"',
                               '«NARRACIÓN_CINEMATOGRÁFICA:65»',
                               '“narración cinematográfica:65”'])
def test_unicode_aliases_and_original_coordinates(tag):
    text = f'🙂 El cofre está aquí {tag}. No lo abras.'
    result = plan(text, {'narracion_cinematografica': [65]})
    marker = result['sentences'][0]['markers'][0]
    assert text[marker['start']:marker['end']] == tag
    assert result['original_text'] == text
    assert result['spoken_text'] == '🙂 El cofre está aquí. No lo abras.'
    assert result['segments'][0]['style'] == 'narracion_cinematografica'


def test_narration_block_accepts_spaces_accents_and_canonical_underscore():
    for label in ('narración cinematográfica', 'narracion_cinematografica'):
        result = plan(f'[emocion={label} intensidad=65]Llegó.[/emocion]', {'narracion_cinematografica': [65]})
        assert result['segments'][0]['style'] == 'narracion_cinematografica'


@pytest.mark.parametrize('value', ['0', '101', '-1', '50.5', 'mucho', ''])
def test_invalid_postfix_intensity_is_a_visible_error(value):
    with pytest.raises(SpeechPlanError) as exc:
        plan(f'Respira «calma intensidad={value}».', {'calma': [50]}, preview=True)
    assert exc.value.code == 'invalid_intensity'


def test_conflicting_explicit_intensities_are_not_silently_selected():
    with pytest.raises(SpeechPlanError) as exc:
        plan('Respira «calma:30» «calma:70».', {'calma': [30, 70]})
    assert exc.value.code == 'conflicting_intensity'


@pytest.mark.parametrize('text', ['«calma» Respira.', '  "alegría intensidad=70" Sigue.', '🙂 «miedo».'])
def test_initial_known_quoted_label_is_not_spoken_or_assigned_an_inferred_scope(text):
    with pytest.raises(SpeechPlanError) as exc:
        plan(text, {'calma': [50], 'alegria': [70], 'miedo': [50]}, preview=True)
    assert exc.value.code == 'orphan_emotion'


def test_emocion_and_entusiasmo_remain_distinct_bank_keys():
    result = plan('Llegó «emoción». Salió «entusiasmo».', {'emocion': [30], 'entusiasmo': [70]})
    assert [(s['style'], s['intensity']) for s in result['segments']] == [('emocion', 30), ('entusiasmo', 70)]


def test_disabled_quotes_and_unknown_labels_remain_spoken_text():
    text = 'Respira «calma:70». Después «misterioso».'
    result = plan(text, {'calma': [70]}, interpret_quoted_emotions=False, reading_mode='literal')
    assert result['spoken_text'] == text
    assert all(s['style'] == 'neutral' for s in result['segments'])
    assert plan('Después «misterioso».', {})['spoken_text'] == 'Después «misterioso».'


@pytest.mark.parametrize('references', [[], {'desconocido': [50]}, {'calma': '50'},
                                       {'calma': [True]}, {'calma': [0]}, {'calma': [101]}, {'calma': [50.0]}])
def test_invalid_reference_availability_is_rejected(references):
    with pytest.raises(SpeechPlanError) as exc:
        plan('Texto.', references)
    assert exc.value.code == 'invalid_style_references'


def test_selected_intensity_changes_plan_identity_and_legacy_remains_opt_in():
    text = 'Respira «calma».'
    assert plan(text, {'calma': [30]})['plan_sha256'] != plan(text, {'calma': [70]})['plan_sha256']
    legacy = prepare_speech(text)
    assert legacy['spoken_text'] == text
    assert legacy['versions']['normalizer'] == 'tts-es-2'
    assert 'sentences' not in legacy
    # Server-side bank availability alone must never activate the Studio syntax.
    with_bank = prepare_speech(text, engine_id='qwen_cpp', style_references={'calma': [50]})
    assert with_bank['spoken_text'] == legacy['spoken_text']
    assert with_bank['plan_sha256'] == legacy['plan_sha256']
