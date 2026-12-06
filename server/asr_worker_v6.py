"""One offline CPU ASR job. Process exit releases CTranslate2 weights."""
import hashlib, json, sys, time, wave
from importlib.metadata import version
from pathlib import Path
import numpy as np
import av
from faster_whisper import WhisperModel

def run(source, target, model_dir):
    start = time.perf_counter()
    def progress(stage):
        Path(str(target)+'.stage').write_text(stage, encoding='utf-8')
    progress('loading')
    model = WhisperModel(str(model_dir), device='cpu', compute_type='int8', cpu_threads=2,
                         num_workers=1, local_files_only=True)
    loaded = time.perf_counter()
    chunks = []
    with av.open(str(source)) as container:
        resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
        for frame in container.decode(audio=0):
            chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    pcm = np.concatenate(chunks).astype(np.int16)
    waveform = pcm.astype(np.float32) / 32768
    decoded = time.perf_counter()
    progress('inference_started')
    segments, info = model.transcribe(waveform, language='es', beam_size=1,
                                     vad_filter=True, condition_on_previous_text=False)
    # faster-whisper is lazy: exhaust the generator inside the measured interval.
    rows = [dict(start=s.start, end=s.end, text=s.text, avg_logprob=s.avg_logprob,
                 no_speech_prob=s.no_speech_prob) for s in segments]
    finished = time.perf_counter()
    result = dict(text=' '.join(s['text'].strip() for s in rows).strip(), segments=rows,
                  decoded_pcm_sha256=hashlib.sha256(pcm.tobytes()).hexdigest(),
                  decoded_sample_rate=16000, decoded_samples=len(pcm),
                  duration_after_vad=info.duration_after_vad,
                  load_ms=(loaded-start)*1000, decode_ms=(decoded-loaded)*1000,
                  inference_ms=(finished-decoded)*1000, worker_total_ms=(finished-start)*1000,
                  language='es', compute_type='int8', cpu_threads=2, beam_size=1,
                  segments_fully_consumed=True, local_files_only=True,
                  runtime_versions={name:version(name) for name in ('faster-whisper','ctranslate2','av','numpy')})
    Path(target).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    progress('completed')

if __name__ == '__main__':
    run(*sys.argv[1:4])
