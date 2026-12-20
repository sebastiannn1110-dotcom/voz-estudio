import {test,expect} from '@playwright/test';
import {api,readStudio} from '../src/studioConnection';

const original=globalThis.fetch;
test.afterEach(()=>{globalThis.fetch=original});

test('la reconexión solo consulta datos y usa la sesión local',async()=>{
  const requests:string[]=[];
  globalThis.fetch=async(input,init)=>{
    expect(init?.method).toBe('GET');
    expect(init?.credentials).toBe('same-origin');
    expect(init?.body).toBeUndefined();
    requests.push(String(input));
    return Response.json([]);
  };
  await readStudio();
  expect(requests).toContain('/api/v1/jobs');
  expect(requests).toContain('/api/v1/health');
  expect(requests).toHaveLength(7);
});

test('una lectura sin sesión requiere autenticar y no repite la última acción',async()=>{
  globalThis.fetch=async()=>Response.json({message:'private-server-detail'},{status:401});
  await expect(readStudio()).rejects.toMatchObject({state:'login',message:expect.not.stringContaining('private-server-detail')});
  globalThis.fetch=async()=>{throw new TypeError('network down')};
  await expect(readStudio()).rejects.toMatchObject({state:'offline'});
});

test('una desconexión durante un trabajo nunca lo reenvía',async()=>{
  let count=0;
  globalThis.fetch=async()=>{count++;throw new TypeError('network down')};
  await expect(api('/jobs','POST',{text:'prueba'})).rejects.toMatchObject({state:'offline'});
  expect(count).toBe(1);
});

test('la autenticación no revela datos privados del error',async()=>{
  globalThis.fetch=async()=>Response.json({message:'private-server-detail'},{status:429});
  await expect(api('/auth/session','POST',{token:'fixture'})).rejects.toThrow('Comprueba la clave local');
});
