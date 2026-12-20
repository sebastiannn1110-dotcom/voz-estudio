import {expect,test} from '@playwright/test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {availableAudio,blindExpectedText,fragmentOccurrences,originalSegmentRange,validateChunkOrder,validatePlaybackEnd} from '../src/readingFragments';
import {SegmentRevision,SpokenPreview} from '../src/ReadingControls';

test('las dos apariciones después de un carácter suplementario conservan offsets del API',()=>{
  expect(fragmentOccurrences('🎧 Sí, sí, sí.','sí')).toEqual([{start:6,end:8},{start:10,end:12}]);
  expect(fragmentOccurrences('🎧 Sí, sí, sí.','sí',{start:8,end:13})).toEqual([{start:10,end:12}]);
});

test('los límites de la corrección se asignan al original después de una expansión',()=>{
  const mapping=[
    {kind:'unchanged',original_start:0,original_end:3,spoken_start:0,spoken_end:3},
    {kind:'number',original_start:3,original_end:5,spoken_start:3,spoken_end:12},
    {kind:'unchanged',original_start:5,original_end:18,spoken_start:12,spoken_end:25}
  ];
  expect(originalSegmentRange({start:0,end:15},mapping)).toEqual({start:0,end:8});
  expect(originalSegmentRange({start:15,end:25},mapping)).toEqual({start:8,end:18});
});

test('la vista previa destaca números y diccionario sin modificar Unicode ni interpretar HTML',()=>{
  const spoken_text='🙂 veintiún Álfred <b>';
  const plan={spoken_text,original_text:'🙂 21 ALFRED <b>',mapping:[
    {kind:'unchanged',original_start:0,original_end:2,spoken_start:0,spoken_end:2},
    {kind:'natural_quantity',original_start:2,original_end:4,spoken_start:2,spoken_end:10},
    {kind:'unchanged',original_start:4,original_end:5,spoken_start:10,spoken_end:11},
    {kind:'dictionary',original_start:5,original_end:11,spoken_start:11,spoken_end:17},
    {kind:'unchanged',original_start:11,original_end:15,spoken_start:17,spoken_end:21}
  ]};
  const html=renderToStaticMarkup(createElement(SpokenPreview,{plan}));
  expect(html).toContain('title="21">veintiún</mark>');
  expect(html).toContain('class="custom-reading" title="ALFRED">Álfred</mark>');
  expect(html).toContain(' &lt;b&gt;');
});

test('el historial solo ofrece regeneración parcial para trabajos autorizados por el servidor',()=>{
  const plan={original_text:'A B',segments:[{seq:0,start:0,end:2,text:'A '},{seq:1,start:2,end:3,text:'B'}],mapping:[{kind:'unchanged',original_start:0,original_end:3,spoken_start:0,spoken_end:3}]};
  const render=(allowed:boolean)=>renderToStaticMarkup(createElement(SegmentRevision,{job:{speech_plan:plan,can_revise_segments:allowed},disabled:false,onSubmit:()=>{}}));
  expect(render(false)).toBe('');
  expect(render(true)).toContain('Generar versión con esta corrección');
  expect(render(true)).toContain('reutiliza el audio');
});

test('la comparación oculta metadatos históricos y conserva menciones normales de una emoción',()=>{
  expect(blindExpectedText({text:'[emoción=calma]Hola.[/emoción]'})).toBe('Hola.');
  expect(blindExpectedText({text:'Lee con alegría: Hola.',settings:{commands_enabled:true}})).toBe('Hola.');
  expect(blindExpectedText({text:'Lee con alegría: Hola.'})).toBe('Lee con alegría: Hola.');
  expect(blindExpectedText({text:'La alegría es importante.'})).toBe('La alegría es importante.');
});

test('una selección conservada pierde su audio al revocar, retirar el WAV o eliminar el trabajo',()=>{
  const selected={id:'audio-seleccionado',status:'completed',audio_missing:false};
  expect(availableAudio(selected.id,[selected])).toBe(selected);
  expect(availableAudio(selected.id,[{...selected,audio_missing:true}])).toBeUndefined();
  expect(availableAudio(selected.id,[{...selected,status:'cancelled'}])).toBeUndefined();
  expect(availableAudio(selected.id,[])).toBeUndefined();
});

test('la reproducción rechaza fragmentos perdidos, repetidos, desordenados o un final truncado',()=>{
  expect(()=>validateChunkOrder([{seq:0},{seq:2}],1)).toThrow();
  expect(()=>validateChunkOrder([{seq:0},{seq:0}],1)).toThrow();
  expect(()=>validateChunkOrder([{seq:1},{seq:0}],1)).toThrow();
  expect(()=>validateChunkOrder([{seq:0}],2)).toThrow();
  expect(()=>validatePlaybackEnd(2,3)).toThrow();
  expect(()=>validatePlaybackEnd(0,0)).toThrow();
  expect(()=>validateChunkOrder([{seq:0},{seq:1}],2)).not.toThrow();
  expect(()=>validatePlaybackEnd(2,2)).not.toThrow();
});
