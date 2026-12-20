// Persistent, disposable browser profile. All drafts are synthetic test inputs.
import {chromium,expect} from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../../',import.meta.url)),host='http://127.0.0.1:8765';
const dir=await fs.realpath(os.tmpdir());
const profile=await fs.mkdtemp(path.join(dir,'voz-draft-qa-'));
const report={started_utc:new Date().toISOString(),status:'FAIL',checks:[],session_posts:0,
  blocked_requests:0,preview_posts:0,page_errors:0,models_requested:0,private_profile_removed:false};
const timeout=18000;
let context,stage='startup';
const check=v=>{if(!v)throw Error('check')};
const ok=()=>report.checks.push(stage);
const freshPage=async()=>{
  const page=await context.newPage();
  page.on('pageerror',()=>report.page_errors++);
  await page.goto(host+'/?studio=1',{waitUntil:'domcontentloaded',timeout:40000});
  return page;
};
const connected=page=>expect(page.locator('.sidebar-bottom')).toContainText('Estudio conectado',{timeout});
const open=async()=>{
  context=await chromium.launchPersistentContext(profile,{
    executablePath:'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',
    headless:true,args:['--mute-audio','--disable-background-networking','--no-first-run'],
    permissions:[],serviceWorkers:'block',viewport:{width:1366,height:850},timeout:50000,
  });
  await context.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin===host){
      if(req.method()==='GET'&&req.resourceType()!=='media'&&!url.pathname.includes('/audio'))return route.continue();
      if(req.method()==='POST'&&url.pathname==='/api/v1/speech/preview'){
        report.preview_posts++;
        return route.continue();
      }
      if(req.method()==='POST')report.models_requested++;
    }
    report.blocked_requests++;
    return route.abort();
  });
};
const signIn=async()=>{
  const token=(await fs.readFile(path.join(process.env.LOCALAPPDATA,'AlfredVoiceStudio','data','access-token.txt'),'utf8')).trim();
  const res=await context.request.post(host+'/api/v1/auth/session',{data:{token},maxRedirects:0,timeout});
  report.session_posts++;
  check(res.ok());
};
const reserved=async()=>{
  const res=await context.request.get(host+'/api/v1/budget',{maxRedirects:0,timeout});
  check(res.ok());
  return (await res.json()).development_reserved;
};
const stored=page=>page.evaluate(()=>Object.keys(localStorage).filter(k=>k.startsWith('voz-ia-estudio:draft:v1:'))
   .map(k=>JSON.parse(localStorage.getItem(k)).data));
const texts=async page=>(await stored(page)).map(r=>r.text).sort();
const draft='Rionegro queda cerca. Tenemos 21 cajas.';
const textA='Primera versión local.',textB='Segunda versión local.';
try{
  stage='authenticated empty temporary browser profile';
  await open();await signIn();
  report.attempts_before=await reserved();
  const initial=await freshPage();
  await connected(initial);
  expect(await stored(initial)).toEqual([]);
  ok();

  stage='automatic save including same-sample choice, speed, correction and sentence';
  await initial.getByRole('button',{name:'Usar Q4 con mi misma muestra'}).click({timeout});
  await expect(initial.getByRole('button',{name:'Usar Q8 con mi misma muestra'})).toBeVisible({timeout});
  const voice=await initial.getByLabel('Voz',{exact:true}).inputValue();
  await initial.locator('.engine-settings>summary').click();
  await initial.locator('.engine-settings input[type=range]').first().fill('1.1');
  await initial.locator('#text').fill(draft);
  await initial.getByText('Corregir la lectura de un fragmento',{exact:true}).click();
  await initial.getByLabel('Fragmento original',{exact:true}).fill('Rionegro');
  await initial.getByLabel('Lectura deseada',{exact:true}).fill('Río negro');
  await initial.getByRole('button',{name:'Aplicar corrección a la vista previa'}).click();
  await expect(initial.locator('.speech-preview')).toContainText('Río negro',{timeout});
  await initial.locator('.preview-line select').selectOption('1');
  await expect.poll(()=>stored(initial),{timeout}).toMatchObject([{
    text:draft,sentenceIndex:1,speed:1.1,voiceId:voice,reading:{reading_overrides:[{original:'Rionegro',replacement:'Río negro'}]},
  }]);
  await expect(initial.locator('.draft-actions')).toContainText('Borrador guardado',{timeout});
  ok();

  stage='complete browser shutdown and relaunch without session';
  await context.clearCookies();await context.close();context=undefined;
  await open();
  const first=await freshPage();
  await expect(first.locator('form.login')).toBeVisible({timeout});
  await expect(first.locator('#text')).toHaveValue('');
  expect(await texts(first)).toEqual([draft]);
  ok();

  stage='draft restored only after login with unchanged corrections and selection';
  await signIn();
  await first.getByRole('button',{name:'Reconectar con la sesión abierta'}).click();
  await connected(first);
  await expect(first.locator('#text')).toHaveValue(draft);
  await expect(first.getByLabel('Voz',{exact:true})).toHaveValue(voice);
  await expect(first.locator('.engine-settings input[type=range]').first()).toHaveValue('1.1');
  await expect(first.locator('.preview-line select')).toHaveValue('1',{timeout});
  await expect(first.locator('.speech-preview')).toContainText('Río negro',{timeout});
  await expect(first.locator('.draft-actions')).toContainText('Borrador recuperado');
  ok();

  stage='concurrent tab edits are both recoverable';
  const second=await freshPage();
  await connected(second);
  await expect(second.locator('#text')).toHaveValue(draft);
  await first.locator('#text').fill(textA);
  await expect.poll(()=>texts(first),{timeout}).toEqual([textA]);
  await second.locator('#text').fill(textB);
  await expect.poll(()=>texts(first),{timeout}).toEqual([textA,textB]);
  await expect(first.locator('#text')).toHaveValue(textA);
  await expect(second.getByLabel('Recuperar borrador')).toBeVisible({timeout});
  ok();

  stage='quota failure retains old version and unsaved text, then allows retry';
  await first.evaluate(()=>{
    const write=Storage.prototype.setItem;
    window.restoreFixture=()=>{Storage.prototype.setItem=write};
    Storage.prototype.setItem=function(key,value){
      if(key.startsWith('voz-ia-estudio:draft:v1:'))throw new DOMException('simulated','QuotaExceededError');
      return write.call(this,key,value);
    };
  });
  await first.locator('#text').fill(draft);
  await expect(first.locator('.draft-actions [role=alert]')).toBeVisible({timeout});
  expect(await texts(first)).toEqual([textA,textB]);
  await expect(first.locator('#text')).toHaveValue(draft);
  await first.evaluate(()=>window.restoreFixture());
  await first.getByRole('button',{name:'Reintentar guardado'}).click();
  await expect.poll(()=>texts(first),{timeout}).toEqual([draft,textB].sort());
  ok();

  stage='explicit discard removes only that revision';
  second.once('dialog',dialog=>dialog.accept());
  await second.getByRole('button',{name:'Descartar borrador'}).click();
  await expect.poll(()=>texts(first),{timeout}).toEqual([draft]);
  await expect(second.locator('#text')).toHaveValue('');
  await expect(first.locator('#text')).toHaveValue(draft);
  report.attempts_after=await reserved();
  check(!report.models_requested&&!report.page_errors&&!report.blocked_requests);
  ok();
  report.status='PASS';
}catch{
  // No private text, filesystem paths, URLs or cookies in evidence.
  report.failed_stage=stage;process.exitCode=1;
}finally{
  await context?.clearCookies().catch(()=>{});
  await context?.close().catch(()=>{});
  if(await fs.realpath(profile)===profile&&path.dirname(profile)===dir&&path.basename(profile).startsWith('voz-draft-qa-')){
    await fs.rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:300});
    report.private_profile_removed=true;
  }
  const destination=path.join(root,'evidence','expresion_16');
  await fs.mkdir(destination,{recursive:true});
  await fs.writeFile(path.join(destination,'drafts-'+Date.now()+'.json'),JSON.stringify(report,null,2),{flag:'wx'});
  console.log(JSON.stringify(report));
}
