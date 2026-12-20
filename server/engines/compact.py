"""Verified Q4 CPU profile. Keep the usual model, codec and physical reserve."""
import hashlib
import os
from functools import lru_cache
from pathlib import Path
from server.engines.compact_references import fits_plan

ROOT=Path(__file__).resolve().parents[2]
PROFILE='qwentts-cpp-cpu-compact'
MODEL='qwen-talker-0.6b-base-Q4_K_M.gguf'
DLL=ROOT/'.engines'/PROFILE/'libqwen.dll'
DLL_SHA256='f999be1789492861765d12b7144d20fcb0479bc3566bed72cfeb0b7ce39e5005'
KV_POSITIONS=1024
MAX_TOKENS=512
# Model dimensions: K + V, 28 layers, 8 KV heads, head size 128, float32.
KV_SAVED=(4096-KV_POSITIONS)*2*28*8*128*4
ROWS_PROFILE='qwentts-cpp-cpu-compact-rows'
ROWS_DLL=ROOT/'.engines'/ROWS_PROFILE/'libqwen.dll'
ROWS_SHA256='d3ee6df39776a7864fa491f68f2a7c909024f1b5e3017f2394428b7110222777'
WEIGHTS_SHA256='4b468ec7b1f62b90ef4ca316c0aa57deadfd54b2cf9651703ea753cedaf04226'
# 243.43 MiB no longer copied. Keep >19 MiB for the gathered rows and bookkeeping.
ROWS_SAVED=224*2**20


@lru_cache(maxsize=8)
def _verified_model(path,size,mtime,ctime):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==WEIGHTS_SHA256


def rows_available(model):
    model=Path(model)
    try:
        stat=model.stat()
        if model.name!=MODEL or stat.st_size!=628905056:return False
        with ROWS_DLL.open('rb') as lib:
            if hashlib.file_digest(lib,'sha256').hexdigest()!=ROWS_SHA256:return False
        return _verified_model(model.resolve(),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
    except OSError:return False


def verified_binary():
    if not DLL_SHA256:return False
    try:
        with DLL.open('rb') as stream:
            return hashlib.file_digest(stream,'sha256').hexdigest()==DLL_SHA256
    except OSError:
        return False


def eligible(voice,plan=None):
    """The native library also checks exact token counts before filling the cache."""
    if (voice.get('engine_id')!='qwen_cpp' or voice.get('model')!=MODEL
        or voice.get('reference_mode')!='speaker_embedding_only'
        or os.getenv('AVS_CPP_DEVICE','CPU')!='CPU' or os.getenv('AVS_CPP_BUILD')
        or os.getenv('AVS_CPP_MAX_NEW_TOKENS')):
        return False
    if plan is not None:
        if (plan.get('versions',{}).get('normalizer')!='tts-es-4'
            or not fits_plan(voice,plan,KV_POSITIONS,MAX_TOKENS)
            or any(len(s['text'].encode('utf-8'))>140 or len(s['text'].split())>22
                   for s in plan['segments'])):
            return False
    return verified_binary()
