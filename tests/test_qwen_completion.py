"""Native ABI contract doubles only: no DLL load, reference or model inference."""
import ctypes as c
from pathlib import Path
import numpy as np
import pytest
from server.engines.qwen_cpp import QwenCpp,TTS,FP
from server.speech_plan import prepare_speech

@pytest.mark.parametrize('mode',['ok','missing_eos','duplicate_eos','stale_eos','empty','limit'])
def test_native_completion_is_required_per_call(tmp_path,monkeypatch,mode):
    monkeypatch.setenv('AVS_CPP_MAX_NEW_TOKENS','64')
    engine=QwenCpp.__new__(QwenCpp);engine.handle=None;engine.talker=Path('fixture.gguf');engine.codec=Path('codec.gguf');engine.use_fa=True;engine.eos_steps=[999]
    engine.reference=lambda voice:(np.zeros(1024,dtype=np.float32),np.zeros(16,dtype=np.int32),1,'fixture',0)
    class Native:
        def qt_tts_default_params(self,p):c.cast(p,c.POINTER(TTS)).contents.abi_version=6
        def qt_audio_free(self,p):pass
        def qt_version(self):return b'fixture-no-model'
        def qt_synthesize(self,handle,p,audio):
            params=c.cast(p,c.POINTER(TTS)).contents
            assert engine.eos_steps==[] # Previous request evidence must be cleared.
            if mode not in ('missing_eos','stale_eos'):engine.eos_steps.extend([10,10] if mode=='duplicate_eos' else [10])
            count=0 if mode=='empty' else 63*1920 if mode=='limit' else 100
            if count:
                x=np.ones(count,dtype=np.float32)*.01
                callback=c.CFUNCTYPE(c.c_bool,FP,c.c_int,c.c_void_p)(params.on_chunk)
                assert callback(x.ctypes.data_as(FP),count,None)
            return 0
    engine.lib=Native();plan=prepare_speech('No confirmes.')
    request=dict(text=plan['spoken_text'],settings={'_speech_plan':plan},output=str(tmp_path/'clip.wav'),engine_id='qwen_cpp',voice={})
    if mode=='ok':assert engine.synthesize(request,lambda event:None)['completion']['engine_eos_verified']
    else:
        with pytest.raises(RuntimeError,match='no audio|token_limit|completion_unverified'):engine.synthesize(request,lambda event:None)
