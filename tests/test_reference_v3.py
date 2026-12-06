import numpy as np
import pytest
from server.engines.qwen_cpp import validate_reference,segment_text

def test_native_reference_shape_is_checked_before_ffi():
 validate_reference(np.ones(1024,dtype=np.float32),np.zeros(1600,dtype=np.int32),100)
 with pytest.raises(ValueError):validate_reference(np.ones(1024,dtype=np.float32),np.zeros(1599,dtype=np.int32),100)
 with pytest.raises(ValueError):validate_reference(np.ones(1024,dtype=np.float64),np.zeros(1600,dtype=np.int32),100)
 with pytest.raises(ValueError):validate_reference(np.full(1024,np.nan,dtype=np.float32),np.zeros(1600,dtype=np.int32),100)
 with pytest.raises(ValueError):validate_reference(np.ones(1024,dtype=np.float32),np.full(1600,99999,dtype=np.int32),100)

def test_long_segmentation_preserves_all_tokens_and_short_inputs():
 short='¿Confirmamos el jueves? No cambies la fecha.'
 assert segment_text(short)==[short]
 text=('¿Qué cambia si movemos la reunión? No confirmes la reserva todavía. ')*12
 parts=segment_text(text)
 assert ' '.join(parts).split()==text.split()
 assert all(len(p.split())<=35 for p in parts)
