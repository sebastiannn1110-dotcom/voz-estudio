"""CPU folding of a sparse text lookup. No TTS, ASR, acoustic data or network.

The native library retains the vetted 1024-position / 512-token compact ABI.
Only the requested Q6_K rows are copied from the GGUF read-only mapping.
"""
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compilar_qwen_compacto as base

OUT = base.ENGINES/'qwentts-cpp-cpu-compact-rows'
COPY = base.ENGINES/'cpp-compact-rows-source'
TALKER = base.ROOT/'models/qwentts-cpp/qwen-talker-0.6b-base-Q4_K_M.gguf'
HEADER_SIZE = 5954400
HEADER_SHA = 'dc6784c14031d9c9604049fa3f2b108244c8059b1d0cb974c821f670e354be33'
PRODUCT_SHA = 'd3ee6df39776a7864fa491f68f2a7c909024f1b5e3017f2394428b7110222777'
PROBE_SHA = 'c5a910eece01566c7526c83112a17cd9a10a922815b3149f5ad768c7e94522f0'
PATCHED_SHA = '62f56d66b008acb8c9ba56b8aaae039c0e8caee35a7767438c77077c22872afe'
ROW_BYTES = 1680
VOCAB = 151936
WIDTH = 2048
MIB = 2**20
TABLE = ROW_BYTES * VOCAB
ROW_CAP = 1024

GATHER = r'''
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>
#include "ggml.h"

static constexpr int TEXT_ROW_WIDTH = 2048;
static constexpr int TEXT_ROW_VOCAB = 151936;
static constexpr int TEXT_ROW_CAP = 1024;
static constexpr size_t TEXT_ROW_BYTES = 1680;

static bool row_lookup_ok(const ggml_tensor * table) {
    return table && table->type == GGML_TYPE_Q6_K && table->ne[0] == TEXT_ROW_WIDTH &&
        table->ne[1] == TEXT_ROW_VOCAB && table->ne[2] == 1 && table->ne[3] == 1 &&
        ggml_row_size(table->type, TEXT_ROW_WIDTH) == TEXT_ROW_BYTES &&
        table->nb[1] == TEXT_ROW_BYTES && ggml_nbytes(table) == TEXT_ROW_BYTES * TEXT_ROW_VOCAB;
}

static bool row_span_ok(const int32_t * ids, int count, size_t rows, size_t bytes) {
    if (!ids || count <= 0 || count > TEXT_ROW_CAP || rows == 0 || rows > TEXT_ROW_VOCAB ||
        bytes != rows * TEXT_ROW_BYTES) return false;
    for (int i=0; i<count; ++i) {
        if (ids[i]<0 || static_cast<size_t>(ids[i])>=rows) return false;
    }
    return true;
}

// Validate every index and bound before any memory access or temporary allocation.
// The second gather operates on the same Q6_K bytes with local row numbers.
static bool row_gather(const uint8_t * table, size_t rows, size_t bytes,
                       const int32_t * ids, int count,
                       std::vector<uint8_t>& out, std::vector<int32_t>& local_ids) {
    if (!table || !row_span_ok(ids,count,rows,bytes)) return false;
    out.resize(static_cast<size_t>(count)*TEXT_ROW_BYTES);
    local_ids.resize(static_cast<size_t>(count));
    for (int i=0; i<count; ++i) {
        std::memcpy(out.data()+static_cast<size_t>(i)*TEXT_ROW_BYTES,
                    table+static_cast<size_t>(ids[i])*TEXT_ROW_BYTES, TEXT_ROW_BYTES);
        local_ids[static_cast<size_t>(i)]=i;
    }
    return true;
}

static ggml_tensor * compact_lookup(ggml_context * ctx, int count, ggml_tensor ** rows_in, ggml_tensor ** ids_in) {
    *rows_in=ggml_new_tensor_2d(ctx,GGML_TYPE_Q6_K,TEXT_ROW_WIDTH,count);
    ggml_set_name(*rows_in,"selected_text_rows");
    ggml_set_input(*rows_in);
    *ids_in=ggml_new_tensor_1d(ctx,GGML_TYPE_I32,count);
    ggml_set_name(*ids_in,"prompt_text_ids");
    ggml_set_input(*ids_in);
    return ggml_get_rows(ctx,*rows_in,*ids_in);
}
'''
EXPORTS = r'''
extern "C" QT_API int qt_compact_embedding_bytes() { return TEXT_ROW_BYTES * TEXT_ROW_VOCAB; }
extern "C" QT_API int qt_compact_embedding_max_rows() { return TEXT_ROW_CAP; }
'''
METADATA = r'''
    // The GGUF owner retains metadata and read-only file mapping for the
    // lifetime of the Talker. This tensor is metadata only, never a backend input.
    tw->text_embedding = ggml_get_tensor(gf.meta, "talker.text_embd.weight");
    if (!row_lookup_ok(tw->text_embedding)) {
        qt_log(QT_LOG_ERROR, "[Talker] compact row lookup requires the exact Q4 Q6_K table");
        ggml_free(wctx.ctx);
        return false;
    }
'''
PREPARE = r'''
    const GGUFModel & mapped = pt->gguf_talker;
    const int64_t index = gguf_find_tensor(mapped.gguf,"talker.text_embd.weight");
    if (index<0 || !mapped.mapping || !row_lookup_ok(pt->talker.text_embedding)) return false;
    const size_t offset=gguf_get_tensor_offset(mapped.gguf,index);
    const size_t table_bytes=TEXT_ROW_VOCAB * TEXT_ROW_BYTES;
    if (mapped.data_offset>mapped.file_size ||
        offset>mapped.file_size-mapped.data_offset ||
        table_bytes>mapped.file_size-mapped.data_offset-offset) return false;
    std::vector<uint8_t> picked;
    std::vector<int32_t> local_ids;
    if (!row_gather(mapped.mapping+mapped.data_offset+offset, TEXT_ROW_VOCAB, table_bytes,
                    ids,count,picked,local_ids)) return false;
'''
PROBE = r'''
#include "studio-rows.h"
#include "ggml-backend.h"
#include "ggml-cpu.h"

extern "C" __declspec(dllexport) int qt_check_ids(const int32_t *ids,int count,size_t bytes) {
    return row_span_ok(ids,count,TEXT_ROW_VOCAB,bytes);
}

// Both graphs run on CPU using the same scheduler and Q6_K kernel as the
// production text lookup. Never constructs a Talker or projects a prompt.
static bool lookup(const uint8_t * table,int rows,const int32_t * ids,int count,
                   float * output, bool reduced) {
    std::vector<uint8_t> picked;
    std::vector<int32_t> remapped;
    if (!row_span_ok(ids,count,rows,TEXT_ROW_BYTES*rows)) return false;
    if (reduced && !row_gather(table,rows,TEXT_ROW_BYTES*rows,ids,count,picked,remapped)) return false;
    ggml_backend_t backend=ggml_backend_cpu_init();
    if (!backend) return false;
    ggml_backend_cpu_set_n_threads(backend,1);
    ggml_backend_sched_t sched=ggml_backend_sched_new(&backend,nullptr,1,64,false,true);
    ggml_init_params params={ggml_tensor_overhead()*64 + ggml_graph_overhead_custom(64,false),nullptr,true};
    ggml_context * ctx=ggml_init(params);
    if (!ctx || !sched) {
        if (ctx) ggml_free(ctx);
        if (sched) ggml_backend_sched_free(sched);
        ggml_backend_free(backend); return false;
    }
    ggml_tensor * rows_in=nullptr,*ids_in=nullptr,*out=nullptr;
    if (reduced) {
        out=compact_lookup(ctx,count,&rows_in,&ids_in);
    } else {
        rows_in=ggml_new_tensor_2d(ctx,GGML_TYPE_Q6_K,TEXT_ROW_WIDTH,rows);
        ggml_set_input(rows_in);
        ids_in=ggml_new_tensor_1d(ctx,GGML_TYPE_I32,count);
        ggml_set_input(ids_in);
        out=ggml_get_rows(ctx,rows_in,ids_in);
    }
    ggml_set_output(out);
    ggml_cgraph * graph=ggml_new_graph_custom(ctx,64,false);
    ggml_build_forward_expand(graph,out);
    bool ok=ggml_backend_sched_alloc_graph(sched,graph);
    if (ok) {
        ggml_backend_tensor_set(rows_in,reduced?picked.data():table,0,ggml_nbytes(rows_in));
        ggml_backend_tensor_set(ids_in,reduced?remapped.data():ids,0,ggml_nbytes(ids_in));
        ok=ggml_backend_sched_graph_compute(sched,graph)==GGML_STATUS_SUCCESS;
        if (ok) ggml_backend_tensor_get(out,output,0,ggml_nbytes(out));
    }
    ggml_backend_sched_reset(sched);ggml_backend_sched_free(sched);
    ggml_free(ctx);ggml_backend_free(backend);
    return ok;
}
extern "C" __declspec(dllexport) int qt_compare(const uint8_t * data,int rows,
                                                const int32_t * ids,int count,float * outputs) {
    if (!data || rows<1 || rows>512 || count<1 || count>1024 || !outputs) return 0;
    if (!lookup(data,rows,ids,count,outputs,false)) return 0;
    const size_t elements=static_cast<size_t>(count)*TEXT_ROW_WIDTH;
    if (!lookup(data,rows,ids,count,outputs+elements,true)) return 0;
    return std::memcmp(outputs,outputs+elements,elements*sizeof(float))==0;
}
'''


def once(source,old,new):
    if source.count(old)!=1:raise ValueError('Fuente no coincide con la versión prevista: '+old[:35])
    return source.replace(old,new)


def patch_file(path):
    source=path.read_text('utf-8')
    if path.name=='pipeline-tts.cpp':
        return once(base.patched(source),base.COMPACT,base.COMPACT+EXPORTS)
    if path.name=='talker-weights.h':
        source=once(source,'#include "gguf-weights.h"','#include "gguf-weights.h"\n#include "studio-rows.h"')
        return once(source,'    tw->text_embedding  = gf_load_tensor(&wctx, gf, "talker.text_embd.weight");',METADATA)
    if path.name=='prompt-builder.h':
        start=source.index('static bool project_text_ids_backend(')
        end=source.index('static void project_text_range(',start)
        fn=source[start:end]
        fn=once(fn,'    const int    hidden    = pt->talker.hidden_size;',PREPARE+'\n    const int    hidden    = pt->talker.hidden_size;')
        left=fn.index('    struct ggml_tensor * ids_in =')
        right=fn.index('    ggml_set_name(h, "prompt_text_embeds")')
        fn=fn[:left]+'''    ggml_tensor * ids_in=nullptr, * rows_in=nullptr;
    ggml_tensor * h=compact_lookup(gctx,count,&rows_in,&ids_in);
'''+fn[right:]
        fn=once(fn,'    ggml_backend_tensor_set(ids_in, ids, 0, (size_t) count * sizeof(int32_t));',
                '''    ggml_backend_tensor_set(rows_in,picked.data(),0,picked.size());
    ggml_backend_tensor_set(ids_in,local_ids.data(),0,local_ids.size()*sizeof(int32_t));''')
        return source[:start]+fn+source[end:]
    return source


def run(args,label):
    minimum=psutil.virtual_memory().available
    if minimum<1400*MIB:raise RuntimeError('Se necesitan al menos 1.400 MiB libres para compilar.')
    start=time.monotonic()
    env=dict(os.environ,PATH=str(base.TOOLS)+os.pathsep+os.environ['PATH'])
    peak=0
    with (OUT/(label+'.log')).open('w',encoding='utf-8') as log:
        proc=subprocess.Popen([str(base.CXX),*map(str,args)],cwd=OUT,env=env,stdin=subprocess.DEVNULL,
            stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        while proc.poll() is None:
            minimum=min(minimum,psutil.virtual_memory().available)
            try:
                p=psutil.Process(proc.pid)
                family=[p]+p.children(recursive=True)
                peak=max(peak,sum(x.memory_info().rss for x in family))
                if minimum<768*MIB or time.monotonic()-start>180:
                    for member in reversed(family):
                        try:member.terminate()
                        except psutil.NoSuchProcess:pass
                    proc.wait(timeout=10)
                    raise RuntimeError('Compilación detenida por presión de memoria o límite de tiempo.')
            except psutil.NoSuchProcess:pass
            time.sleep(.08)
    if proc.returncode:raise RuntimeError('Error de compilación en '+label+'.log')
    return dict(step=label,minimum_available_bytes=minimum,peak_rss_sum_bytes=peak,elapsed_seconds=round(time.monotonic()-start,3))


def compile_objects():
    base.verify_inputs()
    if shutil.disk_usage(base.ENGINES).free<256*MIB:raise RuntimeError('Se requieren 256 MiB de disco.')
    for p in (OUT,COPY):
        if p.resolve()!=base.ENGINES.resolve()/p.name:raise RuntimeError('Carpeta no local.')
    if (OUT/'manifest.json').exists():raise RuntimeError('Perfil ya construido.')
    OUT.mkdir(exist_ok=True)
    for f in base.sources(base.SOURCE):
        dest=COPY/'src'/f.relative_to(base.SOURCE)
        if not dest.resolve().is_relative_to(COPY.resolve()):raise RuntimeError('Destino de fuente inesperado.')
        dest.parent.mkdir(exist_ok=True,parents=True)
        if f.name in ('pipeline-tts.cpp','talker-weights.h','prompt-builder.h'):
            dest.write_bytes(patch_file(f).encode('utf-8'))
        else:shutil.copyfile(f,dest)
    (COPY/'src/studio-rows.h').write_bytes(GATHER.encode('utf-8'))
    (COPY/'src/rows-probe.cpp').write_bytes(PROBE.encode('utf-8'))
    shutil.copyfile(base.SOURCE.parent/'LICENSE',COPY/'LICENSE')
    flags=('-O3 -DNDEBUG -std=gnu++17 -fvisibility=hidden -fvisibility-inlines-hidden '
           '-Wall -Wextra -Wshadow -Wconversion -Wno-unused-parameter -Wno-unused-function '
           '-Wno-sign-conversion -DGGML_MAX_NAME=128 -DGGML_USE_CPU -DQWEN_BUILD '
           '-D_FORTIFY_SOURCE=2 -Dqwen_EXPORTS').split()
    objects=base.BASE/'CMakeFiles/qwen.dir/src'
    libs=base.BASE/'ggml/src'
    common=[libs/'ggml.a',libs/'ggml-base.a',libs/'ggml-cpu.a',libs/'ggml-base.a',
            *'-lpthread -lkernel32 -luser32 -lgdi32 -lwinspool -lshell32 -lole32 -loleaut32 -luuid -lcomdlg32 -ladvapi32'.split()]
    stats=[]
    for src,target,pre,post in [('rows-probe','test-rows',[],[]),
                                 ('pipeline-tts','libqwen',[objects/'qwen.cpp.obj'],[objects/'pipeline-codec.cpp.obj'])]:
        obj=OUT/(src+'.cpp.obj')
        stats.append(run([*flags,'-I',COPY/'src','-isystem',base.HEADERS,'-c',COPY/'src'/(src+'.cpp'),'-o',obj],src+'-compile'))
        stats.append(run(['-O3','-DNDEBUG','-shared','-Wl,--no-insert-timestamp','-o',OUT/(target+'.dll'),
                          *pre,obj,*post,*common],src+'-link'))
    base.verify_inputs()
    report=dict(steps=stats,patched_source_sha256=base.tree_hash(COPY/'src'),dll_sha256=base.sha(OUT/'libqwen.dll'),
                probe_sha256=base.sha(OUT/'test-rows.dll'))
    (OUT/'compile-report.json').write_text(json.dumps(report,indent=2),'utf-8')
    return report


def selected_tokens():
    """Read only bounded GGUF metadata; never instantiate or map a TTS model."""
    with TALKER.open('rb') as stream:header=stream.read(HEADER_SIZE)
    if len(header)!=HEADER_SIZE or hashlib.sha256(header).hexdigest()!=HEADER_SHA:
        raise ValueError('Los metadatos Q4 no corresponden a la revisión verificada.')
    info=lambda name:header.index(name)+len(name)
    dims=struct.unpack_from('<IQQIQ',header,info(b'talker.text_embd.weight'))
    if dims!=(2,WIDTH,VOCAB,14,364146944):raise ValueError('Tabla de texto Q6_K incompatible.')
    start=HEADER_SIZE+dims[-1]
    if TALKER.stat().st_size-start<TABLE:raise ValueError('Tensor incompleto.')
    def strings(key):
        offset=info(key)
        dtype,subtype,count=struct.unpack_from('<IIQ',header,offset)
        if (dtype,subtype)!=(9,8):raise ValueError('Tokenizador GGUF incompatible.')
        offset+=16
        for _ in range(count):
            size=struct.unpack_from('<Q',header,offset)[0];offset+=8
            yield header[offset:offset+size].decode()
            offset+=size
    normal=set(range(33,127))|set(range(161,173))|set(range(174,256))
    extra=[i for i in range(256) if i not in normal]
    encode={i:chr(i if i in normal else 256+extra.index(i)) for i in range(256)}
    vocab={word:i for i,word in enumerate(strings(b'tokenizer.ggml.tokens'))}
    merges={pair:i for i,pair in enumerate(strings(b'tokenizer.ggml.merges'))}
    def bpe(value):
        units=[encode[b] for b in value.encode()]
        while len(units)>1:
            options=[(merges.get(first+' '+second,10**9),i) for i,(first,second) in enumerate(zip(units,units[1:]))]
            rank,i=min(options)
            if rank==10**9:break
            units[i:i+2]=[units[i]+units[i+1]]
        return [vocab[x] for x in units]
    examples=['Sebastián',' llegó',' a',' Medellín',' alegría',' sorpresa',' furia',' miedo',
              ' nostalgia',' entusiasmo',' tristeza',' calma',' veintiuna',' ciento',' sesenta',
              ' pesos',' ¿',' ¡','?','!','…','1','2','3','\n','assistant','user']
    tokens={word:bpe(word) for word in examples}
    special={}
    for tag in ('im_start_id','im_end_id','tts_bos_id','tts_eos_id','tts_pad_id'):
        key=('qwen3-tts.text.'+tag).encode()
        dtype,value=struct.unpack_from('<II',header,info(key))
        if dtype!=4:raise ValueError('Tipo de token especial no compatible.')
        special[tag]=value
    ids=[0,*sum(tokens.values(),[]),*special.values(),VOCAB-1]
    if min(ids)<0 or max(ids)>=VOCAB:raise ValueError('Identificador de texto no válido.')
    with TALKER.open('rb') as stream:
        rows=[]
        for token in ids:
            stream.seek(start+token*ROW_BYTES)
            rows.append(stream.read(ROW_BYTES))
    fixture=b''.join(rows)
    if len(fixture)!=len(ids)*ROW_BYTES:raise ValueError('Filas incompletas.')
    return tokens,special,ids,fixture


def validate():
    import numpy as np
    if base.sha(OUT/'libqwen.dll')!=PRODUCT_SHA or base.sha(OUT/'test-rows.dll')!=PROBE_SHA:
        raise RuntimeError('Los binarios generados no coinciden con las huellas verificadas.')
    checks=base.check_dll(OUT/'libqwen.dll')
    tokens,special,ids,fixture=selected_tokens()
    with os.add_dll_directory(str(base.TOOLS)),os.add_dll_directory(str(OUT)):
        native=ct.CDLL(str(OUT/'libqwen.dll'))
        if native.qt_compact_embedding_max_rows()!=ROW_CAP or native.qt_compact_embedding_bytes()!=TABLE:
            raise RuntimeError('La DLL no corresponde al perfil de filas solicitado.')
        probe=ct.CDLL(str(OUT/'test-rows.dll'))
        probe.qt_check_ids.argtypes=[ct.c_void_p,ct.c_int,ct.c_size_t]
        probe.qt_compare.argtypes=[ct.c_void_p,ct.c_int,ct.c_void_p,ct.c_int,ct.c_void_p]
        checks_list=[(ids,len(ids),TABLE,1),([0,VOCAB-1],2,TABLE,1),([-1],1,TABLE,0),([VOCAB],1,TABLE,0),
            ([1,-1],2,TABLE,0),([0],0,TABLE,0),([0],-1,TABLE,0),([0],1,TABLE-1,0),([0],1,TABLE+1,0),
            ([0]*1024,1024,TABLE,1),([0]*1025,1025,TABLE,0),([2**31-1],1,TABLE,0),([-2**31],1,TABLE,0)]
        for vals,n,size,expected in checks_list:
            index=np.asarray(vals,dtype=np.int32)
            if probe.qt_check_ids(index.ctypes.data,n,size)!=expected:
                raise RuntimeError('Prueba de índices y desbordamiento fallida.')
        if probe.qt_check_ids(None,1,TABLE)!=0:raise RuntimeError('El validador aceptó un puntero nulo.')
        rows=np.frombuffer(fixture,dtype=np.uint8).copy()
        reference_hashes=[]
        test_sequences=[[0],[len(ids)-1],[1,1,0,2,3,2,1,0],list(range(len(ids))),
                        list(range(len(ids)-1,-1,-1)),[i%len(ids) for i in range(1024)]]
        for seq in test_sequences:
            indices=np.array(seq,dtype=np.int32)
            output=np.full((2,len(indices),WIDTH),np.nan,dtype=np.float32)
            if probe.qt_compare(rows.ctypes.data,len(ids),indices.ctypes.data,len(indices),output.ctypes.data)!=1:
                raise RuntimeError('La búsqueda de filas no coincide con la referencia.')
            if not np.isfinite(output).all() or output[0].tobytes()!=output[1].tobytes():
                raise RuntimeError('Diferencia entre filas Q6_K directas y seleccionadas.')
            reference_hashes.append(hashlib.sha256(output[0].tobytes()).hexdigest())
        checks.update(ggml_cpu_row_equivalence=True,reference_rows=len(ids),distinct_token_ids=len(set(ids)),
                      Spanish_tokens=tokens,special_tokens=special,checked_id_boundaries=len(checks_list)+1,
                      byte_exact_sequences=[len(seq) for seq in test_sequences],verified_output_sha256=reference_hashes,
                      full_tts_model_loaded=False,tts_inferences=0)
        return checks


def main():
    base.verify_inputs()
    for folder in (OUT,COPY):
        if folder.resolve()!=base.ENGINES.resolve()/folder.name:
            raise RuntimeError('Destino inesperado de compilación.')
    manifest=OUT/'manifest.json'
    if (OUT/'compile-report.json').exists():
        report=json.loads((OUT/'compile-report.json').read_text('utf-8'))
    else:
        if (OUT/'libqwen.dll').exists() or manifest.exists():
            raise ValueError('Existen artefactos sin un informe de compilación verificable.')
        report=compile_objects()
    if (report['dll_sha256']!=base.sha(OUT/'libqwen.dll') or report['probe_sha256']!=base.sha(OUT/'test-rows.dll')
        or report['patched_source_sha256']!=base.tree_hash(COPY/'src')
        or report['patched_source_sha256']!=PATCHED_SHA):
        raise ValueError('Los artefactos y los metadatos no coinciden.')
    checks=validate()
    report.update(profile='qwen-cpu-compact-rows',device='CPU',abi=6,kv_positions=1024,max_new_tokens=512,
        original_kv_positions=4096,kv_saved_bytes=672*MIB,kv_bytes=224*MIB,
        removed_embedding_copy_bytes=TABLE,estimated_admission_reduction_bytes=224*MIB,
        max_lookup_rows=ROW_CAP,lookup_row_bytes=ROW_BYTES,per_lookup_max_q6_host_and_backend_bytes=2*ROW_CAP*ROW_BYTES,
        estimated_peak_rss_verified=False,model_header_sha256=HEADER_SHA,source_revision=base.REV,
        ggml_revision=base.GGML_REV,source_sha256=base.SRC_SHA,ggml_headers_sha256=base.INC_SHA,
        base_dll_sha256=base.sha(base.BASE/'libqwen.dll'),verification=checks)
    if manifest.exists():
        if json.loads(manifest.read_text('utf-8'))!=report:raise RuntimeError('El manifiesto previo no coincide.')
    else:
        with manifest.open('x',encoding='utf-8') as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2)
    print(report['dll_sha256'],checks['checked_id_boundaries'],checks['byte_exact_sequences'],checks['distinct_token_ids'])


if __name__=='__main__':
    main()
