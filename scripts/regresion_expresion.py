"""Regression groups with isolated databases. Deliberately never runs a model."""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime,timezone
from pathlib import Path
root=Path(__file__).resolve().parents[1]
dest=root/'evidence/expresion_16'
dest.mkdir(parents=True,exist_ok=True)
stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
groups=[
 'audio_processing_v2 emotional_icl_engine qwen_completion qwen_reading_speed resources_v3 speech_plan studio_audio studio_number_agreement studio_phone studio_quoted_emotions studio_style_reference_plan studio_version_ordinals tts_fidelity reading_context_astra3',
 'tts_api atomic_queue astra3_audio_delivery astra3_recovery astra3_reuse_manifest astra3_revisions studio_emotion_api studio_emotion_cache studio_review studio_unlock',
 'voice_readiness compact_cpu compact_references',
 'audition',
 'api_v3',
]
report=[]
for group in groups:
    paths=['tests/test_'+item+'.py' for item in group.split()]
    with tempfile.TemporaryDirectory(prefix='studio-regression-',ignore_cleanup_errors=True) as tmp:
        result=subprocess.run([sys.executable,'-B','-m','pytest','-p','no:cacheprovider','--basetemp',str(Path(tmp)/'pytest'),*paths,'-q','--disable-warnings','--tb=short'],
             cwd=root,env=dict(os.environ,AVS_DATA_DIR=tmp,AVS_ITERATION='V3',HF_HUB_OFFLINE='1',
                               TRANSFORMERS_OFFLINE='1',PYTHONUTF8='1'),capture_output=True,encoding='utf-8')
    passed=re.search(r'(\d+) passed',result.stdout)
    report.append(dict(tests=paths,code=result.returncode,passed=int(passed[1]) if passed else 0,output=result.stdout[-2500:],errors=result.stderr[-500:]))
    print(result.returncode,result.stdout[-1500:] if result.returncode else result.stdout.splitlines()[-1],result.stderr[-240:],flush=True)
    (dest/('regression-'+stamp+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
print('TOTAL',sum(g['passed'] for g in report))
sys.exit(int(any(g['code'] for g in report)))
