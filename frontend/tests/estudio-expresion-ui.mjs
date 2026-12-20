import {chromium,expect} from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../../',import.meta.url)),host='http://127.0.0.1:8765';
const browser=await chromium.launch({executablePath:'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',headless:true,args:['--mute-audio','--disable-background-networking']});
const report={checks:[],outside:0,errors:[],generated:false};
const ok=x=>report.checks.push(x);
try {
 const context=await browser.newContext({permissions:[],viewport:{width:1366,height:850}});
 const token=(await fs.readFile(path.join(process.env.LOCALAPPDATA,'AlfredVoiceStudio','data','access-token.txt'),'utf8')).trim();
 const ticket=await context.request.post(host+'/api/v1/studio/launch',{headers:{Authorization:'Bearer '+token}});
 if(!ticket.ok())throw Error('launch failed');
 const page=await context.newPage();
 page.on('pageerror',e=>report.errors.push(e.name));
 await page.route('**/*',route=>{
   const req=route.request(),u=new URL(req.url());
   if(u.origin===host&&(req.method()==='GET'||req.method()==='POST'&&u.pathname==='/api/v1/speech/preview'))return route.continue();
   report.outside++;return route.abort();
 });
 await page.goto(host+'/open-studio/'+(await ticket.json()).ticket,{waitUntil:'domcontentloaded'});
 await expect(page.locator('.login')).toHaveCount(0,{timeout:20000});
 await expect(page.locator('#text')).toBeVisible();
 await expect(page.locator('.voice-mini')).toContainText('Q8',{timeout:15000});ok('launcher and Q8');
 const generate=page.getByRole('button',{name:'Generar voz',exact:true});
 await page.locator('#text').fill('Tenemos 21 cajas. Esta vez vamos a tiempo.');
 await expect(generate).toBeEnabled({timeout:12000});
 await expect(page.locator('.sentence-emotions')).toContainText('veintiuna cajas');
 await expect(page.locator('.preview-line option')).toHaveCount(2);
 ok('agreement, two sentences and valid generate control');
 await page.locator('#text').fill('Ganamos «alegría:70». Respira "calma".');
 await expect(page.locator('.sentence-emotions')).toContainText('falta una referencia compatible');
 await expect(generate).toBeDisabled();
 await expect(page.getByRole('button',{name:'Generar esta vez en neutro'})).toBeVisible();
 ok('missing takes, explicit fallback only');
 await page.locator('.style-reference-bank>summary').click();
 await expect(page.getByRole('button',{name:'Guardar referencia emocional'})).toBeDisabled();
 ok('bank requires confirmed audio');
 await page.locator('.engine-settings>summary').click();
 const speed=page.locator('.engine-settings input[type=range]').first();
 await expect(speed).toBeEnabled();
 await expect(speed).toHaveAttribute('max','1.25');
 await expect(page.locator('.engine-settings input[type=range]').nth(1)).toBeEnabled();
 ok('Q8 speed and pauses');
 await speed.fill('1.1');
 await page.locator('#text').fill('Tenemos 21 cajas.');
 await page.getByRole('button',{name:'Usar Q4 con mi misma muestra'}).click();
 await expect(page.getByRole('button',{name:'Usar Q8 con mi misma muestra'})).toBeVisible({timeout:15000});
 await expect(page.locator('.studio-state')).toContainText('Q4 compacto',{timeout:15000});
 await expect(page.locator('#text')).toHaveValue('Tenemos 21 cajas.');
 await expect(speed).toHaveValue('1.1');
 await expect(generate).toBeEnabled({timeout:15000});
 await page.locator('#text').fill('¡Ganamos! "alegría:70"');
 await expect(page.locator('.sentence-emotions')).toContainText('falta una referencia compatible');
 await expect(page.locator('.studio-state')).not.toContainText('Q4 compacto',{timeout:15000});
 await expect(generate).toBeDisabled();
 await page.getByRole('button',{name:'Usar Q8 con mi misma muestra'}).click();
 await expect(page.locator('.voice-mini')).toContainText('Q8');
 ok('Q4 short mode and explicit return to Q8 on the same sample');
 for (const width of [1366,390]){
   await page.setViewportSize({width,height:850});
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
   report['overflow_'+width]=overflow;
   if(overflow>2)throw Error('page overflow '+overflow);
 }
 ok('desktop and mobile');
 if(report.errors.length||report.outside)throw Error('unexpected activity');
 report.status='PASS';
} catch(e){report.status='FAIL';report.failure=e.message.replace(/open-studio\/[\w-]+/g,'[launch]').slice(0,520);process.exitCode=1}
finally{
 await browser.close();
 await fs.writeFile(path.join(root,'evidence/expresion_16/ui-'+Date.now()+'.json'),JSON.stringify(report,null,2));
 console.log(JSON.stringify(report));
}
