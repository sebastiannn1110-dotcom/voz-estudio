"""Admission of interpreted takes for the pinned Qwen Base, ABI 6, CPU profiles.

One voice per job, one independently conditioned utterance per segment.
Only a small derived measurement enters the public plan. The normal reference
resolver still verifies voice ownership, consent and the audio digest at dispatch.
"""
import wave

SAMPLE_RATE = 24000
HOP = 1920
MIN_CODES = 3 * SAMPLE_RATE // HOP
MAX_CODES = 30 * SAMPLE_RATE // HOP
ROLE = b'<|im_start|>assistant\n'
END = b'<|im_end|>\n<|im_start|>assistant\n'


def _text_bound(text):
    """Upper bound for N_text or N_ref_text in prompt-builder.h:392-413,545-560."""
    if not isinstance(text, str) or not text.strip() or '\0' in text:
        raise ValueError('Falta texto válido para calcular el contexto.')
    # bpe.h maps each UTF-8 byte to one symbol, then only merges. Even
    # encode_chunk's defensive unknown-piece fallback cannot emit more
    # tokens than the bytes of those remapped symbols (one or two each).
    # Count the whole native template, whose first 3 and last 5 IDs are
    # then removed. This also covers merges touching the boundaries.
    payload = ROLE + text.encode('utf-8') + END
    return sum(1 if 33 <= b <= 126 else 2 for b in payload) - 8


def _reference_codes(path):
    # qwen.cpp:312-326 computes floor(n_samples / TOKENIZER_HOP_LENGTH).
    # Read the saved mono PCM header, never an approximate UI duration.
    with wave.open(str(path), 'rb') as audio:
        samples = audio.getnframes()
        if (audio.getframerate() != SAMPLE_RATE or audio.getnchannels() != 1
                or audio.getsampwidth() != 2 or audio.getcomptype() != 'NONE'
                or not 3 * SAMPLE_RATE <= samples <= 30 * SAMPLE_RATE):
            raise ValueError('La toma procesada no es un WAV mono PCM16 a 24 kHz de 3 a 30 segundos.')
        audio.setpos(samples - 1)
        if len(audio.readframes(1)) != 2:
            raise ValueError('La toma está incompleta.')
    return samples // HOP


def annotate_plan(plan, voice, rows):
    """Measure only the immutable reference IDs bound by the server. Fail closed."""
    plan.pop('compact_icl', None)
    linked = plan.get('style_reference_ids') or {}
    if not linked or not voice.get('id') or voice.get('origin') != 'reference_clone':
        return plan
    takes = {row['id']: row for row in rows if row.get('id')}
    measured = {}
    for ident in set(linked.values()):
        take = takes.get(ident)
        if (not take or take.get('parent_voice_id') != voice['id']
                or take.get('confirmed') is not True or take.get('reference_mode') != 'icl'):
            return plan
        try:
            codes = _reference_codes(take['sample_path'])
            bound = _text_bound(take['transcript'])
        except (OSError, EOFError, wave.Error, ValueError, KeyError, TypeError):
            return plan
        measured[ident] = dict(codes=codes, text_bound=bound, style=take.get('style'),
                               intensity=take.get('intensity'))
    plan['compact_icl'] = dict(voice_id=voice['id'], takes=measured)
    return plan


def fits_plan(voice, plan, kv_positions, max_tokens):
    """Check exact ICL prefill, a conservative text tail and all segment bindings.

    The pinned engine resets its single KV slot between utterances. Positions
    therefore apply per segment, not to the sum of the whole job.
    """
    if type(kv_positions) is not int or type(max_tokens) is not int or not 2 < max_tokens < kv_positions:
        return False
    segments = plan.get('segments')
    if not isinstance(segments, list) or not segments:
        return False
    linked = plan.get('style_reference_ids', {})
    metadata = plan.get('compact_icl', {})
    if not isinstance(linked, dict) or not isinstance(metadata, dict):
        return False
    measured = metadata.get('takes', {})
    if not isinstance(measured, dict) or not all(isinstance(x, str) and x for x in linked.values()):
        return False
    if set(measured) != set(linked.values()):
        return False
    if linked and (not voice.get('id') or voice['id'] != metadata.get('voice_id')
                   or voice.get('origin') != 'reference_clone'):
        return False
    seen = 0
    for i, segment in enumerate(segments):
        if not isinstance(segment, dict) or segment.get('seq', i) != i:
            return False
        try:
            target = _text_bound(segment.get('text'))
        except ValueError:
            return False
        ident = linked.get(str(i))
        if ident is None:
            if segment.get('style') != 'neutral' or segment.get('intensity') is not None:
                return False
            # 3 role + 4 explicit language + speaker + codec pad + N_text + 2.
            prefill = 11 + target
        else:
            seen += 1
            record = measured[ident]
            if (not isinstance(record, dict) or record.get('style') != segment.get('style')
                    or not segment.get('style') or type(record.get('intensity')) is not int
                    or type(segment.get('intensity')) is not int
                    or not 1 <= record['intensity'] <= 100
                    or record['intensity'] != segment['intensity']):
                return False
            codes, reference = record.get('codes'), record.get('text_bound')
            if (type(codes) is not int or not MIN_CODES <= codes <= MAX_CODES
                    or type(reference) is not int or reference <= 0):
                return False
            # prompt-builder.h:564-577,706-726. The ICL codec stream has
            # (1 + codes) rows. Extra text rows feed successive decode steps
            # in pipeline-tts.cpp:1308. Leave room for EOS and the cap check.
            prefill = 10 + codes
            if max(0, reference + target - codes) + 2 > max_tokens:
                return False
        if prefill + max_tokens > kv_positions:
            return False
    return seen == len(linked)


def validate_encoded_take(plan, segment, selected, frames):
    """Reject stale or inconsistent cached features before native generation."""
    seq = str(segment['seq'])
    ident = plan.get('style_reference_ids', {}).get(seq)
    metadata = plan.get('compact_icl', {})
    record = metadata.get('takes', {}).get(ident)
    if (not ident or not record or selected.get('id') != ident
            or selected.get('reference_mode') != 'icl'
            or selected.get('parent_voice_id') != metadata.get('voice_id')
            or not selected.get('parent_voice_id')
            or selected.get('style') != record['style'] or record['style'] != segment.get('style')
            or selected.get('intensity') != record['intensity'] or record['intensity'] != segment.get('intensity')
            or type(frames) is not int or frames != record['codes']
            or _text_bound(selected.get('transcript')) != record['text_bound']):
        raise ValueError('La referencia codificada no coincide con la toma del plan compacto.')
