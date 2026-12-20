"""Admission safety boundaries use model costs and live system resources."""
from server.resources_v3 import assess_load,MIB,GIB
from server.resources_v3 import assess_cpp_cold_load,stop_message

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

def test_cpp_rejects_the_observed_failed_cold_load_without_weakening_watchdog():
 estimate={'estimated_incremental_commit_bytes':2530668416}
 result=assess_cpp_cold_load(estimate,observation(free_ram=2016100352))
 assert result['decision']=='WAIT'
 assert result['required_available_ram_bytes']==2530668416+512*MIB
 assert result['ram_reserve_bytes']==512*MIB

def test_cpp_cold_load_is_model_dependent_and_admits_sufficient_memory():
 estimate={'estimated_incremental_commit_bytes':2530668416}
 assert assess_cpp_cold_load(estimate,observation(free_ram=3*GIB))['decision']=='ADMIT'
 assert assess_cpp_cold_load({'estimated_incremental_commit_bytes':GIB},observation())['decision']=='ADMIT'

def test_memory_timeout_and_cancel_have_distinct_messages():
 assert 'RAM' in stop_message('critical_physical_memory_pressure')
 assert 'tiempo' in stop_message('generation_timeout')
 assert 'canceló' in stop_message('cancelled')
