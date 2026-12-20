// Isolated local browser. Faults affect this profile only, never the live service.
import {chromium,expect} from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../../',import.meta.url));
const host='http://127.0.0.1:8765';
const report={status:'FAIL',started_utc:new Date().toISOString(),checks:[],page_errors:0,
  session_posts:0,preview_posts:0,blocked_requests:0,aborted_health_reads:0,observed_401:0,
  fault_method:'One intercepted health GET, then removal of only the isolated browser cookies'};
let browser,stage='launch';
const check=(value)=>{if(!value)throw Error('check failed')};
const ok=()=>report.checks.push(stage);
try {
  browser=await chromium.launch({executablePath:'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',
    headless:true,args:['--mute-audio','--disable-background-networking']});
  const context=await browser.newContext({permissions:[],serviceWorkers:'block',viewport:{width:1366,height:850}});
  const token=(await fs.readFile(path.join(process.env.LOCALAPPDATA,'AlfredVoiceStudio','data','access-token.txt'),'utf8')).trim();
  const signIn=async()=>{
    report.session_posts++;
    const res=await context.request.post(host+'/api/v1/auth/session',{data:{token},maxRedirects:0,timeout:15000});
    check(res.status()===200);
  };
  const budget=async()=>{
    const res=await context.request.get(host+'/api/v1/budget',{maxRedirects:0,timeout:15000});
    check(res.ok());
    const n=(await res.json()).development_reserved;
    check(Number.isInteger(n));
    return n;
  };
  stage='authenticated private context';
  await signIn();
  report.attempts_before=await budget();
  const page=await context.newPage();
  let dropHealth=false;
  page.on('pageerror',()=>report.page_errors++);
  page.on('response',res=>{
    if(res.status()===401&&['/api/v1/jobs','/api/v1/health'].includes(new URL(res.url()).pathname))report.observed_401++;
  });
  await context.route('**/*',route=>{
    const request=route.request(),url=new URL(request.url());
    if(url.origin===host){
      if(request.method()==='GET'&&request.resourceType()!=='media'&&!url.pathname.includes('/audio')){
        if(dropHealth&&url.pathname==='/api/v1/health'){
          dropHealth=false;report.aborted_health_reads++;
          return route.abort('connectionrefused');
        }
        return route.continue();
      }
      if(request.method()==='POST'&&url.pathname==='/api/v1/speech/preview'){
        report.preview_posts++;
        return route.continue();
      }
    }
    report.blocked_requests++;
    return route.abort();
  });
  await page.goto(host+'/?studio=1',{waitUntil:'domcontentloaded',timeout:30000});
  const connected=()=>expect(page.locator('.sidebar-bottom')).toContainText('Estudio conectado',{timeout:18000});
  await connected();
  ok();

  stage='two-sentence draft and selected sentence';
  const draft='Tenemos 21 cajas. Nos vemos mañana.';
  const editor=page.locator('#text'),selection=page.locator('.preview-line select');
  const assertDraft=async()=>{
    await expect(editor).toHaveValue(draft);
    await expect(selection).toHaveValue('1');
    await expect(page.locator('.sentence-emotions')).toContainText('veintiuna cajas');
  };
  await editor.fill(draft);
  await expect(selection.locator('option')).toHaveCount(2,{timeout:18000});
  await selection.selectOption('1');
  await assertDraft();
  ok();

  stage='connection loss is reported';
  dropHealth=true;
  const modal=page.getByRole('alertdialog',{name:'Estudio sin conexión'});
  await expect(modal).toBeVisible({timeout:18000});
  await expect(page.locator('main')).toHaveAttribute('inert','');
  check(report.aborted_health_reads===1);
  ok();

  stage='read-only reconnect keeps draft and selection';
  await modal.getByRole('button',{name:'Reconectar',exact:true}).click();
  await connected();
  await assertDraft();
  check(report.session_posts===1);
  ok();

  stage='server returns 401 after isolated cookie loss';
  await context.clearCookies();
  const login=page.locator('form.login');
  await expect(login).toBeVisible({timeout:18000});
  await expect(login.getByLabel('Token local')).toHaveValue('');
  await expect(page.locator('main')).toHaveAttribute('inert','');
  check(report.observed_401>0);
  ok();

  stage='renewed local session restores same tab without generation';
  await signIn();
  await login.getByRole('button',{name:'Reconectar con la sesión abierta'}).click();
  await connected();
  await assertDraft();
  report.attempts_after=await budget();
  check(report.attempts_before===report.attempts_after);
  check(report.page_errors===0&&report.blocked_requests===0&&report.session_posts===2);
  ok();
  report.status='PASS';
} catch {
  // No error strings, URLs, snapshots or page contents in console or evidence.
  report.failed_stage=stage;
  process.exitCode=1;
} finally {
  await browser?.close().catch(()=>{});
  const dir=path.join(root,'evidence','expresion_16');
  await fs.mkdir(dir,{recursive:true});
  await fs.writeFile(path.join(dir,'reconnect-'+Date.now()+'.json'),JSON.stringify(report,null,2),{flag:'wx'});
  console.log(JSON.stringify(report));
}
