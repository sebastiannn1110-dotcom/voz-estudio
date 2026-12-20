// Exercise only local preview and confirmation cancellation. No real job or grant.
import {chromium,expect} from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';
const host='http://127.0.0.1:8765';
const browser=await chromium.launch({executablePath:'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',headless:true,args:['--mute-audio','--disable-background-networking']});
let stage='start',intercepted=0,grantPosts=0;
try{
 const ctx=await browser.newContext({viewport:{width:1366,height:850},permissions:[],serviceWorkers:'block'});
 const token=(await fs.readFile(path.join(process.env.LOCALAPPDATA,'AlfredVoiceStudio/data/access-token.txt'),'utf-8')).trim();
 const auth=await ctx.request.post(host+'/api/v1/auth/session',{data:{token}});
 expect(auth.status()).toBe(200);
 const page=await ctx.newPage();
 const before=await (await ctx.request.get(host+'/api/v1/budget')).json();
 const sample='Hoy amanecimos a las 6:45.\n\n¿Qué ocurre? ¡No lo esperaba! "sorpresa"\n\n¡Es una gran noticia! "alegría"';
 let chosen=null;
 await page.route('**/*',route=>{
   const req=route.request(),u=new URL(req.url());
   if(u.origin===host){
     if(req.method()==='GET'||req.method()==='POST'&&u.pathname==='/api/v1/speech/preview')return route.continue();
     if(u.pathname==='/api/v1/studio/budget/authorize')grantPosts++;
     if(u.pathname==='/api/v1/jobs'&&req.method()==='POST'){
       const body=req.postDataJSON();
       if(body.settings.emotion_fallback==='effects'&&body.text===sample&&body.voice_id===chosen)intercepted++;
       return route.fulfill({status:429,json:{message:'Prueba local sin inferencia'}});
     }
   }
   return route.abort();
 });
 stage='studio';
 await page.goto(host+'/?studio=1',{waitUntil:'domcontentloaded'});
 const voice=page.getByLabel('Voz',{exact:true});
 await expect(voice).toBeVisible({timeout:18000});
 const voices=await (await ctx.request.get(host+'/api/v1/voices')).json();
 chosen=voices.find(v=>v.engine_id==='piper'&&v.status==='available'&&!v.archived&&v.name.includes('Ald')).id;
 stage='Ald';
 await voice.selectOption(chosen);
 await page.locator('#text').fill(sample);
 const btn=name=>page.getByRole('button',{name,exact:true});
 const fx=btn('Generar con efectos locales');
 await expect(fx).toBeVisible({timeout:16000});
 await expect(btn('Generar voz')).toBeDisabled();
 stage='cancel';
 if(!before.development_remaining&&before.development_limit===200){
   await expect(btn('Autorizar más intentos')).toBeVisible({timeout:15000});
   let dismissed=false;
   page.once('dialog',async d=>{dismissed=d.message().includes('754');await d.dismiss()});
   await btn('Autorizar más intentos').click();
   expect(dismissed).toBe(true);
 }
 stage='effect button';
 await fx.click();
 await expect.poll(()=>intercepted).toBe(1);
 stage='Q4';
 await page.getByRole('button',{name:/Usar mi clon Q4/}).click();
 await expect.poll(()=>voice.inputValue()).toBe(voices.find(v=>v.status==='available'&&v.model?.includes('Q4')&&v.origin==='reference_clone').id);
 await expect(page.locator('#text')).toHaveValue(sample);
 await expect(fx).toBeVisible({timeout:15000});
 await page.setViewportSize({width:390,height:850});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThan(2);
 const after=await (await ctx.request.get(host+'/api/v1/budget')).json();
 expect(grantPosts).toBe(0);
 expect(after.development_reserved).toBe(before.development_reserved);
 console.log('PASS · Ald, cancel, intercepted effects, Q4, unchanged text, mobile. Real grants 0, jobs 0.');
}catch(e){console.log('FAIL',stage,e.name);process.exitCode=1}
finally{await browser.close()}
