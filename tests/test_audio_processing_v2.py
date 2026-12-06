import hashlib
import numpy as np
import pytest
import soundfile as sf
from server.audio_processing import stats,process_sample,pronounce,segment_text

def make_audio(tmp_path,amplitude=.1,stereo=False,subtype='PCM_24'):
 sr=16000;x=amplitude*np.sin(2*np.pi*220*np.arange(sr*4)/sr)
 if stereo:x=np.column_stack([x,x*.5])
 path=tmp_path/'original.wav';sf.write(path,x,sr,subtype=subtype);return path
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def test_energy_does_not_certify_speech():
 result=stats(np.sin(np.arange(16000))*.2,16000)
 assert result['speech_verified'] is None and result['activity_method']=='energy_estimate'
 assert stats(np.zeros(1000),16000)['silence_fraction']==1
 assert stats(np.ones(1000),16000)['clipped_fraction']==1
@pytest.mark.parametrize('x,sr',[([],16000),([np.nan],16000),([np.inf],16000),([0],0)])
def test_bad_analysis(x,sr):
 with pytest.raises(ValueError):stats(x,sr)
def test_processing_preserves_original_and_caps_gain(tmp_path):
 source=make_audio(tmp_path,stereo=True);before=digest(source);dest=tmp_path/'derived.wav'
 result=process_sample(source,dest,.25,3.75,True)
 assert digest(source)==before==result['source_sha256']
 assert result['duration_seconds']==3.5 and result['channels']==1
 assert result['processing']['gain_db']==pytest.approx(6)
 assert sf.info(dest).subtype=='PCM_16' and result['analysis']['speech_verified'] is None
def test_loud_and_silent_samples(tmp_path):
 source=make_audio(tmp_path,.95);r=process_sample(source,tmp_path/'loud.wav',0,3,True)
 assert r['analysis']['peak']==pytest.approx(10**(-.15),abs=4e-5)
 source=make_audio(tmp_path,.00001);r=process_sample(source,tmp_path/'quiet.wav',0,3,True)
 assert not r['processing']['normalization_applied']
@pytest.mark.parametrize('start,end',[(-1,3),(0,2.99),(0,61),(0,5),(float('nan'),3),(0,float('inf')),(True,4)])
def test_invalid_segment_no_output(tmp_path,start,end):
 source=make_audio(tmp_path);dest=tmp_path/'derived.wav'
 with pytest.raises(ValueError):process_sample(source,dest,start,end)
 assert not dest.exists()
def test_no_overwrite(tmp_path):
 source=make_audio(tmp_path);before=digest(source)
 with pytest.raises(ValueError):process_sample(source,source,0,3)
 assert digest(source)==before
 dest=tmp_path/'exists.wav';dest.write_bytes(b'keep')
 with pytest.raises(FileExistsError):process_sample(source,dest,0,3)
 assert dest.read_bytes()==b'keep'
def test_pronunciation_single_pass():
 text='No uso SQL Server ni SQL2; SQL cuesta 1.234,56.'
 out,changes=pronounce(text,[{'source':'SQL','target':'ese cu ele'},{'source':'SQL Server','target':'SQL'}])
 assert out=='No uso SQL ni SQL2; ese cu ele cuesta 1.234,56.'
 assert len(changes)==2
@pytest.mark.parametrize('value',['no','NOT','sin','never',"don't",'isn’t','SQL2','²'])
def test_numbers_negations_rejected(value):
 for entry in [{'source':value,'target':'voz'},{'source':'voz','target':value}]:
  with pytest.raises(ValueError):pronounce('texto',[entry])
@pytest.mark.parametrize('text,limit',[('',1),(' \n\t ',1),('Dr. Pérez pagó 1 234,56. Luego habló con Mr. Smith.',12),('Son las 3.14. Sigue igual.\r\n¿Otra frase? Sí.',15),('Ejemplo p. ej. concreto y EE. UU. unidos.',8),('x'*400,20)])
def test_segmentation_lossless(text,limit):
 chunks=segment_text(text,limit);assert ''.join(chunks)==text;assert all(chunks)
 for first,second in zip(chunks,chunks[1:]):assert not first.rstrip().endswith(('Dr.','Mr.','p.','ej.','EE.','UU.'))
def test_sentence_boundary_preferred():assert segment_text('Hola. Sigue una frase bastante larga.',16)[0]=='Hola. '
