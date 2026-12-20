/** Versioned, text-only browser drafts. Never serialize a job or an API response. */
export const draftPrefix='voz-ia-estudio:draft:v1:';
type Item=Record<string,unknown>;
export type Draft={
  text:string;voiceId:string;project:string;sentenceIndex:number;
  profile:string;language:string;mode:string;speed:number;pause:number;variation?:number;
  normalize:boolean;cache:boolean;applyDictionary:boolean;reading:Item;
};
export type StoredDraft={id:string;revision:string;updated:number;data:Draft};

const object=(value:unknown):value is Item=>!!value&&typeof value==='object'&&!Array.isArray(value);
const id=(v:unknown):v is string=>typeof v==='string'&&/^[\w-]{1,100}$/.test(v);
const string=(v:unknown)=>typeof v==='string'?v:'';
const number=(v:unknown,min:number,max:number,fallback:number)=>
  typeof v==='number'&&Number.isFinite(v)&&v>=min&&v<=max?v:fallback;
const choice=(v:unknown,...values:string[])=>values.includes(string(v))?string(v):values[0];

export function draftData(input:Item):Draft{
  const text=string(input.text);
  const reading=object(input.reading)?input.reading:{};
  const corrections=Array.isArray(reading.reading_overrides)?reading.reading_overrides:[];
  const chars=Array.from(text);
  const reading_overrides=corrections.filter(object).flatMap(c=>{
    const start=number(c.start,0,chars.length,-1),end=number(c.end,1,chars.length,-1);
    const original=string(c.original),replacement=string(c.replacement);
    if(!Number.isInteger(start)||!Number.isInteger(end)||start<0||end<=start||!replacement||
       original!==chars.slice(start,end).join(''))return [];
    return [{start,end,original,replacement}];
  });
  const options=object(reading.ambiguity_choices)?reading.ambiguity_choices:{};
  const ambiguity_choices=Object.fromEntries(Object.entries(options).filter(([key,value])=>
    /^[a-z_]+:\d+:\d+$/i.test(key)&&(value===null||typeof value==='string'&&value.length<=100)));
  return {
    text,voiceId:id(input.voiceId)?input.voiceId:'',project:id(input.project)?input.project:'',
    sentenceIndex:Math.trunc(number(input.sentenceIndex,0,chars.length,0)),
    profile:choice(input.profile,'studio','fast','premium','conversation'),
    language:choice(input.language,'es','en'),mode:choice(input.mode,'complete','sentence','progressive'),
    speed:number(input.speed,.5,2,1),pause:number(input.pause,0,1,0),
    ...(number(input.variation,.1,1,0)?{variation:Number(input.variation)}:{}),
    normalize:input.normalize===true,cache:input.cache===true,applyDictionary:input.applyDictionary!==false,
    reading:{
      reading_mode:choice(reading.reading_mode,'natural','literal'),
      locale:choice(reading.locale,'es-CO','es-ES','es-MX','en-US'),
      number_format:choice(reading.number_format,'es-CO','en-US','auto'),
      date_order:choice(reading.date_order,'DMY','MDY'),time_format:choice(reading.time_format,'12','24'),
      commands_enabled:reading.commands_enabled===true,
      style:id(reading.style)?reading.style:'neutral',apply_dictionary:input.applyDictionary!==false,
      reading_overrides,ambiguity_choices,
    },
  };
}

export function readDraft(storage:Storage,key:string):StoredDraft|null{
  const raw=storage.getItem(draftPrefix+key);
  if(!raw)return null;
  try{
    const row:unknown=JSON.parse(raw);
    if(!object(row)||!id(row.id)||row.id!==key||!id(row.revision)||!Number.isSafeInteger(row.updated)||
       !object(row.data)||typeof row.data.text!=='string'||!row.data.text||Array.from(row.data.text).length>5000)return null;
    return {id:key,revision:row.revision,updated:Number(row.updated),data:draftData(row.data)};
  }catch{return null}
}

export function listDrafts(storage:Storage){
  const rows:StoredDraft[]=[];
  for(let i=0;i<storage.length;i++){
    const key=storage.key(i);
    if(!key?.startsWith(draftPrefix))continue;
    const row=readDraft(storage,key.slice(draftPrefix.length));
    if(row)rows.push(row);
  }
  return rows.sort((a,b)=>b.updated-a.updated||a.id.localeCompare(b.id));
}

// Call under a same-origin Web Lock. If another tab saved first, fork the
// stale editor instead of replacing the other tab's text. Each record is a
// single atomic setItem, so a rejected write preserves the previous revision.
export function saveDraft(storage:Storage,input:Draft,base:StoredDraft|null){
  if(!input.text)throw Error('empty');
  const current=base&&readDraft(storage,base.id);
  const conflict=!!base&&base.revision!==current?.revision;
  const row:StoredDraft={
    id:base&&!conflict?base.id:crypto.randomUUID(),revision:crypto.randomUUID(),
    updated:Date.now(),data:draftData(input),
  };
  storage.setItem(draftPrefix+row.id,JSON.stringify(row));
  return {row,conflict};
}

export function discardDraft(storage:Storage,base:StoredDraft){
  if(readDraft(storage,base.id)?.revision!==base.revision)return false;
  storage.removeItem(draftPrefix+base.id);
  return true;
}
