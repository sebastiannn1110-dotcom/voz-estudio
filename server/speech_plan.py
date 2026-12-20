"""Deterministic, loss-auditable speech preparation. No model or network calls.

Offsets are Python Unicode code points. Every replacement maps back to original;
segment offsets address spoken_text. Decimal digits never pass through float.
"""
import hashlib
import re
import unicodedata
from datetime import date
from decimal import Decimal
from server.audio_processing import pronounce, ABBREVIATIONS
from server.reading_context import lexical_tokens, punctuation_cues
from server.quoted_emotions import (ALIASES, CANONICAL_STYLES, SpeechPlanError,
                                    alias_key, quote_annotations, sentence_plan)

VERSION = 'tts-es-2'
SEGMENT_VERSION = 'coverage-2'
STUDIO_VERSION = 'tts-es-4'
STUDIO_SEGMENT_VERSION = 'coverage-4'
STUDIO_KEYS = {'interpret_quoted_emotions','emotion_fallback'}
READING_KEYS = {'reading_mode','locale','number_format','date_order','time_format',
                'commands_enabled','style','ambiguity_choices','reading_overrides','apply_dictionary'} | STUDIO_KEYS
DEFAULTS = dict(reading_mode='natural',locale='es-CO',number_format='es-CO',
                date_order='DMY',time_format='12',commands_enabled=False,style='neutral',apply_dictionary=True)
ONES = ['cero','uno','dos','tres','cuatro','cinco','seis','siete','ocho','nueve',
        'diez','once','doce','trece','catorce','quince','dieciséis','diecisiete','dieciocho','diecinueve',
        'veinte','veintiuno','veintidós','veintitrés','veinticuatro','veinticinco','veintiséis','veintisiete','veintiocho','veintinueve']
TENS = ['','','','treinta','cuarenta','cincuenta','sesenta','setenta','ochenta','noventa']
HUNDREDS = ['','ciento','doscientos','trescientos','cuatrocientos','quinientos','seiscientos','setecientos','ochocientos','novecientos']
MONTHS = ['','enero','febrero','marzo','abril','mayo','junio','julio','agosto','septiembre','octubre','noviembre','diciembre']
FEMININE = set('persona personas mesa mesas hora horas tarea tareas reserva reservas llamada llamadas página páginas unidad unidades muestra muestras palabra palabras'.split())
# Explicit lexical additions for Studio; the historical normalizer stays stable.
STUDIO_FEMININE = {'caja','cajas'}
UNITS = {'kg':('kilogramo','kilogramos'),'g':('gramo','gramos'),'mg':('miligramo','miligramos'),
         'km':('kilómetro','kilómetros'),'m':('metro','metros'),'cm':('centímetro','centímetros'),
         'mm':('milímetro','milímetros'),'l':('litro','litros'),'L':('litro','litros'),'ml':('mililitro','mililitros'),'ms':('milisegundo','milisegundos'),
         's':('segundo','segundos'),'min':('minuto','minutos'),'h':('hora','horas'),
         '°C':('grado Celsius','grados Celsius'),'°F':('grado Fahrenheit','grados Fahrenheit'),
         'km/h':('kilómetro por hora','kilómetros por hora'),'m²':('metro cuadrado','metros cuadrados')}
CURRENCIES = {'COP':('peso colombiano','pesos colombianos'),'USD':('dólar estadounidense','dólares estadounidenses'),
              'EUR':('euro','euros'),'GBP':('libra esterlina','libras esterlinas')}
LETTERS = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', ['a','be','ce','de','e','efe','ge','hache','i','jota','ka','ele','eme','ene','o','pe','cu','erre','ese','te','u','uve','doble uve','equis','ye','zeta']))
LETTERS['Ñ'] = 'eñe'
STYLES = ALIASES
NUM = r'[+−-]?\d+(?:[.,]\d+)*'


def following_gender(word, *, studio=False):
    if not word:
        return None
    word = word.casefold()
    if studio and word in STUDIO_FEMININE:
        return 'f'
    if word in {'y','o','u','e','a','de','del','en','con','sin','por','para','que','entre',
                'más','menos','antes','después','hoy','ayer','mañana','aquí','allí','veces'}:
        return 'f' if word == 'veces' else None
    if word in FEMININE or word in {'mujer','mujeres','flor','flores','luz','luces',
                                    'voz','voces','mano','manos','vez'}:
        return 'f'
    if word.endswith(('ción','ciones','sión','siones','dad','dades','tud','tudes')):
        return 'f'
    return 'm'

def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

def plain(value):
    return ''.join(c for c in unicodedata.normalize('NFD',value.casefold()) if not unicodedata.combining(c))

def integer(n, gender=None):
    if n < 0: return 'menos '+integer(-n,gender)
    if n >= 10**15: raise SpeechPlanError('number_range','Cantidad demasiado grande: elija una lectura por dígitos.')
    if n < 30: result=ONES[n]
    elif n < 100: result=TENS[n//10]+(' y '+ONES[n%10] if n%10 else '')
    elif n == 100: result='cien'
    elif n < 1000:
        h=HUNDREDS[n//100]
        if gender=='f': h=h.replace('ientos','ientas')
        result=h+(' '+integer(n%100,gender) if n%100 else '')
    elif n < 10**6:
        result=('mil' if n//1000==1 else integer(n//1000,gender or 'm')+' mil')+(' '+integer(n%1000,gender) if n%1000 else '')
    elif n < 10**12:
        result=('un millón' if n//10**6==1 else integer(n//10**6,'m')+' millones')+(' '+integer(n%10**6,gender) if n%10**6 else '')
    else:
        result=('un billón' if n//10**12==1 else integer(n//10**12,'m')+' billones')+(' '+integer(n%10**12,gender) if n%10**12 else '')
    if gender=='m': result=re.sub(r'veintiuno$','veintiún',result);result=re.sub(r'(?<!\w)uno$','un',result)
    if gender=='f': result=re.sub(r'veintiuno$','veintiuna',result);result=re.sub(r'(?<!\w)uno$','una',result)
    return result

def digits(value):
    symbols={'+':'más','-':'guion','−':'menos','.':'punto',',':'coma','/':'barra'}
    return ' '.join(ONES[int(c)] if c.isdecimal() else symbols.get(c,c) for c in value if not c.isspace())

def number(raw, config, gender=None, choice=None):
    sign='menos ' if raw.startswith(('-','−')) else 'más ' if raw.startswith('+') else ''
    raw=raw.lstrip('+-−')
    fmt=choice or config['number_format']
    if fmt=='auto' and re.fullmatch(r'\d{1,3}[.,]\d{3}',raw):raise SpeechPlanError('ambiguous_number','Elija separadores numéricos o corrija este fragmento en la vista previa.')
    if fmt=='digits': return sign+digits(raw),None
    if fmt=='decimal':
        if raw.count('.')+raw.count(',')!=1: raise SpeechPlanError('invalid_number','La lectura decimal necesita un separador.')
        whole,fraction=re.split('[.,]',raw)
    else:
        decimal,group=('.',',') if fmt=='en-US' else (',','.')
        if fmt=='thousands': group='.' if '.' in raw else ',';decimal='!'
        if raw.count(decimal)>1: raise SpeechPlanError('invalid_number','Separadores decimales no válidos.')
        parts=raw.split(decimal)
        whole,fraction=parts[0],parts[1] if len(parts)==2 else None
        if group in whole:
            if not re.fullmatch(r'\d{1,3}(?:'+re.escape(group)+r'\d{3})+',whole):
                raise SpeechPlanError('ambiguous_number','Agrupación numérica ambigua: cambie el formato o corrija este fragmento.')
            whole=whole.replace(group,'')
        if fraction is not None and not fraction.isdigit(): raise SpeechPlanError('invalid_number','Fracción decimal no válida.')
    if len(whole.lstrip('0'))>15: raise SpeechPlanError('number_range','Cantidad demasiado grande. Indique una lectura por fragmento.')
    if len(whole)>1 and whole[0]=='0':
        result=digits(whole)
        if fraction is not None:result+=' coma '+digits(fraction)
        return sign+result,Decimal(('-' if sign=='menos ' else '')+whole+('.'+fraction if fraction is not None else ''))
    result=integer(int(whole),gender if fraction is None else None)
    if fraction is not None:
        result+=' coma '+(integer(int(fraction)) if len(fraction)<=2 and not fraction.startswith('0') else digits(fraction))
    value=Decimal(('-' if sign=='menos ' else '')+whole+('.'+fraction if fraction is not None else ''))
    return sign+result,value

def validate_reading_settings(settings):
    c={**DEFAULTS,**{k:v for k,v in (settings or {}).items() if k in READING_KEYS}}
    if STUDIO_KEYS.intersection(c):
        c.setdefault('interpret_quoted_emotions',True)
        c.setdefault('emotion_fallback','reject')
        if not isinstance(c['interpret_quoted_emotions'],bool) or c['emotion_fallback'] not in ('reject','neutral'):
            raise SpeechPlanError('invalid_reading_setting','Revise la interpretación de comillas y la elección de lectura neutra.')
    allowed={'reading_mode':('natural','literal'),'locale':('es-CO','es-ES','es-MX','en-US'),
             'number_format':('es-CO','en-US','auto'),'date_order':('DMY','MDY'), 'time_format':('12','24')}
    for key,values in allowed.items():
        if c[key] not in values: raise SpeechPlanError('invalid_reading_setting',f'Configuración no válida: {key}.')
    for key in ('commands_enabled','apply_dictionary'):
        if not isinstance(c[key],bool): raise SpeechPlanError('invalid_reading_setting',f'{key} debe ser booleano.')
    if not isinstance(c['style'],str) or alias_key(c['style']) not in STYLES:
        raise SpeechPlanError('invalid_command','Estilo desconocido.')
    c['style']=STYLES[alias_key(c['style'])]
    if not isinstance(c.get('ambiguity_choices',{}),dict): raise SpeechPlanError('invalid_reading_setting','Opciones de ambigüedad inválidas.')
    return c

def dictionary_entries(entries, locale, voice_id=None):
    if not isinstance(entries,list) or len(entries)>50: raise ValueError('Use hasta 50 pronunciaciones.')
    active={};seen=set()
    for e in entries:
        if not isinstance(e,dict): raise ValueError('Entrada de diccionario inválida.')
        pronounce('',[e])  # Retain existing protection against negations/digits.
        if not isinstance(e.get('enabled',True),bool): raise ValueError('Activación inválida.')
        if e.get('scope','all') not in ('all','voice'): raise ValueError('Ámbito: all o voice.')
        lang=e.get('language','es')
        if lang not in ('es','es-CO','es-ES','es-MX','en','en-US','all'): raise ValueError('Idioma de diccionario no admitido.')
        mode=e.get('mode','word')
        if mode not in ('word','spell','expand'): raise ValueError('Modo de sigla no admitido.')
        if e.get('scope')=='voice' and not (isinstance(e.get('voice_id'),str) and e['voice_id']): raise ValueError('Seleccione la voz del ámbito.')
        source=unicodedata.normalize('NFC',e['source'].strip()).casefold()
        scope=(source,lang,e.get('voice_id') if e.get('scope')=='voice' else None)
        if scope in seen: raise ValueError('Entrada duplicada para el mismo idioma y voz.')
        seen.add(scope)
        if not e.get('enabled',True) or lang not in ('all',locale,locale.split('-')[0]): continue
        if e.get('scope')=='voice' and e.get('voice_id')!=voice_id: continue
        target=e['target']
        if mode=='spell':
            if any(ch.upper() not in LETTERS for ch in e['source'] if ch!=' '): raise ValueError('Deletreo de siglas: use letras A–Z.')
            target=' '.join(LETTERS[ch.upper()] for ch in e['source'] if ch!=' ')
        rank=(e.get('priority',0),e.get('scope')=='voice',lang==locale,lang!='all')
        if source not in active or rank>active[source][0]:
            active[source]=(rank,{**e,'target':target})
    return [entry for _,entry in active.values()]

def segment_spoken(text, protected=(), pauses=None, max_chars=260, max_words=35, no_break_after=()):
    """Keep all whitespace; prefer clauses. Reject an overlong indivisible atom."""
    if not text.strip(): raise SpeechPlanError('empty_speech','No queda texto para pronunciar.')
    normalized={}
    for pos,ms in sorted((pauses or {}).items()):
        if not text[:pos].strip():pos=0
        elif not text[pos:].strip():pos=len(text)
        previous=max(normalized,default=pos)
        if previous<pos and not text[previous:pos].strip():pos=previous
        normalized[pos]=normalized.get(pos,0)+ms
    pauses=normalized
    legal=[]
    for m in re.finditer(r'\s+',text):
        p=m.end()
        if m.start() in no_break_after or any(a<p<b for a,b in protected): continue
        token_match=re.search(r'\S+$',text[max(0,m.start()-max_chars):m.start()])
        token=token_match[0] if token_match else ''
        bare=token.rstrip('”\'"»)]}')
        if bare.endswith('.') and (bare[:-1].casefold() in ABBREVIATIONS or re.fullmatch(r'(?:[^\W\d_]\.)+',bare)): continue
        if re.search(r'(?:\r\n|\r(?!\n)|\n)[ \t]*(?:\r\n|[\r\n])',m[0]):
            rank=4
        elif '\n' in m[0] or '\r' in m[0]:
            rank=3
        elif bare.endswith(('.','!','?','…')):
            rank=2
        else:
            rank=1 if bare.endswith((',',';',':')) else 0
        legal.append((p,rank))
    legal.extend((p,3) for p in pauses if 0<p<len(text))
    legal.append((len(text),3));legal=sorted(set(legal))
    result=[];start=0
    while start<len(text):
        forced=min((p for p in pauses if p>start),default=len(text))
        candidates=[(p,rank) for p,rank in legal if start<p<=forced and p-start<=max_chars and len(text[start:p].split())<=max_words and text[start:p].strip()]
        if not candidates: raise SpeechPlanError('segment_too_long','Un fragmento indivisible supera el límite seguro. Añada una pausa o una lectura más corta sin cambiar el significado.')
        if any(p==forced for p,_ in candidates):
            end=forced
        else:
            # Avoid a one-word introduction when a complete nearby clause fits.
            substantial=[item for item in candidates if len(text[start:item[0]].split())>=min(6,max_words)]
            end=max(substantial or candidates,key=lambda item:(item[1],item[0]))[0]
        value=text[start:end]
        result.append({'seq':len(result),'start':start,'end':end,'text':value,'text_sha256':digest(value),
                       'first_word':value.split()[0],'last_word':value.split()[-1],
                       'pause_after_ms':pauses.get(end,0),'style':'neutral'})
        start=end
    if pauses.get(0):result[0]['pause_before_ms']=pauses[0]
    if ''.join(s['text'] for s in result)!=text: raise SpeechPlanError('segment_coverage','La segmentación no conserva todo el texto.')
    return result

def reference_intensities(style_references,engine_id):
    """Availability supplied by the server after validating its reference bank.

    This map is not evidence of perceptual accuracy and contains no model paths.
    The planner never invents references or interpolates their intensities.
    """
    if style_references is None:
        return {}
    if not isinstance(style_references,dict):
        raise SpeechPlanError('invalid_style_references','El banco de estilos debe ser un objeto de intensidades disponibles.')
    available={}
    for style,values in style_references.items():
        if style not in CANONICAL_STYLES or not isinstance(values,list) or len(values)>100:
            raise SpeechPlanError('invalid_style_references','Estilo o lista de intensidades no válidos en el banco de referencias.')
        if any(type(value) is not int or not 1<=value<=100 for value in values):
            raise SpeechPlanError('invalid_style_references','Las intensidades de referencia deben ser enteros de 1 a 100.')
        if values:
            available[style]=sorted(set(values))
    return available if engine_id in ('qwen','qwen_cpp') else {}


def prepare_speech(text,settings=None,entries=None,dictionary_version=0,engine_id='piper',voice=None,*,preview=False,style_references=None):
    if not isinstance(text,str) or not text.strip() or len(text)>5000: raise SpeechPlanError('invalid_text','Use entre 1 y 5000 caracteres.')
    if re.search(r'</?(?:speak|prosody|phoneme|break|emphasis)\b',text,re.I):raise SpeechPlanError('unsupported_markup','Esta voz no admite SSML. Quite las etiquetas explícitamente o use los comandos de lectura de la aplicación.')
    studio_reading=bool(STUDIO_KEYS.intersection(settings or {}))
    c=validate_reading_settings(settings)
    if studio_reading:
        c.setdefault('interpret_quoted_emotions',True)
        c.setdefault('emotion_fallback','reject')
    available_references=reference_intensities(style_references,engine_id)
    edits=[];occupied=[];ambiguities=[];warnings=[];pause_orig={};commands=[]
    def free(a,b): return not any(a<y and b>x for x,y in occupied)
    def edit(a,b,replacement,rule,**extra):
        if not free(a,b): return False
        edits.append(dict(start=a,end=b,original=text[a:b],replacement=replacement,rule=rule,**extra));occupied.append((a,b));return True
    def choose(a,b,kind,choices,default=None):
        ident=f'{kind}:{a}:{b}'
        selected=c.get('ambiguity_choices',{}).get(ident,default)
        if selected is not None and selected not in choices: raise SpeechPlanError('invalid_choice','La opción de lectura ya no corresponde al fragmento.')
        ambiguities.append(dict(id=ident,start=a,end=b,original=text[a:b],kind=kind,
                                choices=[dict(id=k,label=v) for k,v in choices.items()],selected=selected,resolved=selected is not None))
        return selected
    class ChoiceNeeded(Exception):
        pass

    def contextual_number(match, group=0, gender=None):
        raw=match[group]
        simple=re.fullmatch(r'[+−-]?(\d+)([.,])(\d+)',raw)
        if not simple:
            return number(raw,c,gender)
        left,separator,right=simple.groups()
        could_group=len(left)<=3 and len(right)==3
        locale_decimal='.' if c['number_format']=='en-US' else ','
        if not could_group and (separator==locale_decimal or c['number_format']=='auto'):
            return number(raw,c,gender,'decimal')
        choices={'decimal':'Decimal','digits':'Dígitos y separador'}
        if could_group:choices={'thousands':'Miles',**choices}
        default=None if c['number_format']=='auto' or not could_group else ('decimal' if separator==locale_decimal else 'thousands')
        choice=choose(*match.span(group),'number',choices,default)
        if choice is None:raise ChoiceNeeded
        return number(raw,c,gender,choice)
    # App commands are parsed even in literal mode. They are never sent as SSML.
    stack=None;requested=[];quoted=[];global_style=c['style']
    if studio_reading:
        quoted_edits,quoted=quote_annotations(text,c['interpret_quoted_emotions'])
        for start,end,rule in quoted_edits:
            edit(start,end,'',rule)
    links=list(re.finditer(r'\[([^\]\n]+)\]\((https?://[^\s)]+)\)',text,re.I))
    for match in re.finditer(r'\[[^\]\n]*\]',text):
        if any(link.start()==match.start() for link in links):continue
        tag=match.group();p=plain(tag)
        opening=re.fullmatch(r'\[emocion=([a-z_ ]+?)(?: intensidad=(\d{1,3}))?\]',p)
        pause=re.fullmatch(r'\[pausa=(\d{1,4})ms\]',p)
        if opening:
            style=STYLES.get(alias_key(opening[1]))
            if stack is not None or style is None: raise SpeechPlanError('invalid_command','Emoción desconocida o bloques anidados. Cierre cada bloque con [/emocion].')
            if opening[2] is not None and not 1<=int(opening[2])<=100: raise SpeechPlanError('invalid_command','Intensidad fuera de 1–100.')
            intensity=int(opening[2]) if opening[2] is not None else None
            stack=match.start();requested.append((style,intensity));edit(*match.span(),'','command_open')
        elif p=='[/emocion]':
            if stack is None: raise SpeechPlanError('invalid_command','Cierre [/emocion] sin apertura.')
            command=dict(start=stack,end=match.end(),kind='emotion',style=requested[-1][0],reset='neutral')
            if studio_reading:command['intensity']=requested[-1][1]
            commands.append(command);stack=None;edit(*match.span(),'','command_close')
        elif pause:
            if int(pause[1])>3000: raise SpeechPlanError('invalid_command','La pausa máxima es 3000 ms.')
            edit(*match.span(),'','pause');pause_orig[match.start()]=int(pause[1])
        elif re.match(r'\[/?(?:emocion|pausa)\b',p):
            raise SpeechPlanError('invalid_command','Etiqueta de lectura mal formada: '+tag[:100])
    if stack is not None or re.search(r'\[/?(?:emoci[oó]n|pausa)(?:=|\])?',re.sub(r'\[[^\]\n]*\]','',text),re.I): raise SpeechPlanError('invalid_command','Falta cerrar una etiqueta o bloque de lectura.')
    if c['commands_enabled']:
        m=re.match(r'\s*(?:Lee(?: esto)?|Dilo) con ([\wáéíóú]+):\s*',text,re.I)
        if m:
            style=STYLES.get(plain(m[1]))
            if not style: raise SpeechPlanError('invalid_command','Emoción de lectura desconocida.')
            requested.append((style,None));global_style=style;edit(*m.span(),'','spoken_command')
    requested.append((c['style'],None))
    unsupported_control=any(style!='neutral' or intensity is not None for style,intensity in requested)
    if not studio_reading and unsupported_control:
        raise SpeechPlanError('unsupported_style','Esta voz no dispone de control emocional o intensidad verificados. Use Neutro; las pausas sí tienen una ruta real. No se ha generado audio ni cambiado su voz.')
    # Explicit fragment corrections, anchored to the original code-point offsets.
    overrides=c.get('reading_overrides',[])
    if not isinstance(overrides,list) or len(overrides)>50: raise SpeechPlanError('invalid_override','Use hasta 50 correcciones por fragmento.')
    for ov in overrides:
        if not isinstance(ov,dict): raise SpeechPlanError('invalid_override','Corrección inválida.')
        a,b=ov.get('start'),ov.get('end');replacement=ov.get('replacement')
        if any(isinstance(x,bool) or not isinstance(x,int) for x in (a,b)) or not 0<=a<b<=len(text) or ov.get('original')!=text[a:b]: raise SpeechPlanError('invalid_override','La selección ya no coincide con el original. Vuelva a seleccionarla.')
        if not isinstance(replacement,str) or not replacement.strip() or len(replacement)>500 or re.search(r'[<>\[\]]',replacement): raise SpeechPlanError('invalid_override','La lectura debe contener texto, sin etiquetas, y hasta 500 caracteres.')
        if not edit(a,b,replacement,'explicit_fragment_override',meaning_verified=False): raise SpeechPlanError('invalid_override','Las correcciones se superponen a otra corrección o comando.')
    def apply(pattern, fn, flags=0):
        for m in re.finditer(pattern,text,flags):
            if free(*m.span()):
                try:value=fn(m)
                except ChoiceNeeded:
                    edit(*m.span(),m[0],'unresolved_number');continue
                if value is not None: edit(*m.span(),value,'natural_'+getattr(fn,'__name__','rule'))
    if c['reading_mode']=='natural' and c['locale'].startswith('es'):
        for link in links:
            edit(link.start(),link.start(1),'','markdown_open')
            edit(link.end(1),link.start(2),' (enlace: ','markdown_link')
        def url(m):
            symbols={':':' dos puntos ','/':' barra ','.':' punto ','-':' guion ','_':' guion bajo ','?':' interrogación ','=':' igual ','&':' y comercial ','#':' numeral ','%':' por ciento ','@':' arroba ','+':' más '}
            return re.sub(r'\s+',' ',''.join(' '+ONES[int(x)]+' ' if x.isascii() and x.isdigit() else symbols.get(x,x) for x in m[0])).strip()
        apply(r'https?://[^\s<>\[\]()]*(?<![.,;:!?])',url,re.I)
        apply(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}',url)
        def example_abbreviation(m):return 'por ejemplo'
        apply(r'(?<!\w)p\.[ \t]*ej\.(?!\w)',example_abbreviation,re.I)
        abbreviations={'sr':'señor','sra':'señora','dr':'doctor','dra':'doctora','ud':'usted','uds':'ustedes'}
        def abbreviation(m):return abbreviations[m[1].casefold()]
        apply(r'\b(Sr|Sra|Dr|Dra|Ud|Uds)\.(?=\s|$)',abbreviation,re.I)
        for m in re.finditer(r'(?<!\w)(?:[A-ZÁÉÍÓÚÜÑ]\.[ \t]+)+[A-ZÁÉÍÓÚÜÑ]\.(?!\w)',text):
            letters=re.findall(r'([^\W\d_])\.',m[0])
            if free(*m.span()):
                reading=' '.join(LETTERS.get(ch,LETTERS.get(plain(ch).upper(),ch)) for ch in letters)
                edit(*m.span(),reading,'initials')
        def version(m): return 've '+ ' punto '.join(digits(p) for p in m[0][1:].split('.'))
        apply(r'\bv\d+(?:\.\d+)+\b',version,re.I)
        version_label = (r'\bversi[oó]n(?:[ \t]+(?:instalada|actual|disponible|estable|anterior|nueva|beta))?'
                         r'(?:[ \t]+es(?:[ \t]+la)?)?(?:[ \t]*:[ \t]*|[ \t]+)'
                         if studio_reading else r'\bversi[oó]n\s+')
        for m in re.finditer(version_label+r'(\d+(?:\.\d+)+)\b',text,re.I):
            if free(*m.span(1)):edit(*m.span(1),' punto '.join(digits(p) for p in m[1].split('.')),'version_components')
        def ip(m):
            context=bool(re.search(r'\b(?:IP|IPv4)\s*$',text[:m.start()],re.I))
            if not context and re.fullmatch(r'\d{1,3}(?:\.\d{3}){3}',m[0]):return None
            if any(int(p)>255 for p in m[0].split('.')): raise SpeechPlanError('invalid_ip','Dirección IPv4 fuera de rango.')
            return ' punto '.join(digits(p) for p in m[0].split('.'))
        apply(r'(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?!\w|\.\d)',ip)
        # Protect arbitrary identifiers after an explicit label, not quantities.
        id_separator = r'(?:[ \t]+es)?(?:[ \t]*:[ \t]*|[ \t]+)' if studio_reading else r'\s+'
        for m in re.finditer(r'\b(código|codigo|teléfono|telefono|documento|cédula|cedula|NIT|PIN)'+id_separator+r'([+]?\d[\d -]*\d|\d)\b',text,re.I):
            a,b=m.span(2)
            if free(a,b):edit(a,b,digits(m[2]),'identifier_digits')
        if studio_reading and c['locale']=='es-CO':
            # A grouped phone after an invitation to call is one identifier.
            # Don't consume dates, adjacent quantities, or cross a line break.
            call_label=r'\b(?:llamar|llama|llame|llámanos|llámenos|marcar|marca|marque)[ \t]+al[ \t]+'
            phone=r'((?:\+57[ \t-]?)?(?:[36]\d{2}[ \t-]?)?\d{3}[ \t-]?\d{4})(?!\w|[./,]\d|[ \t-]+\d)'
            for m in re.finditer(call_label+phone,text,re.I):
                a,b=m.span(1)
                if free(a,b):edit(a,b,digits(m[1].replace('-','')),'phone_digits_co_v1')
        def full_date(m):
            parts=list(map(int,re.split('[/.-]',m[0])))
            if len(str(parts[0]))==4: year,month,day=parts
            else: day,month,year=parts if c['date_order']=='DMY' else [parts[1],parts[0],parts[2]]
            try:date(year,month,day)
            except ValueError:raise SpeechPlanError('invalid_date','La fecha no existe; revise día, mes y año.')
            return integer(day)+' de '+MONTHS[month]+' de '+integer(year)
        apply(r'(?<!\w)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?!\w)',full_date)
        def short_slash(m):
            sel=choose(*m.span(),'slash',{'date':'Fecha sin año (según orden configurado)','fraction':'Fracción exacta','digits':'Dígitos y barra'})
            if sel is None: occupied.append(m.span());return None
            a,b=m[0].split('/')
            if sel=='date':
                day,month=map(int,(a,b) if c['date_order']=='DMY' else (b,a))
                try:date(2000,month,day)
                except ValueError:raise SpeechPlanError('invalid_date','Fecha sin año no válida.')
                return integer(day)+' de '+MONTHS[month]
            if sel=='fraction':
                if int(b)==0: raise SpeechPlanError('invalid_number','Una fracción no puede tener denominador cero.')
                return integer(int(a))+' sobre '+integer(int(b))
            return digits(a)+' barra '+digits(b)
        apply(r'(?<![\w/])\d{1,2}/\d{1,2}(?![\w/])',short_slash)
        def clock(m):
            raw=re.match(r'(\d{1,2}):(\d{2})(.*)',m[0]);hh,mm=int(raw[1]),int(raw[2])
            period=re.sub(r'[.\s]','',raw[3]).lower()
            if period:
                if not 1<=hh<=12:raise SpeechPlanError('invalid_time','En formato a. m./p. m. use horas de 1 a 12.')
                hh=hh%12+(12 if period=='pm' else 0)
            if hh>23 or mm>59: raise SpeechPlanError('invalid_time','Hora fuera del rango 00:00–23:59.')
            return clock_words(hh,mm)+sentence_period(m)
        def clock_words(hh,mm):
            if c['time_format']=='24':return integer(hh,'f')+' '+('cero '+integer(mm) if mm<10 else integer(mm))
            if hh==0 and mm==0:return 'doce de la medianoche'
            if hh==12 and mm==0:return 'doce del mediodía'
            h=hh%12 or 12
            suffix='de la madrugada' if hh<6 else 'de la mañana' if hh<12 else 'de la tarde' if hh<19 else 'de la noche'
            mins=' en punto' if mm==0 else ' y cuarto' if mm==15 else ' y media' if mm==30 else ' y '+integer(mm)
            return integer(h,'f')+mins+' '+suffix
        def sentence_period(m):
            if m[0].endswith('.') and re.match(r'\s+[¿¡A-ZÁÉÍÓÚÜÑ]',text[m.end():]):return '.'
            if studio_reading and m[0].endswith('.'):
                for marker in quoted:
                    if marker['start']>=m.end() and not text[m.end():marker['start']].strip():
                        tail=text[marker['end']:].lstrip()
                        if not tail or tail[0].isupper() or tail[0] in '¿¡':return '.'
            return ''
        apply(r'(?<!\w)\d{1,2}:\d{2}(?!\d)(?:[ \t]*[ap]\.?[ \t]*m\b\.?)?',clock,re.I)
        def hour_period(m):
            hh=int(m[1])
            if not 1<=hh<=12:raise SpeechPlanError('invalid_time','En formato a. m./p. m. use horas de 1 a 12.')
            converted=hh%12+(12 if m[2].lower()=='p' else 0)
            words=clock_words(converted,0)
            if c['time_format']=='24':words=integer(converted,'f')+' horas'
            return words.replace(' en punto','')+sentence_period(m)
        apply(r'(?<![\w:])([0-9]{1,2})[ \t]+([ap])\.[ \t]*m\.(?!\w)',hour_period,re.I)
        def money(m):
            currency=m[1].upper()
            return money_words(currency,*contextual_number(m,2,'f' if currency=='GBP' else 'm'))
        def money_words(currency,words,value):
            exact_millions=(value is not None and value!=0 and value==value.to_integral_value() and int(value)%1000000==0)
            singular,plural=CURRENCIES[currency]
            return words+(' de' if exact_millions else '')+' '+(singular if value is not None and value.copy_abs()==1 else plural)
        apply(r'\b(COP|USD|EUR|GBP)\s*('+NUM+r')(?!\w)',money,re.I)
        def suffix_money(m):
            currency=m[2].upper()
            return money_words(currency,*contextual_number(m,1,'f' if currency=='GBP' else 'm'))
        apply(r'(?<!\w)('+NUM+r')\s+(COP|USD|EUR|GBP)\b',suffix_money,re.I)
        def symbol_money(m):
            sel=choose(*m.span(),'currency',{'symbol':'Leer el símbolo, sin asignar moneda','COP':'Pesos colombianos','USD':'Dólares estadounidenses'})
            if sel is None:occupied.append(m.span());return None
            words,value=contextual_number(m,1,'m' if sel!='symbol' else None)
            return 'signo dólar '+words if sel=='symbol' else money_words(sel,words,value)
        apply(r'\$\s*('+NUM+r')',symbol_money)
        def percent(m):return contextual_number(m,1)[0]+' por ciento'
        apply(r'(?<!\w)('+NUM+r')\s*%',percent)
        for m in re.finditer(r'(?<!\w)\d+(?:[.,]\d+)*\s*-\s*\d+(?:[.,]\d+)*(?!\w)',text):
            if free(*m.span()):raise SpeechPlanError('ambiguous_range','El guion puede indicar un rango o una resta. Use «a», «menos», un guion largo (–) o una corrección por fragmento.')
        unit_pattern='|'.join(re.escape(x) for x in sorted(UNITS,key=len,reverse=True))
        def interval_unit(m):
            if studio_reading:
                # The final endpoint directly modifies the unit. Feminine
                # agreement also survives an omitted unit at the first endpoint.
                female=m[3]=='h'
                left=contextual_number(m,1,'f' if female else None)[0]
                right,value=contextual_number(m,2,'f' if female else 'm')
                forms=UNITS[m[3]]
                return left+' a '+right+' '+forms[0 if value is not None and value.copy_abs()==1 else 1]
            return contextual_number(m,1)[0]+' a '+contextual_number(m,2)[0]+' '+UNITS[m[3]][1]
        apply(r'(?<!\w)('+NUM+r')\s*[–—]\s*('+NUM+r')\s*('+unit_pattern+r')(?!\w)',interval_unit)
        def unit(m):
            words,value=contextual_number(m,1,'f' if m[2]=='h' else 'm');forms=UNITS[m[2]]
            return words+' '+forms[0 if value is not None and value.copy_abs()==1 else 1]
        apply(r'(?<!\w)('+NUM+r')\s*('+unit_pattern+r')(?!\w)',unit)
        def ordinal(m):
            n=int(m[1]);female=m[2]=='ª'
            forms=['','primero','segundo','tercero','cuarto','quinto','sexto','séptimo','octavo','noveno','décimo']
            if not 1<=n<=10:raise SpeechPlanError('ordinal_range','Ordinal fuera de 1–10: escriba su lectura en palabras.')
            word=forms[n]
            if female:word=word[:-1]+'a'
            elif n in (1,3):
                following=re.match(r'\s+([^\W\d_]+)',text[m.end():])
                if not studio_reading:
                    if re.match(r'\s+\w',text[m.end():]):word=word[:-1]
                elif following:
                    # Apocope belongs before a masculine noun phrase, not a
                    # connector after an independent ordinal ("del 1.º al 3.º").
                    next_word=following[1].casefold()
                    independent={'al','el','la','lo','los','las','un','una','unos','unas',
                                 'es','son','era','eran','fue','fueron','será','serán',
                                 'está','están','estaba','estaban','ha','han','había','habían',
                                 'llega','llegó','llegaron','sale','salió','salieron','vino','viene',
                                 'no','ya','también','tampoco'}
                    if next_word not in independent and following_gender(next_word,studio=True)=='m':word=word[:-1]
            return word
        apply(r'\b(\d+)\.?([ºª])(?!\w)',ordinal)
        def shortened_ordinal(m):return 'primer' if m[1]=='1' else 'tercer'
        apply(r'\b([13])\.(?:er|ᵉʳ)\b',shortened_ordinal,re.I)
        def interval(m):return contextual_number(m,1)[0]+' a '+contextual_number(m,2)[0]
        apply(r'(?<!\w)('+NUM+r')\s*[–—]\s*('+NUM+r')(?!\w)',interval)
        for m in re.finditer(r'(?m)^[^\S\r\n]*(\d+\.)(?=[ \t]+\S)',text):
            if free(*m.span(1)):
                raw=m[1][:-1]
                edit(*m.span(1),number(raw,c)[0]+'.','list_marker')
        def quantity(m):
            following=re.match(r'\s+([^\W\d_]+)',text[m.end():])
            gender=following_gender(following[1] if following else None,studio=studio_reading)
            return contextual_number(m,0,gender)[0]
        apply(r'(?<![\w])'+NUM+r'(?![\w])',quantity)
    # Dictionary applies once to original spans. It never rewrites number expansions.
    active=dictionary_entries(entries or [],c['locale'],(voice or {}).get('id')) if c['apply_dictionary'] else []
    _,changes=pronounce(text,active)
    for change in changes:edit(change['start'],change['end'],change['target'],'dictionary',dictionary_version=dictionary_version,priority=change['priority'])
    if studio_reading and c['reading_mode']=='natural':
        # Document line wrapping is not a sentence boundary. Keep blank lines as
        # paragraph cues and map every changed separator to its original range.
        for space in re.finditer(r'\s+',text):
            if not free(*space.span()):
                continue
            lines=len(re.findall(r'\r\n|[\r\n\u2028\u2029]',space[0]))
            paragraph=lines>=2 or '\u2029' in space[0]
            list_line=lines==1 and re.match(r'(?:\d+[.)]|[-•])[ \t]+',text[space.end():])
            replacement='\n\n' if paragraph else '\n' if list_line else ' '
            if space[0]!=replacement:
                edit(*space.span(),replacement,'layout_whitespace')
    edits.sort(key=lambda e:e['start']);spoken='';mapping=[];cursor=0;protected=[];pauses={}
    for e in edits:
        a,b=e['start'],e['end']
        if a>cursor:
            mapping.append(dict(original_start=cursor,original_end=a,spoken_start=len(spoken),spoken_end=len(spoken)+a-cursor,kind='unchanged'))
            spoken+=text[cursor:a]
        begin=len(spoken)
        # If a control separates words, give their boundary a mapped space.
        # Adjacent controls are handled by the last control before the word.
        if not e['replacement'] and e['rule'] in {'pause','command_close','command_open','escaped_quote'} and spoken and b<len(text):
            if (spoken[-1].isalnum() or unicodedata.combining(spoken[-1])) and text[b].isalnum():
                e['replacement']=' '
        spoken+=e['replacement'];e['spoken_start']=begin;e['spoken_end']=len(spoken)
        mapping.append(dict(original_start=a,original_end=b,spoken_start=begin,spoken_end=len(spoken),kind=e['rule']))
        if e['replacement']:protected.append((begin,len(spoken)))
        if a in pause_orig:pauses[len(spoken)]=pauses.get(len(spoken),0)+pause_orig[a]
        cursor=b
    if cursor<len(text):
        mapping.append(dict(original_start=cursor,original_end=len(text),spoken_start=len(spoken),spoken_end=len(spoken)+len(text)-cursor,kind='unchanged'));spoken+=text[cursor:]
    if not edits:spoken=text
    # A trailing command may leave whitespace: retained verbatim, never trimmed.
    tokens=lexical_tokens(text,mapping)
    protected.extend((token['spoken_start'],token['spoken_end']) for token in tokens if token['protected'] and token['kind'] in ('initials','abbreviation'))
    no_break_after={e['spoken_end'] for e in edits if e['rule'] in ('list_marker','natural_abbreviation')}
    list_dots={e['spoken_end']-1 for e in edits if e['rule']=='list_marker'}
    blockers=[]
    if studio_reading:
        sentences=sentence_plan(spoken,mapping,quoted,list_dots,commands,global_style)
        for sentence in sentences:
            style=sentence['requested_style'];requested_intensity=sentence['requested_intensity']
            values=available_references.get(style,[])
            intensity=(requested_intensity if requested_intensity in values else None) if requested_intensity is not None else (min(values,key=lambda value:(abs(value-50),value)) if values else None)
            ordinary_neutral=style=='neutral' and requested_intensity is None
            supported=ordinary_neutral or intensity is not None
            if not supported:
                detail=(f'No hay una referencia disponible para {style}'
                        +(f' con intensidad {requested_intensity}.' if requested_intensity is not None else '.')
                        +' Añada una referencia de esta voz o elija la lectura neutra explícitamente.')
                if c['emotion_fallback']=='reject':
                    if not preview:raise SpeechPlanError('unsupported_style',detail)
                    blockers.append(dict(code='unsupported_style',message=detail,sentence_seq=sentence['seq'],
                                         style=style,intensity=requested_intensity,available_intensities=values))
                elif not any('lectura neutra' in message for message in warnings):
                    warnings.append('Eligió lectura neutra para los fragmentos sin referencia disponible. Se conserva la voz y se omiten los marcadores del audio.')
            effective=style if supported else 'neutral' if c['emotion_fallback']=='neutral' else None
            effective_intensity=intensity if supported and not ordinary_neutral else None
            sentence.update(effective_style=effective,effective_intensity=effective_intensity,
                            intensity=effective_intensity,acoustic_method='style_reference' if effective_intensity is not None else 'neutral' if effective=='neutral' else None)
        # A zero-duration boundary splits engine input without adding silence.
        for sentence in sentences[1:]:
            pauses.setdefault(sentence['spoken_start'],0)
    segments=segment_spoken(spoken,protected,pauses,no_break_after=no_break_after)
    if studio_reading:
        for part in segments:
            first=part['start']+len(part['text'])-len(part['text'].lstrip())
            sentence=next(s for s in sentences if s['spoken_start']<=first<s['spoken_end'])
            part.update(sentence_seq=sentence['seq'],requested_style=sentence['requested_style'],
                        requested_intensity=sentence['requested_intensity'],
                        effective_style=sentence['effective_style'],style=sentence['effective_style'],
                        effective_intensity=sentence['effective_intensity'],intensity=sentence['effective_intensity'],
                        acoustic_method=sentence['acoustic_method'])
    unresolved=any(not a['resolved'] for a in ambiguities)
    if overrides:warnings.append('Las correcciones por fragmento son explícitas; compruebe que conservan cantidades y negaciones.')
    if c['reading_mode']=='literal':warnings.append('Literal conserva grafías y símbolos (salvo comandos y correcciones explícitas); el motor decide cómo pronunciar los símbolos. No garantiza deletreo exacto.')
    if c['locale']=='en-US' and c['reading_mode']=='natural':warnings.append('Normalización numérica española desactivada para inglés.')
    result=dict(original_text=text,spoken_text=spoken,original_sha256=digest(text),spoken_sha256=digest(spoken),
                segments=segments,transformations=edits,mapping=mapping,ambiguities=ambiguities,warnings=warnings,
                tokens=tokens,prosody=punctuation_cues(spoken,segments,list_dots),
                commands=commands,settings=c,ready=not unresolved and not blockers,
                versions=dict(normalizer=STUDIO_VERSION if studio_reading else VERSION,
                              segmentation=STUDIO_SEGMENT_VERSION if studio_reading else SEGMENT_VERSION,dictionary=dictionary_version),
                capabilities=dict(engine_id=engine_id,styles=['neutral'],emotion_control=False,intensity=False,
                                  pauses=True,human_emotion_verified=False),
                coverage=dict(exact_spoken_reconstruction=True,all_segments_planned=True,audio_content_verified=None))
    identity=('spoken_text','segments','versions','settings')
    if studio_reading:
        result.update(sentences=sentences,generation_blockers=blockers)
        result['capabilities'].update(
            styles=['neutral',*[style for style in CANONICAL_STYLES if style!='neutral' and style in available_references]],
            supported_styles=list(CANONICAL_STYLES),style_intensities=available_references,
            emotion_control=any(style!='neutral' for style in available_references),
            intensity=bool(available_references),emotion_method='reference_conditioning',
            reference_intensity_interpolation=False)
        identity+=('sentences',)
    result['plan_sha256']=digest(__import__('json').dumps({k:result[k] for k in identity},ensure_ascii=False,sort_keys=True))
    return result
