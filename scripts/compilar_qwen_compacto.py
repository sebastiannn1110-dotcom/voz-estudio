"""Build one separate CPU Qwen library from pinned local V3 artifacts. Never loads models."""
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REV = '2edb35f87b709a070b2d5379f77e5c52a1daa585'
GGML_REV = 'ef4555b7aede4467a5de803b103615e0a5f30dd8'
ENGINES = ROOT / '.engines'
SOURCE = ENGINES / 'cpp-source' / ('qwentts.cpp-' + REV) / 'src'
HEADERS = ENGINES / 'cpp-source' / ('ggml-' + GGML_REV) / 'include'
BASE = ENGINES / 'qwentts-cpp-cpu'
COPY = ENGINES / 'cpp-compact-source'
OUT = ENGINES / 'qwentts-cpp-cpu-compact'
TOOLS = ROOT / '.tools/cpp-v3/llvm-mingw-20261202-ucrt-x86_64/bin'
CXX = TOOLS / 'clang++.exe'
SRC_SHA = '4a9d696c1e5e5b349ae2d77bbc7c169d541bb940b3fd777301ac921536867b8d'
INC_SHA = '30f1c417920cba619236e21412372500fc6c4a4fd9d8f95dd12b7dbcff460c59'
EXPECTED = {
    CXX: '52d71f40514a420c7f3aca15cd8ab9e3f61a31e7b942e82fcf0378fa1d3dea58',
    BASE / 'libqwen.dll': 'c29d0e69e9a6212cbade2f6056aed3c2257fdd140fdc3a4593bcc96de0c4d55b',
    BASE / 'CMakeFiles/qwen.dir/src/qwen.cpp.obj': '0d4954dbfae92d0433f7935409ebb0f9f30c1f30aec83093ae04a5f46ce1090c',
    BASE / 'CMakeFiles/qwen.dir/src/pipeline-codec.cpp.obj': '7b455cb15f09fc5d0bfa8666598ab99255ad299d6a30fd23c390dda105cec0e1',
    BASE / 'ggml/src/ggml.a': '70fbffa15feb71648433d3ce0b0a740e9e60d33e200ab6b340e5cc5e9dd5ae03',
    BASE / 'ggml/src/ggml-base.a': '5353586da613d5dd28fdbf0b264863c1b99fc1ed6b6d908cc82dec4b5d9f1fca',
    BASE / 'ggml/src/ggml-cpu.a': '05e61c4405a42fd2d9b0ba253fe5fea07d9fae335318799996b4249b075003f2',
}

# Both ABI probes and live admission use the exact same compiled constants.
COMPACT = r'''
#include "qwen.h"
#include <cstddef>
static constexpr int STUDIO_TALKER_KV = 1024;
extern "C" QT_API int qt_compact_kv_positions() { return STUDIO_TALKER_KV; }
extern "C" QT_API int qt_compact_context_fits(int prefill, int tokens) {
    return tokens > 0 && tokens <= 512 && prefill > 0 && prefill <= STUDIO_TALKER_KV - tokens;
}
extern "C" QT_API int qt_compact_layout(int field) {
    constexpr size_t sizes[] = {sizeof(qt_init_params), sizeof(qt_tts_params),
        sizeof(qt_audio), sizeof(qt_voice_ref), offsetof(qt_tts_params, seed),
        offsetof(qt_tts_params, on_chunk), offsetof(qt_tts_params, ref_T)};
    return field >= 0 && field < 7 ? static_cast<int>(sizes[field]) : -1;
}
'''
CHECK = r'''
    if (pt->talker_kv.max_seq_len != STUDIO_TALKER_KV ||
        !qt_compact_context_fits(s.prompt.T_ctx, params->max_new_tokens)) {
        qt_set_error("compact_context_limit: prefill=%d max_new_tokens=%d KV=%d",
                     s.prompt.T_ctx, params->max_new_tokens, pt->talker_kv.max_seq_len);
        e->slots.pop_back();
        return tts_admit_fail(job, QT_STATUS_INVALID_PARAMS);
    }
'''


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def sources(path):
    return sorted((f for f in path.rglob('*') if f.is_file() and f.suffix in ('.cpp', '.h', '.hpp')),
                  key=lambda p:p.as_posix())


def tree_hash(path):
    rows = ''.join(p.relative_to(path).as_posix() + ':' + sha(p) + '\n' for p in sources(path))
    return hashlib.sha256(rows.encode()).hexdigest()


def verify_inputs():
    if tree_hash(SOURCE) != SRC_SHA or tree_hash(HEADERS) != INC_SHA:
        raise RuntimeError('Las fuentes locales no corresponden al perfil fijado.')
    for p, digest in EXPECTED.items():
        if sha(p) != digest:
            raise RuntimeError('Cambió un artefacto de la compilación base: ' + p.name)


def patched(source):
    substitutions = [
        ('#include <cstring>', '#include <cstring>\n' + COMPACT),
        ('pt->talker.head_dim, 4096, pt->max_batch', 'pt->talker.head_dim, STUDIO_TALKER_KV, pt->max_batch'),
        ('s.perf.build_ms = t_build.ms();', 's.perf.build_ms = t_build.ms();\n' + CHECK),
    ]
    for old, new in substitutions:
        if source.count(old) != 1:
            raise RuntimeError('No se pudo aplicar de forma inequívoca el cambio: ' + old)
        source = source.replace(old, new)
    return source


def run(args, label):
    minimum = psutil.virtual_memory().available
    if minimum < 1024 * 2**20:
        raise RuntimeError('RAM insuficiente para iniciar el compilador.')
    start = time.monotonic()
    environment = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ['PATH'])
    peak = 0
    with (OUT / (label + '.log')).open('w', encoding='utf-8') as log:
        proc = subprocess.Popen([str(CXX), *map(str, args)], cwd=OUT, env=environment, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
        while proc.poll() is None:
            minimum = min(minimum, psutil.virtual_memory().available)
            try:
                root = psutil.Process(proc.pid)
                family = [root] + root.children(recursive=True)
                peak = max(peak, sum(p.memory_info().rss for p in family))
                if minimum < 640 * 2**20 or time.monotonic()-start > 180:
                    for p in reversed(family):
                        try:p.terminate()
                        except psutil.NoSuchProcess:pass
                    proc.wait(timeout=10)
                    raise RuntimeError('Compilador detenido por límite de recursos o tiempo.')
            except psutil.NoSuchProcess:
                pass
            time.sleep(.1)
    if proc.returncode:
        raise RuntimeError('Compilación fallida, revisar ' + label + '.log')
    return dict(step=label, minimum_available_bytes=minimum, peak_rss_sum_bytes=peak,
                elapsed_seconds=round(time.monotonic()-start, 3))


def check_dll(path):
    from server.engines.qwen_cpp import Init, TTS, Audio, Reference
    with os.add_dll_directory(str(TOOLS)), os.add_dll_directory(str(OUT)):
        dll = c.CDLL(str(path))
        dll.qt_init_default_params.argtypes = [c.POINTER(Init)]
        dll.qt_init_default_params.restype = None
        dll.qt_tts_default_params.argtypes = [c.POINTER(TTS)]
        dll.qt_tts_default_params.restype = None
        dll.qt_compact_context_fits.argtypes = [c.c_int, c.c_int]
        dll.qt_compact_kv_positions.argtypes = []
        dll.qt_compact_layout.argtypes = [c.c_int]
        kv = dll.qt_compact_kv_positions()
        layout = [dll.qt_compact_layout(i) for i in range(7)]
        expected = [c.sizeof(t) for t in (Init, TTS, Audio, Reference)]
        expected += [TTS.seed.offset, TTS.on_chunk.offset, TTS.ref_T.offset]
        if layout != expected or kv != 1024:
            raise RuntimeError('La DLL no coincide con el contrato de tamaños y offsets.')
        init = Init()
        options = TTS()
        dll.qt_init_default_params(c.byref(init))
        dll.qt_tts_default_params(c.byref(options))
        if init.abi_version != 6 or options.abi_version != 6:
            raise RuntimeError('Se requiere ABI 6.')
        cases = [(512,512,1),(513,512,0),(1,513,0),(1023,1,1),(1024,1,0),
                 (0,1,0),(1,0,0),(-1,1,0),(1,-1,0),(2147483647,1,0),(1,2147483647,0)]
        for p, n, valid in cases:
            if dll.qt_compact_context_fits(p,n) != valid:
                raise RuntimeError(f'Límite KV no verificado con {p} y {n}.')
        return dict(abi=init.abi_version, layout=layout, kv_positions=kv,
                    boundary_cases_passed=len(cases), model_loaded=False, native_default_tokens=options.max_new_tokens)


def main():
    verify_inputs()
    for directory in (OUT,COPY):
        if directory.resolve() != ENGINES.resolve() / directory.name:
            raise RuntimeError('Destino redirigido fuera del perfil de compilación.')
    manifest = OUT/'manifest.json'
    target = OUT/'libqwen.dll'
    if manifest.exists():
        previous = json.loads(manifest.read_text('utf-8'))
        if previous['dll_sha256'] != sha(target) or previous['patched_source_sha256'] != tree_hash(COPY/'src'):
            raise RuntimeError('Perfil ya existente con artefactos modificados.')
        print(check_dll(target), previous['dll_sha256'])
        return
    if target.exists():
        raise RuntimeError('Existe una DLL sin manifiesto. No se reemplazará.')
    if shutil.disk_usage(ENGINES).free < 256*2**20:
        raise RuntimeError('Espacio insuficiente para una compilación local.')
    OUT.mkdir(exist_ok=True)
    for f in sources(SOURCE):
        to = COPY / 'src' / f.relative_to(SOURCE)
        if not to.resolve().is_relative_to(COPY.resolve()):
            raise RuntimeError('Destino de fuente inesperado.')
        to.parent.mkdir(parents=True, exist_ok=True)
        if f.name == 'pipeline-tts.cpp':
            to.write_bytes(patched(f.read_text('utf-8')).encode())
        else:
            shutil.copyfile(f,to)
    shutil.copyfile(SOURCE.parent / 'LICENSE',COPY/'LICENSE')
    flags = ('-O3 -DNDEBUG -std=gnu++17 -fvisibility=hidden -fvisibility-inlines-hidden '
             '-Wall -Wextra -Wshadow -Wconversion -Wno-unused-parameter -Wno-unused-function '
             '-Wno-sign-conversion -DGGML_MAX_NAME=128 -DGGML_USE_CPU -DQWEN_BUILD '
             '-D_FORTIFY_SOURCE=2 -Dqwen_EXPORTS').split()
    obj = OUT/'pipeline-tts.cpp.obj'
    stats = [run([*flags, '-I', COPY/'src', '-isystem', HEADERS, '-c', COPY/'src/pipeline-tts.cpp',
                  '-o', obj], 'compile')]
    objects = BASE/'CMakeFiles/qwen.dir/src'
    libs = BASE/'ggml/src'
    stats.append(run(['-O3','-DNDEBUG','-shared','-Wl,--no-insert-timestamp','-o',target,
                      objects/'qwen.cpp.obj',obj,objects/'pipeline-codec.cpp.obj',
                      libs/'ggml.a',libs/'ggml-base.a',libs/'ggml-cpu.a',libs/'ggml-base.a',
                      *'-lpthread -lkernel32 -luser32 -lgdi32 -lwinspool -lshell32 -lole32 -loleaut32 -luuid -lcomdlg32 -ladvapi32'.split()], 'link'))
    tests = check_dll(target)
    verify_inputs()
    kv_per_token = 28 * 8 * 128 * 2 * 4
    report = dict(profile='qwen-cpu-compact-1024', device='CPU', abi=6, kv_positions=1024,
                  max_new_tokens=512, original_kv_positions=4096, kv_bytes=1024*kv_per_token,
                  kv_saved_bytes=3072*kv_per_token, dll_sha256=sha(target), base_dll_sha256=sha(BASE/'libqwen.dll'),
                  source_revision=REV, ggml_revision=GGML_REV, source_sha256=SRC_SHA, ggml_headers_sha256=INC_SHA,
                  patched_source_sha256=tree_hash(COPY/'src'), inputs={p.relative_to(ROOT).as_posix():h for p,h in EXPECTED.items()},
                  kv_estimate='28 layers, 8 KV heads, 128 head dim, 2 planes, CPU F32, one slot. No total RAM claim.',
                  steps=stats, verification=tests)
    manifest.write_text(json.dumps(report,indent=2),'utf-8')
    print(report['dll_sha256'], tests, stats)


if __name__ == '__main__':
    main()
