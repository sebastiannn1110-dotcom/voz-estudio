"""Structural audio fidelity checks; these do not prove spoken word accuracy."""
import hashlib
import wave
from pathlib import Path
from server.speech_plan import segment_spoken, digest

QWEN_SPEED_RANGE = (.8, 1.25)


def qwen_reading_speed(request):
    """Validate the local complete-segment route before any Qwen execution.

    Piper owns its native length_scale and must never enter this processor.
    """
    if request.get('engine_id') not in ('qwen','qwen_cpp'):
        return 1.
    import math
    settings=request.get('settings',{});speed=settings.get('speed',1)
    if type(speed) not in (int,float) or not math.isfinite(speed) or not QWEN_SPEED_RANGE[0]<=speed<=QWEN_SPEED_RANGE[1]:
        raise ValueError('Qwen speed must be a finite number between 0.8 and 1.25')
    if speed!=1 and settings.get('delivery_mode','complete')!='complete':
        raise ValueError('Qwen speed adjustment requires complete delivery')
    return float(speed)


def stretch_pcm16(pcm,sr,speed):
    """Pitch-preserving WSOLA for newly synthesized mono PCM16 segments only.

    Speed one is an exact bypass, including its bytes object. Other speeds use
    waveform similarity and overlap-add, never resampling. Segment endpoints
    are anchored to the source; explicit pauses and reused chunks bypass this
    function. Acoustic quality still requires listening with real speech.
    """
    import math
    if type(speed) not in (int,float) or not math.isfinite(speed) or not QWEN_SPEED_RANGE[0]<=speed<=QWEN_SPEED_RANGE[1]:
        raise ValueError('Unsupported PCM speed')
    if speed==1:
        return pcm
    if not isinstance(pcm,bytes) or not pcm or len(pcm)%2 or type(sr) is not int or not 8000<=sr<=96000:
        raise ValueError('Speed adjustment requires nonempty mono PCM16 and a valid sample rate')
    import numpy as np
    source=np.frombuffer(pcm,dtype='<i2').astype(np.float64)
    frames=len(source);target=round(frames/speed)
    if min(frames,target)<32:
        raise ValueError('Audio segment is too short for pitch-preserving speed adjustment')
    # A bounded 40 ms window, shortened for tiny segments. Half-window overlap
    # supplies a stable reference without shifting the sample rate or pitch.
    window=min(round(sr*.04),min(frames,target)//3)
    window=max(8,window-window%2);hop=window//2
    search=min(round(sr*.008),hop)
    positions=list(range(0,target-window+1,hop))
    if positions[-1]!=target-window:positions.append(target-window)
    output=np.zeros(target,dtype=np.float64);weight=np.zeros(target,dtype=np.float64)
    taper=np.hanning(window+2)[1:-1];previous_end=0
    for position in positions:
        expected=min(frames-window,round(position*speed))
        if position==0:
            selected=0
        elif position==target-window:
            selected=frames-window
        else:
            selected=expected
            overlap=min(window,previous_end-position)
            if overlap>=8:
                reference=output[position:position+overlap]/weight[position:position+overlap]
                reference=reference-reference.mean();energy=float(reference@reference)
                if energy>1e-12:
                    low=max(0,expected-search);high=min(frames-window,expected+search)
                    candidates=source[low:high+overlap]
                    sums=np.concatenate(([0.],np.cumsum(candidates)))
                    squares=np.concatenate(([0.],np.cumsum(candidates*candidates)))
                    energies=np.maximum(0.,squares[overlap:]-squares[:-overlap]-(sums[overlap:]-sums[:-overlap])**2/overlap)
                    correlation=np.correlate(candidates,reference,mode='valid')
                    scores=correlation/np.sqrt(np.maximum(energy*energies,1e-24))
                    # Equal waveforms choose the closest position, keeping
                    # silence and periodic tones close to the requested timing.
                    scores-=1e-7*np.abs(np.arange(low,high+1)-expected)
                    selected=low+int(np.argmax(scores))
        envelope=taper.copy()
        if position==0:envelope[:hop]=1.
        if position==target-window:envelope[hop:]=1.
        output[position:position+window]+=source[selected:selected+window]*envelope
        weight[position:position+window]+=envelope
        previous_end=position+window
    if np.any(weight<=0):raise ValueError('Incomplete speed-adjusted PCM coverage')
    return np.rint(output/weight).clip(-32768,32767).astype('<i2').tobytes()


def qwen_pcm16(samples,settings):
    """Limit new Studio peaks before PCM conversion, independently of callback size."""
    import numpy as np
    if 'interpret_quoted_emotions' in settings:
        mask=np.abs(samples)>.90
        if np.any(mask):
            samples=samples.copy()
            peaks=samples[mask]
            samples[mask]=np.sign(peaks)*(.90+.085*np.tanh((np.abs(peaks)-.90)/.085))
    return (np.clip(samples,-1,32767/32768)*32768).astype('<i2').tobytes()


def request_segments(request):
    text=request['text'];plan=request['settings'].get('_speech_plan')
    parts=plan['segments'] if plan else segment_spoken(text)
    position=0
    if not parts:raise ValueError('Empty segment plan')
    for i,s in enumerate(parts):
        if s['seq']!=i or s['start']!=position or s['end']!=position+len(s['text']) or not s['text'].strip() or digest(s['text'])!=s['text_sha256']:
            raise ValueError('Invalid segment identity, ordering, offsets or digest')
        if s.get('style','neutral')!='neutral' or str(i) in request['settings'].get('_style_references',{}):
            if request.get('engine_id') not in ('qwen','qwen_cpp'):raise ValueError('Unsupported engine style')
            from server.engines.qwen_cpp import reference_for_segment
            ref=reference_for_segment(request,s)
            if s.get('intensity') is not None and s['intensity']!=ref.get('intensity'):
                raise ValueError('Reference does not match requested intensity')
        position=s['end']
    if ''.join(s['text'] for s in parts)!=text:raise ValueError('Incomplete segment coverage')
    return parts

def authorize_execution(request,segment):
    callback=request.get('_authorize_execution')
    if callback:callback({'segment_id':segment['seq'],'text_sha256':segment['text_sha256'],'engine':request['engine_id']})

class AccountedSession:
    """Piper may run ONNX once per internal sentence; charge before every run."""
    def __init__(self,session,request,segment):
        self.session=session;self.request=request;self.segment=segment;self.calls=0
    def __getattr__(self,name):return getattr(self.session,name)
    def run(self,*args,**kwargs):
        callback=self.request.get('_authorize_execution')
        if callback:callback(dict(segment_id=self.segment['seq'],text_sha256=self.segment['text_sha256'],engine='piper',sub_execution=self.calls))
        self.calls+=1
        return self.session.run(*args,**kwargs)

class PcmAssembly:
    def __init__(self, output, sr, wire, started):
        self.output=Path(output);self.sr=sr;self.wire=wire;self.started=started
        self.chunks=[];self.pcm=[];self.frames=0
    def append(self,pcm,segment_id,kind='speech'):
        import time
        if not pcm or len(pcm)%2:raise ValueError('Empty or invalid PCM chunk')
        if (self.frames*2+len(pcm))*2>120*1024*1024:raise ValueError('Generated audio exceeded reserved storage')
        seq=len(self.chunks);path=self.output.with_name(self.output.stem+f'.chunk-{seq:04d}.wav')
        with wave.open(str(path),'wb') as part:
            part.setparams((1,2,self.sr,0,'NONE','not compressed'));part.writeframes(pcm)
        item=dict(seq=seq,segment_id=segment_id,kind=kind,sample_rate=self.sr,frames=len(pcm)//2,
                  duration_seconds=len(pcm)/(2*self.sr),size_bytes=path.stat().st_size,
                  sha256=hashlib.sha256(path.read_bytes()).hexdigest(),worker_ready_ms=(time.perf_counter()-self.started)*1000)
        self.pcm.append(pcm);self.frames+=item['frames'];self.chunks.append(item);self.wire({'event':'chunk','chunk':item})
    def pause(self,ms,segment_id):
        if ms:self.append(b'\0\0'*round(self.sr*ms/1000),segment_id,'pause')
    def finish(self,segments,results):
        if len(results)!=len(segments) or any(r['speech_frames']<1 for r in results):raise ValueError('At least one segment has no generated speech')
        if [r['segment_id'] for r in results]!=list(range(len(segments))):raise ValueError('Missing or duplicated segments')
        import time
        assembly_start=time.perf_counter()
        pcm=b''.join(self.pcm)
        with wave.open(str(self.output),'wb') as complete:
            complete.setparams((1,2,self.sr,0,'NONE','not compressed'));complete.writeframes(pcm)
        return dict(assembly_write_ms=(time.perf_counter()-assembly_start)*1000,chunks=self.chunks,chunk_count=len(self.chunks),segments=results,segment_count=len(results),
                    duration_seconds=self.frames/self.sr,sample_rate=self.sr,
                    first_sentence_ready_ms=self.chunks[0]['worker_ready_ms'],
                    completion=dict(all_segments_generated=True,planned_segments=len(segments),generated_segments=len(results),
                                    assembled_frames=self.frames,chunk_frames=sum(c['frames'] for c in self.chunks),
                                    assembly_verified=True,linguistic_content_verified=None,engine_eos_verified=None))

def verify_result(plan,result,output):
    expected=plan['segments'];actual=result.get('segments',[]);chunks=result.get('chunks',[])
    if result.get('input_text_sha256')!=plan['spoken_sha256'] or result.get('input_encoding')!='utf-8':
        raise ValueError('Worker input does not match UTF-8 spoken text')
    completion=result.get('completion',{})
    assembled=completion.get('all_segments_generated')
    if result.get('revision'):
        reused=result['revision'].get('reused_segments',[])
        assembled=(completion.get('all_segments_assembled') and completion.get('generated_segments')==1
                   and [s.get('segment_id') for s in actual if s.get('reused')]==reused
                   and set(reused)==set(range(len(expected)))-{result['revision']['segment_id']})
    if len(actual)!=len(expected) or not assembled:
        raise ValueError('Incomplete generation: missing segment results')
    for s,r in zip(expected,actual):
        if r.get('segment_id')!=s['seq'] or r.get('text_sha256')!=s['text_sha256'] or r.get('speech_frames',0)<=0:
            raise ValueError('Incomplete generation: segment identity or audio missing')
    if [c['seq'] for c in chunks]!=list(range(len(chunks))):raise ValueError('Chunk ordering or duplication')
    ids=[x.get('segment_id') for x in chunks]
    if any(not isinstance(i,int) or not 0<=i<len(expected) for i in ids) or ids!=sorted(ids):raise ValueError('Chunk segment identity or ordering')
    for r in actual:
        if r['speech_frames']!=sum(x['frames'] for x in chunks if x['segment_id']==r['segment_id'] and x.get('kind')=='speech'):raise ValueError('Segment frames differ from delivered chunks')
    total=0
    for chunk in chunks:
        if chunk.get('kind') not in ('speech','pause') or chunk['sample_rate']!=result['sample_rate'] or chunk['frames']<=0:raise ValueError('Invalid chunk format or kind')
        path=Path(output).with_name(Path(output).stem+f".chunk-{chunk['seq']:04d}.wav")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=chunk['sha256']:raise ValueError('Chunk missing or changed')
        with wave.open(str(path),'rb') as f:
            if f.getnframes()!=chunk['frames'] or f.getframerate()!=chunk['sample_rate'] or f.getnchannels()!=1 or f.getsampwidth()!=2:raise ValueError('Chunk format mismatch')
        total+=chunk['frames']
    with wave.open(str(output),'rb') as f:
        if f.getnframes()!=total or f.getframerate()!=result['sample_rate'] or f.getnchannels()!=1 or f.getsampwidth()!=2 or total==0:raise ValueError('Final WAV is incomplete')
    # Compare PCM, not merely duration; catches final assembly reorder/duplicate bugs.
    with wave.open(str(output),'rb') as final:
        for chunk in chunks:
            path=Path(output).with_name(Path(output).stem+f".chunk-{chunk['seq']:04d}.wav")
            with wave.open(str(path),'rb') as part:
                pcm=part.readframes(part.getnframes())
                if len(pcm)!=2*chunk['frames']:raise ValueError('Truncated PCM payload')
                if final.readframes(chunk['frames'])!=pcm:raise ValueError('Final PCM differs from ordered chunks')
    return True
