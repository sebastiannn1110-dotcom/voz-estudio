"""Admission safety boundaries use model costs and live system resources."""
from server.resources_v3 import assess_load,MIB,GIB

def observation(free_ram=2*GIB,free_commit=20*GIB):
 return {'ram_total_bytes':14*GIB,'ram_available_bytes':free_ram,'commit_limit_bytes':40*GIB,'commit_available_bytes':free_commit}

def test_low_ram_is_not_an_automatic_eight_gib_block():
 result=assess_load({'estimated_incremental_commit_bytes':6*GIB},observation())
 assert result['decision']=='CONTROLLED_LOAD'

def test_commit_exhaustion_blocks_even_with_physical_memory():
 assert assess_load({'estimated_incremental_commit_bytes':6*GIB},observation(10*GIB,2*GIB))['decision']=='WAIT'

def test_unknown_commit_or_existing_pressure_blocks():
 assert assess_load({'estimated_incremental_commit_bytes':GIB},observation(free_commit=None))['decision']=='WAIT'
 assert assess_load({'estimated_incremental_commit_bytes':GIB},observation(free_ram=300*MIB))['decision']=='WAIT'

def test_small_quantized_model_can_be_admitted_without_paging_estimate():
 assert assess_load({'estimated_incremental_commit_bytes':GIB},observation())['decision']=='ADMIT'
