import {expect,test} from '@playwright/test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {insertEmotion,removeEmotion,SentenceEmotions,type Sentence} from '../src/SentenceEmotions';
import {inspectReferenceWav,StyleReferenceBank} from '../src/StyleReferenceBank';
import {ComparisonPanel} from '../src/ReadingControls';

function wav(seconds:number,channels=1,bits=16){
  const rate=8000,size=seconds*rate*channels*(bits/8),bytes=new ArrayBuffer(44+size),view=new DataView(bytes);
  const put=(at:number,text:string)=>{for(let i=0;i<text.length;i++)view.setUint8(at+i,text.charCodeAt(i))};
  put(0,'RIFF');view.setUint32(4,36+size,true);put(8,'WAVE');put(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,channels,true);view.setUint32(24,rate,true);view.setUint32(28,rate*channels*(bits/8),true);view.setUint16(32,channels*(bits/8),true);view.setUint16(34,bits,true);put(36,'data');view.setUint32(40,size,true);
  return bytes;
}

test('el banco valida formato real, duración y truncamiento antes de subir referencias',()=>{
  expect(inspectReferenceWav(wav(3))).toEqual({duration:3,channels:1,sampleRate:8000});
  expect(inspectReferenceWav(wav(30,2)).duration).toBe(30);
  expect(()=>inspectReferenceWav(wav(2.9))).toThrow('entre 3 y 30');
  expect(()=>inspectReferenceWav(wav(30.1))).toThrow('entre 3 y 30');
  expect(()=>inspectReferenceWav(wav(3,3))).toThrow('16 bits');
  expect(()=>inspectReferenceWav(wav(3,1,8))).toThrow('16 bits');
  expect(()=>inspectReferenceWav(wav(3).slice(0,100))).toThrow('incompleto');
  expect(()=>inspectReferenceWav(new ArrayBuffer(44))).toThrow('WAV PCM');
});

test('las etiquetas conservan Unicode y reemplazan la intensidad sin duplicar marcadores',()=>{
  const text='🎧 Hola. "alegría" "tristeza" Siguiente.';
  const first=Array.from(text.slice(0,text.indexOf('"alegría"'))).length;
  const second=Array.from(text.slice(0,text.indexOf('"tristeza"'))).length;
  const sentence:Sentence={seq:0,original_start:0,original_end:second+10,text:'🎧 Hola.',requested_style:'alegria',effective_style:null,markers:[{start:first,end:first+9,alias:'alegría'},{start:second,end:second+10,alias:'tristeza'}]};
  const updated=insertEmotion(text,sentence,'narracion_cinematografica',70);
  expect(updated).toBe('🎧 Hola. "narración cinematográfica intensidad=70"  Siguiente.');
  expect(removeEmotion(text,sentence)).toBe('🎧 Hola.   Siguiente.');
  expect(()=>insertEmotion(text,sentence,'alegria',0)).toThrow('1 a 100');
  expect(()=>insertEmotion(text,sentence,'alegria',50.5)).toThrow('entero');
});

test('la selección por oración muestra la lectura prevista y controles reales de estilo e intensidad',()=>{
  const sentence:Sentence={seq:2,original_start:0,original_end:5,text:'🎧 <b>',requested_style:'alegria',effective_style:'alegria',requested_intensity:70,effective_intensity:70,acoustic_method:'style_reference',markers:[]};
  const html=renderToStaticMarkup(createElement(SentenceEmotions,{sentences:[sentence],enabled:true,selection:2,onSelect:()=>{},onInsert:()=>{}}));
  expect(html).toContain('Previsualizar el texto de la oración 3');
  expect(html).toContain('🎧 &lt;b&gt;');
  expect(html).toContain('intensidad solicitada 70');
  expect(html).toContain('referencia 70');
  expect(html).toContain('Intensidad de la oración (1–100)');
  expect(html).toContain('value="narracion_cinematografica"');
});

test('el render estático conserva carga pasiva y la escala de diez queda pendiente',()=>{
  let calls=0;
  const api=async()=>{calls++;return {}};
  const bank=renderToStaticMarkup(createElement(StyleReferenceBank,{api,voiceId:'voice',onChanged:()=>{}}));
  expect(calls).toBe(0);
  expect(bank).toContain('Cargando referencias');
  expect(bank).not.toContain('autoplay');
  const comparison=renderToStaticMarkup(createElement(ComparisonPanel,{api,jobs:[]}));
  expect(comparison).toContain('Naturalidad de B · escala de 1 a 10 (opcional)');
  expect(comparison).toContain('<option value="10">10</option>');
  expect(comparison).toContain('value="" selected="">Pendiente');
});
