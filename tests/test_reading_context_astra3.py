import pytest
from server.speech_plan import prepare_speech


@pytest.mark.parametrize('text,expected', [
    ('Ve a las 08:30 a mi casa.', 'Ve a las ocho y media de la mañana a mi casa.'),
    ('Ve a las 08:30 para montar.', 'Ve a las ocho y media de la mañana para montar.'),
    ('Es a las 3 p. m. ¿Vienes?', 'Es a las tres de la tarde. ¿Vienes?'),
    ('3:15 p. m. Mañana salgo.', 'tres y cuarto de la tarde. Mañana salgo.'),
    ('Hay 21 y 31.', 'Hay veintiuno y treinta y uno.'),
    ('Hay 21 canciones.', 'Hay veintiuna canciones.'),
    ('No[pausa=200ms]pagues.', 'No pagues.'),
    ('No[emocion=neutro]pagues[/emocion]mañana.', 'No pagues mañana.'),
    ('La caja dice [frágil].', 'La caja dice [frágil].'),
])
def test_words_are_not_absorbed_at_boundaries(text,expected):
    plan=prepare_speech(text)
    assert plan['spoken_text']==expected
    assert ''.join(s['text'] for s in plan['segments'])==expected


def test_context_separates_the_written_marks_and_pause_authorities():
    text='1. Traiga fruta, p. ej., piña…\n\n2. ¿Viene?[pausa=150ms]¡Sí!'
    plan=prepare_speech(text)
    cues=plan['prosody']
    kinds=[c['kind'] for c in cues]
    assert kinds.count('list_marker')==2 and kinds.count('comma')==2 and 'sentence' not in kinds
    assert {'question_open','question_end','exclamation_open','exclamation_end','ellipsis','paragraph'}<=set(kinds)
    assert [(c['kind'],c['duration_ms']) for c in cues if c['authority']=='assembler']==[('explicit_pause',150)]
    assert ''.join(text[t['original_start']:t['original_end']] for t in plan['tokens'])==text
    assert ''.join(plan['spoken_text'][t['spoken_start']:t['spoken_end']] for t in plan['tokens'])==plan['spoken_text']
    assert any(c['kind']=='comma' for c in prepare_speech('No, espere.')['prosody'])
    assert not any(c['kind']=='comma' for c in prepare_speech('No espere.')['prosody'])


def test_ambiguous_separator_can_be_resolved_inside_currency_and_unit():
    text='COP 1.234 y 1.234 kg.'
    settings={'number_format':'auto'}
    first=prepare_speech(text,settings)
    assert not first['ready'] and len(first['ambiguities'])==2
    settings['ambiguity_choices']={a['id']:'thousands' for a in first['ambiguities']}
    assert prepare_speech(text,settings)['spoken_text']=='mil doscientos treinta y cuatro pesos colombianos y mil doscientos treinta y cuatro kilogramos.'


def test_canonical_dictionary_matching_preserves_original_offsets_and_priority():
    text='Jose\u0301 María vio a José.'
    entries=[{'source':'José María','target':'Josemaría'}, {'source':'María','target':'Maríah','priority':5},
             {'source':'José','target':'Josué'}]
    plan=prepare_speech(text,entries=entries)
    assert plan['spoken_text']=='Josué Maríah vio a Josué.'
    assert [(e['original'],text[e['start']:e['end']]) for e in plan['transformations']]==[('Jose\u0301','Jose\u0301'),('María','María'),('José','José')]
    for priority in [-1,True,101]:
        with pytest.raises(ValueError):
            prepare_speech(text,entries=[{**entries[0],'priority':priority}])


def test_literal_protected_dots_do_not_announce_sentence_breaks_inside_identifiers():
    text='J. R. visita https://ejemplo.co a las 3 p. m., versión 1.2.3.'
    plan=prepare_speech(text,{'reading_mode':'literal'})
    assert plan['spoken_text']==text
    assert [c['start'] for c in plan['prosody'] if c['kind']=='sentence']==[len(text)-1]
