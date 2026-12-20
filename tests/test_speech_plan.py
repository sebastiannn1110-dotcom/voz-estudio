import json
from pathlib import Path
import pytest
from server.speech_plan import prepare_speech, SpeechPlanError, segment_spoken

CORPUS=json.loads((Path(__file__).resolve().parents[1]/'evaluation/tts_improvement/corpus.json').read_text('utf-8'))['cases']

@pytest.mark.parametrize('case',CORPUS,ids=lambda c:c['id'])
def test_fixed_development_corpus(case):
    if 'error' in case:
        with pytest.raises(SpeechPlanError) as exc:prepare_speech(case['text'],case.get('settings'))
        assert exc.value.code==case['error']
        return
    result=prepare_speech(case['text'],case.get('settings'))
    assert result['original_text']==case['text']
    assert ''.join(s['text'] for s in result['segments'])==result['spoken_text']
    if case.get('ambiguous'): assert not result['ready'] and result['ambiguities']
    else: assert result['ready'] and result['spoken_text']==case['expected']

def test_dictionary_is_scoped_and_non_cascading():
    entries=[dict(source='ALFRED',target='Álfred',enabled=True,language='es',scope='voice',voice_id='mine'),dict(source='Spotify',target='Espótifai',enabled=False)]
    text='ALFRED y MALFRED Spotify.'
    assert prepare_speech(text,entries=entries,voice={'id':'mine'})['spoken_text']=='Álfred y MALFRED Spotify.'
    assert prepare_speech(text,entries=entries,voice={'id':'other'})['spoken_text']==text
    spelled=[dict(source='CPU',target='CPU',mode='spell')]
    assert prepare_speech('CPU',entries=spelled)['spoken_text']=='ce pe u'

def test_ambiguity_choice_preserves_zeroes_and_currency():
    before=prepare_speech('$50 y 03/04')
    choices={a['id']:('COP' if a['kind']=='currency' else 'digits') for a in before['ambiguities']}
    result=prepare_speech('$50 y 03/04',{'ambiguity_choices':choices})
    assert result['ready'] and result['spoken_text']=='cincuenta pesos colombianos y cero tres barra cero cuatro'

def test_fragment_is_anchored_to_original_and_versioned():
    result=prepare_speech('Rionegro',{'reading_overrides':[dict(start=0,end=8,original='Rionegro',replacement='Río negro')]})
    assert result['spoken_text']=='Río negro' and result['original_text']=='Rionegro'
    with pytest.raises(SpeechPlanError):prepare_speech('Otro',{'reading_overrides':[dict(start=0,end=8,original='Rionegro',replacement='Río negro')]})
    assert prepare_speech('Hola',dictionary_version=1)['plan_sha256']!=prepare_speech('Hola',dictionary_version=2)['plan_sha256']

def test_long_new_text_preserves_every_character_and_order():
    text=' '.join(f'En la tarea {i}, Sebastián revisa los mensajes y no confirma la reserva sin comprobar cada dato.' for i in range(1,14))
    assert 200<=len(text.split())<=300
    result=prepare_speech(text)
    assert ''.join(s['text'] for s in result['segments'])==result['spoken_text']
    assert [s['seq'] for s in result['segments']]==list(range(len(result['segments'])))
    assert all(len(s['text'])<=260 and len(s['text'].split())<=35 for s in result['segments'])
    assert result['spoken_text'].count('no confirma')==13
    assert result['segments'][-1]['last_word']=='dato.'

def test_pauses_are_metadata_and_emotion_resets_per_request():
    plan=prepare_speech('[pausa=100ms]Hola.[pausa=500ms]Adiós.[pausa=200ms]')
    assert [s['pause_after_ms'] for s in plan['segments']]==[500,200]
    assert plan['segments'][0]['pause_before_ms']==100
    assert all('[' not in s['text'] for s in plan['segments'])
    with pytest.raises(SpeechPlanError):prepare_speech('[emocion=feliz]Hola.[/emocion]')
    assert prepare_speech('Hola.')['ready']

def test_does_not_split_abbreviation_or_indivisible_number():
    plan=prepare_speech(('Inicio. '*25)+'Dr. Sebastián pagó COP 125.500 al llegar.')
    assert not any(s['text'].rstrip().endswith('Dr.') for s in plan['segments'])
    assert any('ciento veinticinco mil quinientos pesos colombianos' in s['text'] for s in plan['segments'])
    with pytest.raises(SpeechPlanError):segment_spoken('a'*261)

def test_trace_mapping_covers_original_without_gaps():
    text='  No pagues COP 125.500. [pausa=500ms]Código 0042.  '
    p=prepare_speech(text)
    assert p['original_text']==text
    assert ''.join(text[m['original_start']:m['original_end']] for m in p['mapping'])==text
    assert ''.join(p['spoken_text'][m['spoken_start']:m['spoken_end']] for m in p['mapping'])==p['spoken_text']

@pytest.mark.parametrize('text,expected',[
    ('1 h y 21 h','una hora y veintiuna horas'),
    ('12:00 a. m.','doce de la medianoche'),
    ('12:00 p. m.','doce del mediodía'),
    ('1.000.000 COP','un millón de pesos colombianos'),
    ('1.000.000.000','mil millones'),
    ('1.000.000.000.000','un billón'),
    ('versión 1.02.3','versión uno punto cero dos punto tres'),
    ('10 ms','diez milisegundos'),
    ('HTML5 y 1e3','HTML5 y 1e3'),
    ('1,01','uno coma cero uno'),
    ('1,00','uno coma cero cero'),
    ('1,10','uno coma diez'),
    ('Dr. Sebastián y Sra. Ana','doctor Sebastián y señora Ana'),
])
def test_additional_semantic_review_cases(text,expected):
    assert prepare_speech(text)['spoken_text']==expected

def test_markdown_url_keeps_label_destination_and_terminal_punctuation():
    original='Mira [mi sitio](https://ejemplo.co/v1).'
    plan=prepare_speech(original)
    assert plan['original_text']==original
    assert plan['spoken_text']=='Mira mi sitio (enlace: https dos puntos barra barra ejemplo punto co barra v uno).'
    assert prepare_speech(original,{'reading_mode':'literal'})['spoken_text']==original

def test_pauses_with_whitespace_and_unicode_offsets():
    plan=prepare_speech('  [pausa=100ms]Hola.[pausa=500ms] [pausa=200ms]Adiós.[pausa=100ms]  ')
    assert ''.join(s['text'] for s in plan['segments'])=='  Hola. Adiós.  '
    assert plan['segments'][0]['pause_before_ms']==100
    assert [s['pause_after_ms'] for s in plan['segments']]==[700,100]
    text='🙂 Sebastián, código 0042.'
    p=prepare_speech(text)
    assert p['transformations'][0]['original']=='0042'
    assert text[p['transformations'][0]['start']:p['transformations'][0]['end']]=='0042'

@pytest.mark.parametrize('text,code',[('10-20 kg','ambiguous_range'),('<prosody rate="slow">Hola</prosody>','unsupported_markup')])
def test_unsupported_or_ambiguous_markup_never_reaches_engine(text,code):
    with pytest.raises(SpeechPlanError) as exc:prepare_speech(text)
    assert exc.value.code==code
