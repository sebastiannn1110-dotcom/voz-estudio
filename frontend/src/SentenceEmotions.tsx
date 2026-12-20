import {useState} from 'react';

export const styleLabels: Record<string,string> = {
  neutral:'Neutro', alegria:'Alegría', tristeza:'Tristeza', emocion:'Emoción',
  entusiasmo:'Entusiasmo', sorpresa:'Sorpresa', furia:'Furia', miedo:'Miedo',
  calma:'Calma', nostalgia:'Nostalgia', susurro:'Susurro', seriedad:'Seriedad',
  suspenso:'Suspenso', narracion_cinematografica:'Narración cinematográfica', narracion:'Narración'
};
export type Sentence = {
  seq:number; original_start:number; original_end:number; text:string;
  requested_style:string; effective_style:string|null;
  requested_intensity?:number|null; effective_intensity?:number|null; intensity?:number|null;
  acoustic_method?:string;
  markers:{start:number;end:number;alias:string}[];
};
export const examples = [
  'El hombre encontró un tesoro "emoción".',
  'Ganamos el concurso "alegría". Perdió a su mejor amigo "tristeza".',
  'Lo conseguimos, después de tanto esfuerzo "alegría intensidad=70".',
  'Al fondo del pasillo, la puerta comenzó a abrirse "suspenso intensidad=50".',
  '¡No vuelvas a hacer eso! "furia" Respira, tenemos tiempo "calma".',
  String.raw`Aprendimos la palabra \"alegría\".`,
];

export function insertEmotion(text:string,sentence:Sentence,style:string,intensity?:number) {
  const chars=Array.from(text);
  if(!styleLabels[style])throw new Error('Estilo desconocido.');
  if(intensity!==undefined&&(!Number.isInteger(intensity)||intensity<1||intensity>100))throw new Error('La intensidad debe ser un entero de 1 a 100.');
  const alias=style==='neutral'?'neutro':styleLabels[style].toLocaleLowerCase('es');
  const marker='"'+alias+(intensity===undefined?'':' intensidad='+intensity)+'"';
  if(sentence.markers.length){
    const ordered=[...sentence.markers].sort((a,b)=>a.start-b.start);
    for(const m of [...ordered].reverse()){
      chars.splice(m.start,m.end-m.start,...Array.from(m===ordered[0]?marker:''));
    }
    return chars.join('');
  }
  const end=sentence.original_end;
  const suffix=chars.slice(end).join('');
  return chars.slice(0,end).join('')+' '+marker+(suffix&&!/^\s/u.test(suffix)?' ':'')+suffix;
}

export function removeEmotion(text:string,sentence:Sentence){
  const chars=Array.from(text);
  for(const m of [...sentence.markers].sort((a,b)=>b.start-a.start))chars.splice(m.start,m.end-m.start);
  return chars.join('');
}

export function EmotionExamples(){
  const [status,setStatus]=useState('');
  async function copy(text:string){
    try{await navigator.clipboard.writeText(text);setStatus('Ejemplo copiado.')}
    catch{setStatus('Selecciona el texto del ejemplo y cópialo con el teclado.')}
  }
  return <details className="emotion-examples"><summary>Ejemplos y comillas literales</summary>
    <p>Una etiqueta al final de la oración indica el estilo. La intensidad exacta usa una referencia guardada con ese valor; los estilos sin intensidad eligen la más cercana a 50. Neutro sin intensidad conserva la referencia base de la voz.</p>
    <ul>{examples.map((text,i)=><li key={text}><code>{text}</code><button type="button" className="quiet" onClick={()=>copy(text)} aria-label={'Copiar ejemplo '+(i+1)}>Copiar</button></li>)}</ul>
    <p>Para citar literalmente una palabra, escribe una barra inversa delante de cada comilla.</p>
    {status&&<p role="status">{status}</p>}
  </details>;
}

function SentenceStyleEditor({sentence,onInsert,onRemove}:{sentence:Sentence;onInsert:(sentence:Sentence,style:string,intensity?:number)=>void;onRemove?:()=>void}){
  const [style,setStyle]=useState(sentence.requested_style),[exact,setExact]=useState(sentence.requested_intensity!=null),[intensity,setIntensity]=useState(sentence.requested_intensity??50);
  const valid=Number.isInteger(intensity)&&intensity>=1&&intensity<=100;
  return <div className="sentence-style-editor">
    <div className="two-column">
      <label className="field"><span>Estilo de la oración seleccionada</span><select value={style} onChange={e=>setStyle(e.target.value)}>{Object.entries(styleLabels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
      <label className="field"><span>Selección de intensidad</span><select value={exact?'exact':'automatic'} onChange={e=>setExact(e.target.value==='exact')}><option value="automatic">{style==='neutral'?'Referencia base de la voz':'Referencia más cercana a 50'}</option><option value="exact">Intensidad exacta</option></select></label>
    </div>
    {exact&&<div className="intensity-control"><label className="field"><span>Intensidad de la oración (1–100)</span><input type="number" min={1} max={100} step={1} value={Number.isNaN(intensity)?'':intensity} onChange={e=>setIntensity(e.target.valueAsNumber)}/></label><input type="range" aria-label="Ajustar intensidad de la oración" min={1} max={100} step={1} value={valid?intensity:50} onChange={e=>setIntensity(Number(e.target.value))}/></div>}
    <p className="muted">El valor selecciona una muestra interpretada con esa intensidad. La vista previa confirma si existe para esta voz.</p>
    <div className="actions"><button type="button" className="secondary" disabled={exact&&!valid} onClick={()=>onInsert(sentence,style,exact?intensity:undefined)}>Aplicar etiqueta a esta oración</button>{onRemove&&sentence.markers.length>0&&<button type="button" className="quiet" onClick={onRemove}>Quitar etiqueta de esta oración</button>}</div>
  </div>;
}

export function SentenceEmotions({sentences,enabled,selection,onSelect,onInsert,onRemove}:{sentences:Sentence[];enabled:boolean;selection:number;onSelect:(seq:number)=>void;onInsert:(sentence:Sentence,style:string,intensity?:number)=>void;onRemove?:(sentence:Sentence)=>void}){
  if(!sentences.length)return null;
  const current=sentences.find(s=>s.seq===selection)??sentences[0];
  return <fieldset className="sentence-emotions"><legend>Emoción por oración</legend>
    <ol>{sentences.map(sentence=><li key={sentence.seq}><label>
      <input type="radio" name="emotion-sentence" checked={current.seq===sentence.seq} onChange={()=>onSelect(sentence.seq)}/>
      <span><span className="original-fragment">{sentence.text}</span><small>{styleLabels[sentence.requested_style]||sentence.requested_style}{sentence.requested_intensity!=null?' · intensidad solicitada '+sentence.requested_intensity:''}{sentence.effective_style==null?' · falta una referencia compatible':sentence.acoustic_method==='style_reference'?' · referencia '+(sentence.effective_intensity??sentence.intensity??'seleccionada'):''}</small></span>
    </label></li>)}</ol>
    <details className="sentence-text-preview"><summary>Previsualizar el texto de la oración {current.seq+1}</summary><p className="original-fragment" aria-label="Lectura prevista de la oración seleccionada">{current.text}</p><p className="muted">Usa «Generar solo esta oración» en el editor para escucharla.</p></details>
    {enabled?<SentenceStyleEditor key={current.seq+':'+current.requested_style+':'+current.requested_intensity} sentence={current} onInsert={onInsert} onRemove={onRemove?()=>onRemove(current):undefined}/>:<p className="muted">Activa la interpretación de etiquetas para asignar estilos por oración.</p>}
  </fieldset>;
}
