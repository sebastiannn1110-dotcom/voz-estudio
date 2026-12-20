"""Explicit single-segment revisions backed by the original raw WAV chunks."""
import hashlib
import io
import wave
from pathlib import Path

from server.speech_plan import VERSION, SEGMENT_VERSION, STUDIO_VERSION, STUDIO_SEGMENT_VERSION


def eligible(job):
    plan = job.get('speech_plan') or {}
    versions = plan.get('versions', {})
    result = job.get('result') or {}
    return bool(
        job['status'] == 'completed'
        and not result.get('cache_hit')
        and (versions.get('normalizer'),versions.get('segmentation')) in (
            (VERSION,SEGMENT_VERSION),(STUDIO_VERSION,STUDIO_SEGMENT_VERSION))
        and len(plan.get('segments', [])) >= 2
        and result.get('completion', {}).get('assembly_verified')
        and job.get('chunks')
        and job.get('settings', {}).get('delivery_mode', 'complete') == 'complete'
    )


def merged_overrides(parent, segment_id, corrections):
    if type(segment_id) is not int or not 0 <= segment_id < len(parent['speech_plan']['segments']):
        raise ValueError('Seleccione un segmento válido.')
    if not isinstance(corrections, list) or not 1 <= len(corrections) <= 50:
        raise ValueError('Se requiere una corrección anclada al original.')
    segment = parent['speech_plan']['segments'][segment_id]
    plan = parent['speech_plan']
    for item in corrections:
        if not isinstance(item, dict) or any(type(item.get(k)) is not int for k in ('start','end')):
            raise ValueError('Los límites de la selección son inválidos.')
        start, end = item['start'], item['end']
        if not 0 <= start < end <= len(plan['original_text']) or item.get('original') != plan['original_text'][start:end]:
            raise ValueError('La selección ya no coincide con el texto original.')
        for span in plan['mapping']:
            a, b = max(start,span['original_start']), min(end,span['original_end'])
            if a >= b:
                continue
            left, right = span['spoken_start'], span['spoken_end']
            if span['kind'] == 'unchanged':
                left += a - span['original_start']
                right -= span['original_end'] - b
            if left == right or not segment['start'] <= left < right <= segment['end']:
                raise ValueError('La corrección debe pertenecer a un único segmento hablado.')
    old = parent['settings'].get('reading_overrides', [])
    replaced = {(x['start'],x['end']) for x in corrections}
    return [x for x in old if (x['start'],x['end']) not in replaced] + corrections


def revision_metadata(parent, plan, segment_id):
    before = parent['speech_plan']['segments']
    after = plan['segments']
    if len(before) != len(after):
        raise ValueError('La corrección cambia las divisiones. Use Generar voz para crear el audio completo.')
    keys = ('text_sha256','pause_before_ms','pause_after_ms','style','intensity','local_effect')
    if parent['speech_plan'].get('style_reference_ids')!=plan.get('style_reference_ids'):
        raise ValueError('Las tomas de interpretación han cambiado. Genera una versión completa.')
    changed = [i for i,(a,b) in enumerate(zip(before,after)) if any(a.get(k)!=b.get(k) for k in keys)]
    if changed != [segment_id]:
        raise ValueError('Solo se puede modificar el segmento seleccionado. Revise el cambio en la vista previa.')
    return dict(parent_job_id=parent['id'],segment_id=segment_id,
                reused_segments=[s['seq'] for s in before if s['seq']!=segment_id])


def reuse_manifest(parent, revision, audio_dir):
    if not parent or not eligible(parent):
        raise ValueError('El audio de origen ya no está disponible para esta revisión.')
    segments = parent['speech_plan']['segments']
    selected = revision['segment_id']
    reused = [s['seq'] for s in segments if s['seq'] != selected]
    if (revision['parent_job_id'] != parent['id'] or type(selected) is not int
            or not 0 <= selected < len(segments) or revision['reused_segments'] != reused):
        raise ValueError('Los segmentos de la revisión no corresponden al audio de origen.')

    # Only the worker's final manifest passed verify_result against the raw WAV.
    # The live event log is independently persisted and may be incomplete.
    result = parent['result']
    verified = result.get('chunks') or []
    fields = ('seq', 'segment_id', 'kind', 'sample_rate', 'frames', 'sha256')
    def descriptors(rows):
        return [tuple(item.get(field) for field in fields) for item in rows]
    if (len(verified) != result.get('chunk_count') or not verified
            or descriptors(verified) != descriptors(parent['chunks'])):
        raise ValueError('El inventario de fragmentos no coincide con el WAV de origen verificado.')

    manifest = {str(i): [] for i in reused}
    frames = [0] * len(segments)
    previous = -1
    for seq, item in enumerate(verified):
        i = item['segment_id']
        if (item['seq'] != seq or type(i) is not int or not 0 <= i < len(segments)
                or i < previous or item['kind'] not in ('speech', 'pause')
                or type(item['frames']) is not int or item['frames'] <= 0):
            raise ValueError('El orden o el formato de los fragmentos de origen ha cambiado.')
        previous = i
        if item['kind'] == 'speech':
            frames[i] += item['frames']
        if i != selected:
            path = audio_dir / f"{parent['id']}.chunk-{seq:04d}.wav"
            manifest[str(i)].append({**item, 'path': str(path)})
    actual = result.get('segments') or []
    if (len(actual) != len(segments)
            or sum(item['frames'] for item in verified) != result['completion'].get('assembled_frames')
            or any(not frames[i] or row.get('segment_id') != i
                   or row.get('speech_frames') != frames[i]
                   or row.get('text_sha256') != segments[i]['text_sha256']
                   for i, row in enumerate(actual))):
        raise ValueError('Los fragmentos no reconstruyen las muestras y los segmentos del audio de origen.')
    return manifest


def reuse_segment(assembly, segment, manifest):
    chunks = manifest.get(str(segment['seq']))
    if chunks is None:
        return None
    speech_frames = 0
    for item in chunks:
        data = Path(item['path']).read_bytes()
        if hashlib.sha256(data).hexdigest() != item['sha256']:
            raise ValueError('El fragmento original cambió. La revisión se ha detenido.')
        with wave.open(io.BytesIO(data), 'rb') as source:
            if (source.getnchannels(),source.getsampwidth(),source.getframerate()) != (1,2,assembly.sr):
                raise ValueError('Formato de audio incompatible al reensamblar.')
            pcm = source.readframes(source.getnframes())
        if len(pcm) != item['frames']*2:
            raise ValueError('El fragmento de audio está incompleto.')
        assembly.append(pcm,segment['seq'],item['kind'])
        if item['kind']=='speech':
            speech_frames += item['frames']
    return dict(segment_id=segment['seq'],text_sha256=segment['text_sha256'],speech_frames=speech_frames,
                engine_executions=0,reused=True,generation_ms=None,duration_seconds=speech_frames/assembly.sr)
