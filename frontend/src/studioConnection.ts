export type StudioConnection='starting'|'online'|'offline'|'login';

export class ConnectionError extends Error {
  constructor(readonly state:'offline'|'login'){
    super(state==='login'?'La sesión local terminó. Vuelve a entrar al estudio.':'No se pudo contactar con el estudio local.');
  }
}

// Never retry a request here. A disconnected generation may already be in the queue.
export async function api(path:string,method='GET',body?:any){
  const form=body instanceof FormData;
  const payload=form?body:body===undefined?undefined:JSON.stringify(body);
  let res:Response;
  try {
    res=await fetch('/api/v1'+path,{
      method,credentials:'same-origin',headers:form?{}:{'Content-Type':'application/json'},body:payload,
      signal:method==='GET'?AbortSignal.timeout(15000):undefined,redirect:'error',
    });
  } catch {throw new ConnectionError('offline')}
  if(res.status===401)throw new ConnectionError('login');
  if(!res.ok&&path==='/auth/session')throw new Error('No se pudo iniciar la sesión. Comprueba la clave local o espera un minuto.');
  let data;
  try {data=await res.json()}catch {throw new ConnectionError('offline')}
  if(!res.ok)throw new Error(data?.message||data?.error?.message||'No se pudo completar la operación.');
  return data;
}

export async function readStudio(){
  const [voices,engines,jobs,health,metrics,settings,projects]=await Promise.all(
    ['/voices','/engines','/jobs','/health','/metrics','/settings','/projects'].map(path=>api(path)));
  return {voices,engines,jobs,health,metrics,settings,projects};
}
