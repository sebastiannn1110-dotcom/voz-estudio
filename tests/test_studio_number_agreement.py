"""Studio v4 agreement fixes and explicit compatibility with the legacy route."""
import pytest

from server.speech_plan import prepare_speech


STUDIO = {'interpret_quoted_emotions': True}


@pytest.mark.parametrize('text,studio,legacy', [
    ('Hay 21 cajas.', 'Hay veintiuna cajas.', 'Hay veintiún cajas.'),
    ('Hay 200 cajas.', 'Hay doscientas cajas.', 'Hay doscientos cajas.'),
    ('-3–-1 kg', 'menos tres a menos un kilogramo', 'menos tres a menos uno kilogramos'),
    ('Queda 1 caja.', 'Queda una caja.', 'Queda un caja.'),
    ('Hay 221 CAJAS.', 'Hay doscientas veintiuna CAJAS.', 'Hay doscientos veintiún CAJAS.'),
    ('-3—-1 h', 'menos tres a menos una hora', 'menos tres a menos uno horas'),
    ('21–31 h', 'veintiuna a treinta y una horas', 'veintiuno a treinta y uno horas'),
    ('21–31 kg', 'veintiuno a treinta y un kilogramos', 'veintiuno a treinta y uno kilogramos'),
    ('2–1 kg', 'dos a un kilogramo', 'dos a uno kilogramos'),
])
def test_agreement_is_corrected_only_in_explicit_studio_mode(text, studio, legacy):
    current = prepare_speech(text, STUDIO)
    historical = prepare_speech(text)
    assert current['spoken_text'] == studio
    assert historical['spoken_text'] == legacy
    assert current['versions']['normalizer'] == 'tts-es-4'
    assert historical['versions']['normalizer'] == 'tts-es-2'
    for result in (current, historical):
        assert result['original_text'] == text
        assert ''.join(segment['text'] for segment in result['segments']) == result['spoken_text']
        assert ''.join(text[token['original_start']:token['original_end']] for token in result['tokens']) == text


@pytest.mark.parametrize('text,expected', [
    ('Hay 21 casos.', 'Hay veintiún casos.'),
    ('Hay 200 casos.', 'Hay doscientos casos.'),
    ('Hay 21 y 31.', 'Hay veintiuno y treinta y uno.'),
    ('Hay 21 canciones.', 'Hay veintiuna canciones.'),
    ('1–2 kg', 'uno a dos kilogramos'),
    ('-3–-2 kg', 'menos tres a menos dos kilogramos'),
    ('-1 kg', 'menos un kilogramo'),
    ('-1 h', 'menos una hora'),
])
def test_nearby_number_meanings_remain_unchanged(text, expected):
    assert prepare_speech(text, STUDIO)['spoken_text'] == expected
    assert prepare_speech(text)['spoken_text'] == expected


def test_literal_mode_preserves_original_numbers_and_units():
    text = 'Hay 21 cajas y 200 cajas; rango -3–-1 kg.'
    assert prepare_speech(text, {**STUDIO, 'reading_mode': 'literal'})['spoken_text'] == text


def test_style_bank_availability_does_not_activate_new_number_rules():
    text = 'Hay 21 cajas.'
    result = prepare_speech(text, engine_id='qwen_cpp', style_references={'calma': [50]})
    assert result['spoken_text'] == 'Hay veintiún cajas.'
    assert result['versions']['normalizer'] == 'tts-es-2'
