import pytest
from server.speech_plan import prepare_speech, SpeechPlanError


STUDIO={'interpret_quoted_emotions':True}


def preview(text,**options):
    return prepare_speech(text,{**STUDIO,**options},engine_id='qwen_cpp',preview=True)


def test_postfix_on_either_side_of_terminal_and_exact_unicode_offsets():
    for original in ('🙂 Ganó el tesoro “EMOCIÓN”. Volvió.', '🙂 Ganó el tesoro. “EMOCIÓN” Volvió.'):
        plan=preview(original)
        assert plan['spoken_text']=='🙂 Ganó el tesoro. Volvió.'
        first,second=plan['sentences']
        # Studio v4 gives emoción its own bank key instead of aliasing entusiasmo.
        assert [s['requested_style'] for s in (first,second)]==['emocion','neutral']
        assert first['effective_style'] is None and second['effective_style']=='neutral'
        marker=first['markers'][0]
        assert original[marker['start']:marker['end']]=='“EMOCIÓN”'
        assert '🙂 Ganó el tesoro' in original[first['original_start']:first['original_end']]
        assert original[second['original_start']:second['original_end']]=='Volvió.'
        assert [s['sentence_seq'] for s in plan['segments']]==[0,1]
        assert ''.join(s['text'] for s in plan['segments'])==plan['spoken_text']
        assert not plan['ready'] and plan['generation_blockers'][0]['code']=='unsupported_style'


def test_incompatible_engine_requires_explicit_neutral_for_this_request():
    original='Baja la voz «ira». Respira "serenidad".'
    with pytest.raises(SpeechPlanError) as err:
        prepare_speech(original,STUDIO)
    assert err.value.code=='unsupported_style'
    plan=prepare_speech(original,{**STUDIO,'emotion_fallback':'neutral'})
    assert plan['ready'] and plan['original_text']==original and plan['spoken_text']=='Baja la voz. Respira.'
    assert [s['requested_style'] for s in plan['segments']]==['furia','calma']
    assert all(s['style']=='neutral' and s['pause_after_ms']==0 for s in plan['segments'])
    assert plan['plan_sha256']!=prepare_speech(original.replace('ira','tristeza'),{**STUDIO,'emotion_fallback':'neutral'})['plan_sha256']
    assert not preview(original)['ready']


@pytest.mark.parametrize('text,code',[
    ('  "alegría"','orphan_emotion'),
    ('¡Bien! «alegre» “ira”','conflicting_emotion'),
    ('Había un mapa «calma”. Sigue hasta el final.','unclosed_quote'),
])
def test_invalid_marker_returns_actionable_error(text,code):
    with pytest.raises(SpeechPlanError) as err:preview(text)
    assert err.value.code==code


def test_literal_quotes_escapes_and_disjoint_contexts():
    text='La "alegría" nos ayuda. Dijo: «El tesoro». Aprendió la palabra \\"tristeza\\".'
    plan=preview(text)
    assert plan['spoken_text']=='La "alegría" nos ayuda. Dijo: «El tesoro». Aprendió la palabra tristeza.'
    assert all(not s['markers'] for s in plan['sentences'])
    assert plan['ready']
    assert preview('¡Sí! «triste»',interpret_quoted_emotions=False)['spoken_text']=='¡Sí! «triste»'
    assert prepare_speech('¡Sí! «triste»')['versions']['normalizer']=='tts-es-2'
    assert prepare_speech('¡Sí! «triste»')['spoken_text']=='¡Sí! «triste»'


def test_periods_in_data_and_paragraphs_do_not_merge_scopes():
    text='La Dra. Peña consultó la versión 3.1.2 «sorpresa».\n\nLuego sonrió.'
    plan=preview(text)
    assert [(s['text'],s['requested_style']) for s in plan['sentences']]==[
        ('La doctora Peña consultó la versión tres punto uno punto dos.','sorpresa'),('Luego sonrió.','neutral')]
    assert all(part['pause_after_ms']==0 for part in plan['segments'])


def test_explicit_pause_inside_one_emotional_sentence_keeps_both_segments_scoped():
    plan=preview('No[pausa=150ms]sigas «furia». Espera.')
    assert [s['requested_style'] for s in plan['segments']]==['furia','furia','neutral']
    assert [s['pause_after_ms'] for s in plan['segments']]==[150,0,0]


def test_quotation_does_not_swallow_a_following_sentence_after_a_clock_abbreviation():
    plan=preview('Llegó a las 3 p. m. “calma” ¿Entró?')
    assert plan['spoken_text']=='Llegó a las tres de la tarde. ¿Entró?'
    assert [s['requested_style'] for s in plan['sentences']]==['calma','neutral']


def test_apostrophes_measurements_and_extra_marker_spacing():
    text='O’Connor contó tres cajas de 24". ¡Bien! ‘alegría’ Luego salió "calma"  .'
    plan=preview(text)
    assert plan['spoken_text'].startswith('O’Connor contó tres cajas de veinticuatro".')
    assert plan['spoken_text'].endswith('¡Bien! Luego salió.')
    assert [s['requested_style'] for s in plan['sentences']]==['neutral','alegria','calma']
