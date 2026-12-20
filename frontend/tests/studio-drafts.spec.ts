import {test,expect} from '@playwright/test';
import {discardDraft,draftData,draftPrefix,listDrafts,readDraft,saveDraft} from '../src/studioDrafts';

class Local implements Storage{
  values=new Map<string,string>();
  full=false;
  get length(){return this.values.size}
  key(index:number){return [...this.values.keys()][index]??null}
  getItem(key:string){return this.values.get(key)??null}
  clear(){this.values.clear()}
  removeItem(key:string){this.values.delete(key)}
  setItem(key:string,value:string){if(this.full)throw new DOMException('Quota','QuotaExceededError');this.values.set(key,value)}
}

const data=()=>draftData({
  text:'🗣️ Habla. Tenemos 21 cajas.',voiceId:'voice-q4',project:'project-id',sentenceIndex:1,
  profile:'conversation',mode:'complete',language:'es',speed:1.1,variation:.55,pause:.65,
  normalize:true,cache:true,applyDictionary:false,reading:{
    locale:'es-CO',number_format:'auto',reading_mode:'natural',date_order:'MDY',time_format:'24',
    commands_enabled:true,style:'alegria',ambiguity_choices:{'currency:1:3':'COP'},
    reading_overrides:[{start:3,end:8,original:'Habla',replacement:'Abla'}],
  },
});

test('Unicode, Unicode offsets, corrections and the active voice round-trip intact',()=>{
  const storage=new Local(),input=data();
  const {row}=saveDraft(storage,input,null);
  const restored=readDraft(storage,row.id);
  expect(restored?.data).toEqual(input);
  expect(restored?.data.reading.reading_overrides).toEqual([{start:3,end:8,original:'Habla',replacement:'Abla'}]);
  expect(restored?.data.reading.ambiguity_choices).toEqual({'currency:1:3':'COP'});
  expect(restored?.data.voiceId).toBe('voice-q4');
  expect(restored?.data.sentenceIndex).toBe(1);
  expect(restored?.data.applyDictionary).toBe(false);
});

test('a stale tab forks its own draft and cannot discard the newer version',()=>{
  const storage=new Local();
  const {row:stale}=saveDraft(storage,data(),null);
  const {row:newer}=saveDraft(storage,{...data(),text:'Editor A'},stale);
  const other=saveDraft(storage,{...data(),text:'Editor B'},stale);
  expect(other.conflict).toBe(true);
  expect(other.row.id).not.toEqual(newer.id);
  expect(discardDraft(storage,stale)).toBe(false);
  expect(listDrafts(storage).map(r=>r.data.text).sort()).toEqual(['Editor A','Editor B']);
  expect(discardDraft(storage,other.row)).toBe(true);
  expect(listDrafts(storage)).toEqual([newer]);
  expect(saveDraft(storage,data(),other.row).conflict).toBe(true);
});

test('failed quota or empty initial state never replace a valid saved draft',()=>{
  const storage=new Local();
  const {row}=saveDraft(storage,data(),null);
  storage.full=true;
  expect(()=>saveDraft(storage,{...data(),text:'Cambio'},row)).toThrow('Quota');
  expect(()=>saveDraft(storage,{...data(),text:''},row)).toThrow('empty');
  expect(listDrafts(storage)).toEqual([row]);
});

test('unrelated storage, malformed slots and forged record identities are ignored',()=>{
  const storage=new Local();
  const {row}=saveDraft(storage,data(),null);
  storage.setItem('avs-theme','dark');
  storage.setItem(draftPrefix+'other','not json');
  storage.setItem(draftPrefix+'forged',JSON.stringify(row));
  expect(listDrafts(storage)).toEqual([row]);
  expect(storage.length).toBe(4);
  expect(discardDraft(storage,row)).toBe(true);
  expect(storage.length).toBe(3);
});

test('explicit projection excludes credentials, recordings, paths and stale offsets',()=>{
  const storage=new Local();
  const secret='PRIVATE_FIXTURE_VALUE';
  const input={...data(),token:secret,sample_path:secret,audio:secret,reference:{transcript:secret},reading:{
    ...data().reading,token:secret,sample:secret,pronunciations:[secret],
    ambiguity_choices:{token:secret,'currency:4:6':'COP'},
    reading_overrides:[{start:1,end:2,original:'wrong',replacement:secret},{start:3,end:8,original:'Habla',replacement:'Abla',blob:secret}],
  }};
  const {row}=saveDraft(storage,input,null);
  expect(storage.getItem(draftPrefix+row.id)).not.toContain(secret);
  expect(row.data.reading.reading_overrides).toEqual([{start:3,end:8,original:'Habla',replacement:'Abla'}]);
});
