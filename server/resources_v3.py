"""Windows resource observations and bounded admission, without a fixed 8 GiB gate."""
import ctypes,json,math,os,struct,time
from ctypes import wintypes
from pathlib import Path
import psutil
MIB=2**20;GIB=2**30
class PerformanceInfo(ctypes.Structure):
 _fields_=[('cb',wintypes.DWORD)]+[(k,ctypes.c_size_t) for k in ('CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache','KernelTotal','KernelPaged','KernelNonpaged','PageSize')]+[(k,wintypes.DWORD) for k in ('HandleCount','ProcessCount','ThreadCount')]
def snapshot(pid=None):
 mem=psutil.virtual_memory();swap=psutil.swap_memory()
 result={'monotonic_seconds':time.monotonic(),'ram_total_bytes':mem.total,'ram_available_bytes':mem.available,'cpu_percent':psutil.cpu_percent(None),'commit_total_bytes':None,'commit_limit_bytes':None,'commit_available_bytes':None,'swap_used_bytes':swap.used,'pagefile_io_bytes_per_second':None,'pagefile_io_missing_reason':'No pagefile-specific I/O instrument installed; PDH paging counters include mapped-file paging.','rss_process_sum_bytes':None,'private_process_sum_bytes':None,'page_faults_process_sum':None}
 if os.name=='nt':
  p=PerformanceInfo();p.cb=ctypes.sizeof(p)
  if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(p),p.cb):
   result.update(commit_total_bytes=p.CommitTotal*p.PageSize,commit_limit_bytes=p.CommitLimit*p.PageSize,commit_available_bytes=(p.CommitLimit-p.CommitTotal)*p.PageSize)
 if pid:
  try:
   root=psutil.Process(pid);family=[root]+root.children(recursive=True);infos=[p.memory_info() for p in family]
   result.update(process_id=pid,process_created_at=root.create_time(),rss_process_sum_bytes=sum(m.rss for m in infos),private_process_sum_bytes=sum(getattr(m,'private',m.vms) for m in infos),page_faults_process_sum=sum(getattr(m,'num_page_faults',0) for m in infos),rss_note='Sum of process RSS can double-count shared pages.')
  except psutil.Error:pass
 return result
class PagingCounters:
 def __init__(self):
  self.query=ctypes.c_void_p();self.counters={};self.error=None
  try:
   self.dll=ctypes.WinDLL('pdh');status=self.dll.PdhOpenQueryW(None,0,ctypes.byref(self.query))
   if status:raise OSError(status,'PdhOpenQueryW')
   for name in ('Pages Input/sec','Pages Output/sec','Page Reads/sec','Page Writes/sec'):
    counter=ctypes.c_void_p();code=self.dll.PdhAddEnglishCounterW(self.query,ctypes.c_wchar_p('\\Memory\\'+name),0,ctypes.byref(counter))
    if code:raise OSError(code,'PdhAddEnglishCounterW')
    self.counters[name]=counter
   self.dll.PdhCollectQueryData(self.query)
  except (AttributeError,OSError) as exc:self.error=str(exc)
 def sample(self):
  if self.error:return {'paging_rates':None,'paging_error':self.error}
  class Value(ctypes.Structure):_fields_=[('status',wintypes.DWORD),('value',ctypes.c_double)]
  self.dll.PdhCollectQueryData(self.query);rates={}
  for name,counter in self.counters.items():
   v=Value();code=self.dll.PdhGetFormattedCounterValue(counter,0x200,None,ctypes.byref(v));rates[name]=v.value if not code and v.status in (0,1) and math.isfinite(v.value) else None
  return {'paging_rates':rates,'paging_error':None}
 def close(self):
  if self.query.value:self.dll.PdhCloseQuery(self.query);self.query=ctypes.c_void_p()
def weight_estimate(folder):
 files=[];total=0
 for path in Path(folder).rglob('*.safetensors'):
  with path.open('rb') as f:header=json.loads(f.read(struct.unpack('<Q',f.read(8))[0]))
  floats=0;other=0;types={}
  for name,tensor in header.items():
   if name=='__metadata__':continue
   count=math.prod(tensor['shape']);dtype=tensor['dtype'];types[dtype]=types.get(dtype,0)+count
   if dtype in {'F16','BF16','F32','F64'}:floats+=count*4
   else:other+=tensor['data_offsets'][1]-tensor['data_offsets'][0]
  size=floats+other;total+=size;files.append({'path':path.relative_to(folder).as_posix(),'disk_bytes':path.stat().st_size,'float32_runtime_weight_bytes':size,'elements_by_dtype':types})
 return {'files':files,'float32_runtime_weights_bytes':total,'estimated_incremental_commit_bytes':total+1536*MIB,'estimate_uncertainty':'Runtime buffers, attention and allocator are estimated, not measured. Resident bytes depend on Windows paging.'}
def assess_load(estimate,obs):
 ram_reserve=max(512*MIB,int(obs['ram_total_bytes']*.035));commit_reserve=max(GIB,int((obs['commit_limit_bytes'] or 0)*.03));needed=estimate['estimated_incremental_commit_bytes']
 reasons=[]
 if obs['commit_available_bytes'] is None:reasons.append('Windows commit could not be measured.')
 elif obs['commit_available_bytes']<needed+commit_reserve:reasons.append('Insufficient commit headroom for measured weights, runtime estimate and OS reserve.')
 if obs['ram_available_bytes']<ram_reserve*1.5:reasons.append('System already below physical safety reserve plus admission margin.')
 return {'decision':'WAIT' if reasons else 'ADMIT' if obs['ram_available_bytes']>needed+ram_reserve else 'CONTROLLED_LOAD','reasons':reasons,'ram_reserve_bytes':ram_reserve,'commit_reserve_bytes':commit_reserve,'estimate':estimate,'observation':obs,'timeout_seconds':180,'maximum_process_private_bytes':needed+2*GIB}
def assess_cpp_cold_load(estimate,obs):
 # The GGUF CPU worker allocates resident weight/codec buffers on cold load.
 # A real 2 GiB available run hit the unchanged 256 MiB emergency guard.
 # Check its existing model-dependent estimate before loading, not a fixed 8 GiB gate.
 result=assess_load(estimate,obs)
 required=estimate['estimated_incremental_commit_bytes']+result['ram_reserve_bytes']
 result['required_available_ram_bytes']=required
 if obs['ram_available_bytes']<required:
  result['decision']='WAIT'
  result['reasons'].append('Insufficient physical RAM for the GGUF cold-load estimate and OS reserve.')
 return result

def stop_message(reason):
 if reason in {'critical_physical_memory_pressure','sustained_physical_memory_pressure','memory_pressure'}:
  return 'La RAM disponible cayó por debajo del margen seguro. Se detuvo la voz para proteger el equipo. Cierre aplicaciones que no utilice antes de volver a intentarlo.'
 if reason in {'commit_safety_reserve','process_private_memory_limit'}:
  return 'Se alcanzó el límite seguro de memoria durante la generación. No se reintentó ni se cambió de voz.'
 if reason in {'watchdog_timeout','generation_timeout'}:
  return 'La generación alcanzó su límite de tiempo y se detuvo. No se reintentó automáticamente.'
 if reason=='cancelled':return 'La generación de voz se canceló.'
 return 'La generación se detuvo por una protección del motor: '+reason
class Watchdog:
 def __init__(self,pid,admission,timeout=180):
  self.pid=pid;self.created=psutil.Process(pid).create_time();self.admission=admission;self.timeout=timeout;self.started=time.monotonic();self.low_since=None;self.paging=PagingCounters();self.observations=[]
 def sample(self):
  obs=snapshot(self.pid);obs.update(self.paging.sample());self.observations.append(obs);elapsed=time.monotonic()-self.started
  low=obs['ram_available_bytes']<self.admission['ram_reserve_bytes'];self.low_since=(self.low_since or time.monotonic()) if low else None
  reason=None
  if obs['ram_available_bytes']<256*MIB:reason='critical_physical_memory_pressure'
  elif obs['commit_available_bytes'] is not None and obs['commit_available_bytes']<self.admission['commit_reserve_bytes']:reason='commit_safety_reserve'
  elif self.low_since and time.monotonic()-self.low_since>3:reason='sustained_physical_memory_pressure'
  elif (obs['private_process_sum_bytes'] or 0)>self.admission['maximum_process_private_bytes']:reason='process_private_memory_limit'
  elif elapsed>self.timeout:reason='watchdog_timeout'
  return reason
 def terminate(self):
  try:
   proc=psutil.Process(self.pid)
   if proc.create_time()!=self.created:return
   family=proc.children(recursive=True)+[proc]
   for p in family:
    try:p.terminate()
    except psutil.NoSuchProcess:pass
   _,alive=psutil.wait_procs(family,timeout=3)
   for p in alive:
    try:p.kill()
    except psutil.NoSuchProcess:pass
  except psutil.NoSuchProcess:pass
 def close(self):self.paging.close()
