"""Unicode code-point coordinates and punctuation cues for reading plans."""
import re
import unicodedata


# Input is never canonicalized in storage. Combining marks belong to the word
# they follow so that a correction cannot split off an accent in the preview.
LEXEMES = re.compile(
    r"(?P<url>https?://[^\s<>\[\]()]*(?<![.,;:!?]))|"
    r"(?P<email>[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})|"
    r"(?P<version>\bv\d+(?:\.\d+)+\b)|"
    r"(?P<clock>\b\d{1,2}:\d{2}\b)|"
    r"(?P<decimal>\b\d+(?:[.,]\d+)+\b)|"
    r"(?P<abbreviation>(?i:\b(?:p\.[ \t]*ej|[ap]\.[ \t]*m|sr|sra|srta|dr|dra|ud|uds|etc|aprox|fig|núm)\.))|"
    r"(?P<initials>(?<!\w)(?:[A-ZÁÉÍÓÚÜÑ]\.[ \t]+)*[A-ZÁÉÍÓÚÜÑ]\.(?!\w))|"
    r"\r?\n(?:[ \t]*\r?\n)+|[^\S\r\n]+|\r\n|\n|\r|"
    r"…|\.{3,}|(?:[^\W\d_]|[\u0300-\u036f])+|\d+|.", re.DOTALL
)
SIGNS = {
    ".": "sentence", ",": "comma", ";": "semicolon", ":": "colon",
    "¿": "question_open", "?": "question_end", "¡": "exclamation_open",
    "!": "exclamation_end", "(": "parenthesis_open", ")": "parenthesis_close",
    "—": "dash", "–": "dash", "-": "hyphen", "«": "quote", "»": "quote",
    "“": "quote", "”": "quote", '"': "quote", "‘": "quote", "’": "quote",
}


def lexeme_kind(value):
    if value in SIGNS:
        return SIGNS[value]
    if value.startswith("…") or value.startswith("..."):
        return "ellipsis"
    if value.isspace():
        newlines = len(re.findall(r"\r\n|[\r\n]", value))
        return "paragraph" if newlines > 1 else "line_break" if newlines else "space"
    if value[0].isalpha() or unicodedata.combining(value[0]):
        return "word"
    return "number" if value.isdecimal() else "symbol"


def lexical_tokens(original, mapping):
    tokens = []
    for span in mapping:
        start, end = span["original_start"], span["original_end"]
        if span["kind"] != "unchanged":
            tokens.append({**span, "protected": True})
            continue
        for match in LEXEMES.finditer(original, start, end):
            left = span["spoken_start"] + match.start() - start
            tokens.append(dict(kind=match.lastgroup or lexeme_kind(match[0]), original_start=match.start(),
                               original_end=match.end(), spoken_start=left,
                               spoken_end=left + len(match[0]), protected=bool(match.lastgroup)))
    return tokens


def punctuation_cues(spoken, segments, list_dots=()):
    cues = []
    for match in LEXEMES.finditer(spoken):
        kind = lexeme_kind(match[0])
        if match.lastgroup:
            continue
        if match.start() in list_dots:
            kind = "list_marker"
        if kind not in ("word", "number", "space", "symbol"):
            cues.append(dict(kind=kind, start=match.start(), end=match.end(), authority="engine"))
    for part in segments:
        for edge, amount in (("start", "pause_before_ms"), ("end", "pause_after_ms")):
            if part.get(amount, 0):
                cues.append(dict(kind="explicit_pause", start=part[edge], end=part[edge],
                                 duration_ms=part[amount], authority="assembler"))
    return sorted(cues, key=lambda cue: (cue["start"], cue["end"]))
