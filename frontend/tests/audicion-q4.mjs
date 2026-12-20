// Local, silent media decoding test. Never confirms a human review.
import {chromium,expect} from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const host='http://127.0.0.1:8765';
const evidence=fileURLToPath(new URL('../../evidence/expresion_audible/',import.meta.url));
const styles=[
  ['alegria','Alegría'],['tristeza','Tristeza'],['sorpresa','Sorpresa'],['furia','Furia'],
  ['miedo','Miedo'],['calma','Calma'],['nostalgia','Nostalgia'],['entusiasmo','Entusiasmo']
];
const report={status:'FAIL',started_utc:new Date().toISOString(),muted:true,human_review:false,
  blocked_requests:0,page_errors:0,intensity:75,playbacks:[]};
const check=value=>{if(!value)throw Error('check failed')};
let browser,context,stage='launch';
async function readLocal(endpoint){
  const res=await context.request.get(host+'/api/v1/'+endpoint,{maxRedirects:0,timeout:15000});
  check(res.status()===200);
  return res.json();
}
async function budget(){
  const n=(await readLocal('budget')).development_reserved;
  check(Number.isInteger(n));
  return n;
}

async function play(player,src,variant){
  await expect(player).toHaveAttribute('src',src);
  const result=await player.evaluate(audio=>new Promise((resolve,reject)=>{
    if(!audio.controls||audio.autoplay||!audio.paused||audio.currentTime!==0||audio.preload!=='none'){
      reject(Error('unexpected initial state'));
      return;
    }
    audio.muted=true;
    const started=performance.now();
    let playing=false,seeks=0;
    const fail=()=>{clearTimeout(timer);audio.pause();reject(Error('media failed'))};
    const timer=setTimeout(fail,75000);
    audio.addEventListener('error',fail,{once:true});
    audio.addEventListener('seeking',()=>seeks++);
    audio.addEventListener('playing',()=>{playing=true});
    audio.addEventListener('ended',()=>{
      clearTimeout(timer);
      const ranges=audio.played;
      let covered=0;
      for(let i=0;i<ranges.length;i++)covered+=ranges.end(i)-ranges.start(i);
      resolve({ended:audio.ended,playing,seeks,duration_s:audio.duration,played_s:covered,
        elapsed_ms:Math.round(performance.now()-started),error_code:audio.error?.code??0});
    },{once:true});
    audio.play().catch(fail);
  }));
  report.playbacks.push({variant,...result});
  check(result.ended&&result.playing&&!result.seeks&&!result.error_code);
  check(Number.isFinite(result.duration_s)&&result.duration_s>0&&
    result.played_s>=result.duration_s-Math.min(.055,result.duration_s*.02));
}

try{
  browser=await chromium.launch({
    executablePath:'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',
    headless:true,args:['--mute-audio','--disable-background-networking','--autoplay-policy=no-user-gesture-required']
  });
  context=await browser.newContext({permissions:[],serviceWorkers:'block',viewport:{width:1366,height:850}});
  stage='session';
  const token=(await fs.readFile(path.join(process.env.LOCALAPPDATA,'AlfredVoiceStudio','data','access-token.txt'),'utf8')).trim();
  const session=await context.request.post(host+'/api/v1/auth/session',{data:{token},maxRedirects:0,timeout:15000});
  check(session.status()===200);
  stage='budget_before';
  report.attempts_before=await budget();
  stage='q4_source';
  const pilot=(await readLocal('jobs')).find(job=>job.request_id==='studio-expresion-16-pronunciacion-01');
  check(pilot?.status==='completed'&&!pilot.audio_missing&&pilot.voice_snapshot?.origin==='reference_clone'
    &&pilot.voice_snapshot.model?.includes('Q4')&&pilot.result?.duration_seconds>0&&pilot.result.duration_seconds<=45);
  const base='/api/v1/jobs/'+encodeURIComponent(pilot.id);
  await context.route('**/*',route=>{
    const req=route.request();
    if(new URL(req.url()).origin===host&&['GET','HEAD'].includes(req.method()))return route.continue();
    report.blocked_requests++;
    return route.abort();
  });
  stage='studio';
  const page=await context.newPage();
  page.on('pageerror',()=>report.page_errors++);
  await page.goto(host+'/?studio=1&audition=1',{waitUntil:'domcontentloaded'});
  const panel=page.locator('section.voice-audition');
  const players=panel.locator('.audition-player audio');
  const buttons=panel.locator('.audition-styles');
  const confirm=panel.locator('.audition-review input[type="checkbox"]');
  const submit=panel.locator('.audition-review button[type="submit"]');
  await expect(panel).toBeVisible({timeout:20000});
  await expect(players).toHaveCount(2,{timeout:20000});
  await expect(buttons.getByRole('button')).toHaveCount(styles.length);
  await expect(confirm).toBeDisabled();
  stage='original';
  await play(players.first(),base+'/audio','original');
  await expect(confirm).toBeDisabled();
  for(const [style,label] of styles){
    stage='select_'+style;
    const button=buttons.getByRole('button',{name:label,exact:true});
    await button.click();
    await expect(button).toHaveAttribute('aria-pressed','true');
    await expect(confirm).toBeDisabled();
    const url=base+'/interpretation/'+style+'?intensity=75&format=';
    await expect(panel.locator('.audition-player').last().getByText('MP3',{exact:true})).toHaveAttribute('href',url+'mp3');
    stage='play_'+style;
    await play(players.last(),url+'wav',style);
    stage='review_gate_'+style;
    await expect(confirm).toBeEnabled();
    await expect(confirm).not.toBeChecked();
    await expect(submit).toBeDisabled();
    report.playbacks.at(-1).review_gate_passed=true;
  }
  stage='single_audio';
  await players.first().evaluate(el=>el.play());
  await players.last().evaluate(el=>el.play());
  await expect.poll(()=>players.first().evaluate(el=>el.paused)).toBe(true);
  await players.first().evaluate(el=>el.play());
  await expect.poll(()=>players.last().evaluate(el=>el.paused)).toBe(true);
  await players.first().evaluate(el=>el.pause());
  report.exclusive_audio=true;
  stage='layout';
  for(const width of [1366,390]){
    await page.setViewportSize({width,height:850});
    check(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  }
  report.layouts=[1366,390];
  stage='network';
  await page.close();
  check(!report.blocked_requests&&!report.page_errors);
  stage='budget_after';
  report.attempts_after=await budget();
  check(report.attempts_after===report.attempts_before);
  report.status='PASS';
}catch{
  report.failed_stage=stage;
  process.exitCode=1;
}finally{
  if(report.attempts_before!==undefined&&report.attempts_after===undefined){
    report.attempts_after=await budget().catch(()=>null);
  }
  await browser?.close();
  report.finished_utc=new Date().toISOString();
  await fs.mkdir(evidence,{recursive:true});
  const file='browser-'+Date.now()+'.json';
  await fs.writeFile(path.join(evidence,file),JSON.stringify(report,null,2)+'\n',{flag:'wx'});
  console.log(JSON.stringify({file,status:report.status,failed_stage:report.failed_stage,playbacks:report.playbacks.length}));
}
