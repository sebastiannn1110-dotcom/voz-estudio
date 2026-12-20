"""Only explicit Colombian Studio calls should adopt the phone reading."""
import pytest
from server.speech_plan import prepare_speech

STUDIO={'interpret_quoted_emotions':True,'locale':'es-CO'}

@pytest.mark.parametrize('lead,numbers,spoken',[
    ('Puedes llamar al ','300 000 0000','tres cero cero cero cero cero cero cero cero cero'),
    ('Llama al ','+57 312 008 0900','más cinco siete tres uno dos cero cero ocho cero nueve cero cero'),
    ('Marque al ','601-234-0056','seis cero uno dos tres cuatro cero cero cinco seis'),
    ('Llámenos al ','1234567','uno dos tres cuatro cinco seis siete'),
    ('Llame al ','3102024031','tres uno cero dos cero dos cuatro cero tres uno'),
])
def test_colombian_number_is_one_identifier(lead,numbers,spoken):
    text=lead+numbers+' para continuar.'
    plan=prepare_speech(text,STUDIO)
    assert plan['spoken_text']==lead+spoken+' para continuar.'
    assert [x['original'] for x in plan['transformations'] if x['rule']=='phone_digits_co_v1']==[numbers]
    assert ''.join(s['text'] for s in plan['segments'])==plan['spoken_text']
    assert ''.join(text[t['original_start']:t['original_end']] for t in plan['tokens'])==text
    assert prepare_speech(text,{**STUDIO,'reading_mode':'literal'})['spoken_text']==text

@pytest.mark.parametrize('text',[
    'Puedes llamar al 21 de diciembre.', 'Hay 300 000 0000.', 'Llama al 30/01/2026.',
    'Llama al 321 098 7654 5.', 'Puedes llamar al 12345678.', 'Llama al 300\n000 0000.',
])
def test_non_phone_context_keeps_existing_rules(text):
    assert all(t['rule']!='phone_digits_co_v1' for t in prepare_speech(text,STUDIO)['transformations'])

def test_original_mode_preserved():
    text='Puedes llamar al 300 000 0000 para esta demostración ficticia.'
    assert prepare_speech(text)['spoken_text']=='Puedes llamar al trescientos cero cero cero cero cero cero cero para esta demostración ficticia.'
