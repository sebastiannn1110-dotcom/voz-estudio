"""Studio sentence annotations. Coordinates always use Unicode code points."""
import re
import unicodedata

from server.reading_context import LEXEMES, lexeme_kind


CANONICAL_STYLES = (
    'neutral','alegria','tristeza','emocion','entusiasmo','sorpresa','furia',
    'miedo','calma','nostalgia','susurro','seriedad','suspenso',
    'narracion_cinematografica','narracion',
)
ALIASES = {
    **{style:style for style in CANONICAL_STYLES},
    'alegria':'alegria','alegre':'alegria','feliz':'alegria',
    'tristeza':'tristeza','triste':'tristeza',
    'furia':'furia','ira':'furia','enfado':'furia',
    'calma':'calma','serenidad':'calma','sorpresa':'sorpresa',
    'neutro':'neutral','normal':'neutral',
}
PAIRS = {'"':'"', '“':'”', '«':'»', "'":"'", '‘':'’'}
QUOTES = set(PAIRS) | set(PAIRS.values())
TERMINALS = '.!?…'
CLOSERS = '»”’")]}'


class SpeechPlanError(ValueError):
    def __init__(self,code,message):
        self.code=code
        super().__init__(message)


def alias_key(value):
    value=''.join(ch for ch in unicodedata.normalize('NFD',value.strip().casefold()) if not unicodedata.combining(ch))
    return re.sub(r'\s+','_',value)


def emotion_annotation(value):
    """Parse explicit labels only; a missing intensity is not an estimated value."""
    match=re.fullmatch(r'(.*?)(?:\s+intensidad\s*=\s*|:\s*)(.*)',value.strip(),re.I)
    label,raw=(match[1],match[2]) if match else (value,None)
    style=ALIASES.get(alias_key(label))
    if style is None:
        return None
    intensity=None
    if raw is not None:
        if not re.fullmatch(r'[0-9]{1,3}',raw) or not 1<=int(raw)<=100:
            return dict(style=style,intensity=None,error='La intensidad debe ser un entero de 1 a 100.')
        intensity=int(raw)
    return dict(style=style,intensity=intensity)


def quote_annotations(text,enabled):
    """Scan paired quotes first. A candidate becomes a command only in postfix position."""
    edits=[]; candidates=[]; stack=[];slashes=0
    for i,ch in enumerate(text):
        if ch=='\\':
            slashes+=1
            continue
        escaped=slashes%2
        slashes=0
        if ch not in QUOTES:
            continue
        if escaped:
            edits.append((i-1,i+1,'escaped_quote'))
            continue
        if not enabled:
            continue
        if (ch in ("'","’") and 0<i<len(text)-1 and text[i-1].isalnum() and text[i+1].isalnum()):
            continue  # Apostrophe inside a name or contraction.
        if stack and ch==stack[-1][1]:
            left,_=stack.pop()
            alias=text[left+1:i]
            annotation=emotion_annotation(alias)
            if not stack and annotation:
                candidates.append(dict(start=left,end=i+1,alias=alias,**annotation))
        elif (ch in ('"',"'") and i and text[i-1].isdecimal()
              and (i+1==len(text) or not text[i+1].isalnum())):
            continue  # A measurement such as 24" has no opening quote.
        elif ch in PAIRS:
            stack.append((i,PAIRS[ch]))
        else:
            previous=re.search(r'([^\W\d_]+)$',text[:i])
            if stack or previous and alias_key(previous[1]) in ALIASES:
                raise SpeechPlanError('unclosed_quote','Las comillas de cierre no corresponden a la apertura. Revise la cita en el original.')
    if stack:
        start,close=stack[-1]
        raise SpeechPlanError('unclosed_quote',f'Falta cerrar la cita iniciada en el carácter {start+1} con {close}.')

    # A group of adjacent markers shares the same sentence. Keep individual
    # marker positions for diagnostics and for safe replacement in the editor.
    groups=[]
    for candidate in candidates:
        if groups and not text[groups[-1][-1]['end']:candidate['start']].strip():
            groups[-1].append(candidate)
        else:
            groups.append([candidate])
    markers=[]
    terminal_ends={m.end() for m in LEXEMES.finditer(text) if not m.lastgroup and
                   (lexeme_kind(m[0]) in ('sentence','ellipsis','question_end','exclamation_end'))}
    for group in groups:
        start,end=group[0]['start'],group[-1]['end']
        following=text[end:].lstrip()
        before=text[:start].rstrip().rstrip(CLOSERS)
        # A clock abbreviation may have a shared abbreviation/sentence dot.
        # At a postfix marker followed by a new sentence, keep that boundary.
        clock_end=bool(re.search(r'\b[ap]\.[ \t]*m\.$',before,re.I))
        new_sentence=not following or following[0].isupper() or following[0] in '¿¡'
        after_sentence=len(before) in terminal_ends or clock_end and new_sentence
        if not any(ch.isalnum() for ch in before):
            raise SpeechPlanError('orphan_emotion','La etiqueta entre comillas necesita una oración anterior. Colóquela al final, use un bloque [emocion=...], o escape las comillas para leerla.')
        if following and following[0] not in TERMINALS and not after_sentence:
            continue
        for marker in group:
            if marker.get('error'):
                raise SpeechPlanError('invalid_intensity',marker['error'])
            left=marker['start']
            while left>0 and text[left-1] in (' ','\t','\u00a0'):
                left-=1
            edits.append((left,marker['end'],'quoted_emotion'))
            markers.append(marker)
        space=re.match(r'[ \t\u00a0]+(?=[.!?…])',text[end:])
        if space:
            edits.append((end,end+space.end(),'quoted_marker_space'))
    return sorted(edits),markers


def sentence_ranges(spoken,list_dots):
    """End at sentence punctuation or paragraph breaks, never at a soft wrap."""
    cuts=[]
    for match in LEXEMES.finditer(spoken):
        if match.lastgroup or match.start() in list_dots:
            continue
        kind=lexeme_kind(match[0])
        end=match.end()
        if kind=='paragraph':
            cuts.append(match.start())
            continue
        if kind not in ('sentence','question_end','exclamation_end','ellipsis'):
            continue
        while end<len(spoken) and spoken[end] in TERMINALS+CLOSERS:
            end+=1
        if kind=='ellipsis' and spoken[end:].lstrip()[:1].islower():
            continue
        cuts.append(end)
    ranges=[];start=0
    for end in sorted(set(cuts+[len(spoken)])):
        if end<=start:
            continue
        part=spoken[start:end]
        if part.strip():
            ranges.append((start+len(part)-len(part.lstrip()),end-len(part)+len(part.rstrip())))
        start=end
    return ranges


def original_range(mapping,start,end):
    first=last=None
    for span in mapping:
        a,b=span['spoken_start'],span['spoken_end']
        if max(a,start)>=min(b,end):
            continue
        left,right=span['original_start'],span['original_end']
        if span['kind']=='unchanged':
            left+=max(0,start-a)
            right-=max(0,b-end)
        if first is None:first=left
        last=right
    return first,last


def sentence_plan(spoken,mapping,markers,list_dots,commands,global_style):
    sentences=[]
    # Explicit blocks can cover only part of a grammatical sentence. Split at
    # their mapped edges so one reference never leaks into adjacent content.
    block_edges={span['spoken_end'] if span['kind']=='command_open' else span['spoken_start']
                 for span in mapping if span['kind'] in ('command_open','command_close')}
    ranges=[]
    for start,end in sentence_ranges(spoken,list_dots):
        cuts=[start,*sorted(edge for edge in block_edges if start<edge<end),end]
        fragments=[];prefix=None
        for left,right in zip(cuts,cuts[1:]):
            part=spoken[left:right]
            if part.strip():
                left+=len(part)-len(part.lstrip());right-=len(part)-len(part.rstrip())
                if not any(ch.isalnum() for ch in part):
                    if fragments:fragments[-1]=(fragments[-1][0],right)
                    elif prefix is None:prefix=left
                else:
                    fragments.append((prefix if prefix is not None else left,right));prefix=None
        if not fragments and prefix is not None:fragments.append((prefix,end))
        ranges.extend(fragments)
    for seq,(start,end) in enumerate(ranges):
        left,right=original_range(mapping,start,end)
        sentences.append(dict(seq=seq,original_start=left,original_end=right,spoken_start=start,
                              spoken_end=end,text=spoken[start:end],requested_style=global_style,
                              requested_intensity=None,markers=[]))
    marker_spans={s['original_end']:s for s in mapping if s['kind']=='quoted_emotion'}
    for marker in markers:
        anchor=marker_spans[marker['end']]['spoken_start']
        sentence=next((s for s in reversed(sentences) if s['spoken_start']<anchor),None)
        if not sentence or not any(ch.isalnum() for ch in sentence['text']):
            raise SpeechPlanError('orphan_emotion','La etiqueta necesita una oración anterior.')
        sentence['original_end']=max(sentence['original_end'],marker['end'])
        sentence['markers'].append(marker)
    for sentence in sentences:
        annotations=list(sentence['markers'])
        for cmd in commands:
            if cmd['kind']=='emotion' and cmd['start']<sentence['original_end'] and cmd['end']>sentence['original_start']:
                annotations.append(cmd)
        styles={item['style'] for item in annotations}
        if len(styles)>1:
            raise SpeechPlanError('conflicting_emotion','Una oración tiene emociones incompatibles. Conserve una sola emoción para esa oración.')
        intensities={item['intensity'] for item in annotations if item.get('intensity') is not None}
        if len(intensities)>1:
            raise SpeechPlanError('conflicting_intensity','Un fragmento tiene intensidades incompatibles. Conserve una sola intensidad para ese fragmento.')
        if styles:
            sentence['requested_style']=styles.pop()
        if intensities:
            sentence['requested_intensity']=intensities.pop()
    return sentences
