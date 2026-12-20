import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {discardDraft,draftPrefix,listDrafts,readDraft,saveDraft,type Draft,type StoredDraft} from './studioDrafts';

type State='empty'|'saved'|'restored'|'saving'|'copy'|'failed'|'stale'|'cleared';
const message:Record<State,string>={
  empty:'Guardado automático en este navegador',
  saved:'Borrador guardado en este navegador',
  restored:'Borrador recuperado de este navegador',
  saving:'Guardando el borrador…',
  copy:'Se guardó una copia para conservar los cambios de la otra pestaña.',
  failed:'No se pudo guardar el borrador. Copia tu texto antes de cerrar y revisa el espacio y los permisos de almacenamiento.',
  stale:'Otra pestaña cambió este borrador. Si editas el texto, se guardará una copia.',
  cleared:'Se conserva el último borrador. Puedes recuperarlo o descartarlo.',
};

export function useStudioDraft(online:boolean,snapshot:Draft,restore:(draft:Draft)=>void,clear:()=>void){
  const base=useRef<StoredDraft|null>(null),pending=useRef<Draft|null>(null);
  const owned=useRef(false),skip=useRef(true),serial=useRef(0);
  const [rows,list]=useState<StoredDraft[]>([]),[status,show]=useState<State>('empty');
  const [revision,advance]=useState(0);
  const fingerprint=JSON.stringify(snapshot);

  function select(draft:StoredDraft,apply=restore){
    ++serial.current;
    base.current=draft;owned.current=false;pending.current=null;
    skip.current=true;advance(n=>n+1);
    apply(draft.data);show('restored');
  }

  // App calls this once, only after the server has validated the local session.
  function resume(apply=restore){
    try{
      const all=listDrafts(window.localStorage);
      list(all);
      if(all.length){select(all[0],apply);return true}
    }catch{show('failed')}
    return false;
  }

  function persist(item:Draft,emergency=false){
    // On pagehide a pending Web Lock may never be granted. A fresh slot is
    // safe to write immediately, even if the other tab is mid-transaction.
    const usePrevious=!emergency&&(!!navigator.locks||owned.current);
    const {row,conflict}=saveDraft(window.localStorage,item,usePrevious?base.current:null);
    pending.current=null;base.current=row;owned.current=true;
    list(before=>[row,...before.filter(entry=>entry.id!==row.id)]);
    show(conflict?'copy':'saved');
  }

  async function locked(fn:()=>void){
    try{
      if(navigator.locks)await navigator.locks.request(draftPrefix,fn);
      else fn();
    }catch{show('failed')}
  }

  function save(){
    const key=++serial.current;
    if(!snapshot.text){
      pending.current=null;
      show(base.current?'cleared':'empty');
      return;
    }
    pending.current=snapshot;show('saving');
    void locked(()=>{if(key===serial.current)persist(snapshot)});
  }

  const previous=useRef('');
  useLayoutEffect(()=>{
    if(!online)return;
    if(previous.current===fingerprint&&!skip.current)return;
    previous.current=fingerprint;
    if(skip.current){skip.current=false;return}
    save();
  },[online,fingerprint,revision]);

  useEffect(()=>{
    const flush=()=>{
      if(!pending.current)return;
      ++serial.current;
      try{persist(pending.current,true)}catch{show('failed')}
    };
    const hidden=()=>{if(document.visibilityState==='hidden')flush()};
    window.addEventListener('pagehide',flush);
    document.addEventListener('visibilitychange',hidden);
    return()=>{
      window.removeEventListener('pagehide',flush);
      document.removeEventListener('visibilitychange',hidden);
    };
  },[]);

  useEffect(()=>{
    if(!online)return;
    function changed(event:StorageEvent){
      if(event.key!==null&&!event.key.startsWith(draftPrefix))return;
      try{
        const all=listDrafts(window.localStorage);
        list(all);
        const current=base.current;
        if(current&&!pending.current&&all.find(r=>r.id===current.id)?.revision!==current.revision)show('stale');
      }catch{show('failed')}
    }
    window.addEventListener('storage',changed);
    return()=>window.removeEventListener('storage',changed);
  },[online]);

  function discard(){
    const selected=base.current;
    if(!selected||!window.confirm('¿Descartar este borrador y vaciar el editor? Los audios del historial se conservan.'))return;
    const key=++serial.current;
    show('saving');
    void locked(()=>{
      if(key!==serial.current)return;
      if(!discardDraft(window.localStorage,selected)){show('stale');return}
      base.current=null;pending.current=null;owned.current=false;
      ++serial.current;skip.current=true;advance(n=>n+1);
      list(items=>items.filter(r=>r.id!==selected.id));show('empty');clear();
    });
  }

  function open(id:string){
    if(!id)return;
    try{
      const current=readDraft(window.localStorage,id);
      if(current)select(current);
      else show('stale');
    }catch{show('failed')}
  }

  const disabled=status==='saving'||status==='failed';
  const others=rows.filter(r=>r.revision!==base.current?.revision||status==='cleared');
  const bar=online&&<div className="draft-actions">
    <small role={status==='failed'?'alert':'status'}>{message[status]}</small>
    {status==='failed'&&snapshot.text&&<button className="quiet" type="button" onClick={save}>Reintentar guardado</button>}
    {others.length>0&&<select aria-label="Recuperar borrador" disabled={disabled} value="" onChange={e=>open(e.target.value)}>
      <option value="">Recuperar borrador…</option>
      {others.map(r=><option key={r.id} value={r.id}>{new Date(r.updated).toLocaleString('es-CO')} · {r.data.text.slice(0,42)}</option>)}
    </select>}
    {base.current&&status!=='stale'&&<button className="quiet" disabled={disabled} type="button" onClick={discard}>Descartar borrador</button>}
  </div>;
  return {bar,resume};
}
