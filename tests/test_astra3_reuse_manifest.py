from copy import deepcopy
import time
import pytest

from server.engines.fidelity import PcmAssembly
from server.speech_plan import prepare_speech
from server.speech_revision import reuse_manifest


def source(tmp_path):
    plan=prepare_speech('Inicio.[pausa=80ms]Fin.')
    pcm=PcmAssembly(tmp_path/'original.wav',24000,lambda _:None,time.perf_counter())
    pcm.append(b'\x01\x00'*10,0)
    pcm.append(b'\x02\x00'*6,0)
    pcm.pause(80,0)
    pcm.append(b'\x03\x00'*8,1)
    rows=[dict(segment_id=i,text_sha256=s['text_sha256'],speech_frames=n)
          for i,(s,n) in enumerate(zip(plan['segments'],[16,8]))]
    result=pcm.finish(plan['segments'],rows)
    return dict(id='original',status='completed',speech_plan=plan,result=result,
                chunks=deepcopy(result['chunks']))


REVISION=dict(parent_job_id='original',segment_id=1,reused_segments=[0])


def test_reuses_speech_and_its_pause_in_verified_sequence(tmp_path):
    manifest=reuse_manifest(source(tmp_path),REVISION,tmp_path)
    assert [(r['seq'],r['kind'],r['frames']) for r in manifest['0']]==[
        (0,'speech',10),(1,'speech',6),(2,'pause',1920)]


@pytest.mark.parametrize('alteration',['missing_speech','duplicate_speech','missing_pause','wrong_frames'])
def test_reuse_rejects_partial_or_reordered_event_log(tmp_path,alteration):
    parent=source(tmp_path)
    if alteration=='missing_speech':parent['chunks'].pop(1)
    elif alteration=='duplicate_speech':parent['chunks'][1]=deepcopy(parent['chunks'][0])
    elif alteration=='missing_pause':parent['chunks'].pop(2)
    else:parent['chunks'][0]['frames']+=1
    with pytest.raises(ValueError,match='inventario'):
        reuse_manifest(parent,REVISION,tmp_path)


def test_matching_incomplete_logs_still_require_original_frame_totals(tmp_path):
    parent=source(tmp_path)
    # Both descriptor banks lost the second speech piece. Contiguous sequence
    # numbers and a surviving first piece do not prove segment completeness.
    rows=parent['result']['chunks']
    rows.pop(1)
    for i,row in enumerate(rows):row['seq']=i
    parent['result']['chunk_count']=len(rows)
    parent['chunks']=deepcopy(rows)
    with pytest.raises(ValueError,match='reconstruyen'):
        reuse_manifest(parent,REVISION,tmp_path)
