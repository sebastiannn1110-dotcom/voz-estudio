import json
from pathlib import Path

import pytest

from server.speech_plan import DEFAULTS, SpeechPlanError, prepare_speech
from server.quoted_emotions import CANONICAL_STYLES


STUDIO={**DEFAULTS,'interpret_quoted_emotions':True,'emotion_fallback':'reject'}


@pytest.mark.parametrize('label',[
    'versión instalada es ', 'versión actual es la ', 'versión disponible: ',
    'versión estable ', 'versión anterior es ', 'versión nueva: ', 'versión beta ',
    'versión:','versión es la ',
])
def test_contextual_studio_version_preserves_components_and_identifier(label):
    text='La '+label+'2.03.1 y el archivo se llama informe_2026.pdf.'
    plan=prepare_speech(text,STUDIO)
    assert plan['spoken_text']=='La '+label+'dos punto cero tres punto uno y el archivo se llama informe_2026.pdf.'
    assert ''.join(s['text'] for s in plan['segments'])==plan['spoken_text']
    assert plan['original_text']==text and plan['ready']


def test_version_label_does_not_capture_unrelated_quantities_or_change_literal_mode():
    assert prepare_speech('La versión actual del informe tiene 1.250 palabras.',STUDIO)['spoken_text']=='La versión actual del informe tiene mil doscientas cincuenta palabras.'
    original='La versión instalada es 2.3.1.'
    assert prepare_speech(original,{**STUDIO,'reading_mode':'literal'})['spoken_text']==original
    with pytest.raises(SpeechPlanError):prepare_speech(original)
    assert prepare_speech('versión 1.02.3')['spoken_text']=='versión uno punto cero dos punto tres'


@pytest.mark.parametrize('original,expected',[
    ('El recorrido va del 1.º al 3.º.','El recorrido va del primero al tercero.'),
    ('Llegó el 1.º y después el 3.º.','Llegó el primero y después el tercero.'),
    ('El 1.º que termine avisa.','El primero que termine avisa.'),
    ('El 1.º llegó a tiempo.','El primero llegó a tiempo.'),
    ('El 3.º es el correcto.','El tercero es el correcto.'),
    ('Estamos en el 1.º piso.','Estamos en el primer piso.'),
    ('Ganó el 3.º gran premio.','Ganó el tercer gran premio.'),
    ('Es la 1.ª etapa.','Es la primera etapa.'),
])
def test_studio_ordinals_distinguish_independent_and_adnominal_uses(original,expected):
    plan=prepare_speech(original,STUDIO)
    assert plan['spoken_text']==expected
    assert plan['original_text']==original and plan['ready']


def test_ordinal_change_does_not_modify_legacy_normalization():
    assert prepare_speech('Del 1.º al 3.º.')['spoken_text']=='Del primer al tercero.'


def test_currency_keeps_explicit_choice_and_the_corpus_resolves_it_deliberately():
    original='La compra suma $1.250.'
    before=prepare_speech(original,STUDIO,preview=True)
    assert not before['ready']
    currency=next(a for a in before['ambiguities'] if a['kind']=='currency')
    assert currency['selected'] is None
    plan=prepare_speech(original,{**STUDIO,'ambiguity_choices':{currency['id']:'COP'}},preview=True)
    assert plan['ready'] and plan['spoken_text']=='La compra suma mil doscientos cincuenta pesos colombianos.'


def test_expression_corpus_is_prepared_without_engine_or_persistent_references():
    cases=json.loads((Path(__file__).resolve().parents[1]/'evaluation/expresion_16/casos.json').read_text('utf-8'))
    assert len(cases)==100 and len({case['id'] for case in cases})==100
    references={style:[50,80] for style in CANONICAL_STYLES}
    for case in cases:
        plan=prepare_speech(case['text'],{**STUDIO,**case.get('settings',{})},engine_id='qwen_cpp',
                            voice={'id':'fixture-only'},preview=True,style_references=references)
        assert plan['ready'],case['id']
        assert plan['coverage']['exact_spoken_reconstruction'] is True,case['id']
        assert plan['coverage']['all_segments_planned'] is True,case['id']
        assert plan['coverage']['audio_content_verified'] is None,case['id']
        assert ''.join(s['text'] for s in plan['segments'])==plan['spoken_text'],case['id']
        assert ''.join(case['text'][m['original_start']:m['original_end']] for m in plan['mapping'])==case['text'],case['id']
        if 'esperado' in case:assert plan['spoken_text']==case['esperado'],case['id']
