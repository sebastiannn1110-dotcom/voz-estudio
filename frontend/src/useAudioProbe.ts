import {useEffect,useRef,type RefObject} from 'react';
/** Observe software output samples. Never certifies a physical device or human listening. */
export function useAudioProbe(element:RefObject<HTMLAudioElement|null>,onObservation:(event:string,elapsed?:number)=>void){
 const state=useRef<{context:AudioContext;node?:AudioWorkletNode;source:MediaElementAudioSourceNode}|null>(null),callback=useRef(onObservation),stopAt=useRef<{time:number;report:typeof onObservation}|null>(null);
 callback.current=onObservation;
 async function initialize(){
  if(!element.current)return;
  if(!state.current){
   const context=new AudioContext(),source=context.createMediaElementSource(element.current);state.current={context,source};
   // Preserve playback while the probe module is loading.
   source.connect(context.destination);
   try{await context.audioWorklet.addModule('/audio-probe.js');const node=new AudioWorkletNode(context,'avs-audio-probe');state.current.node=node;source.disconnect();source.connect(node);node.connect(context.destination);node.port.onmessage=({data})=>{if(data.kind==='signal')callback.current('output_signal');if(data.kind==='level'&&data.peak<=.00001&&stopAt.current!==null){const pending=stopAt.current;stopAt.current=null;pending.report('software_stopped',performance.now()-pending.time)}}}catch{callback.current('probe_unavailable')}
  }
  if(state.current.context.state!=='running')await state.current.context.resume();
 }
 useEffect(()=>()=>{const value=state.current;value?.source.disconnect();value?.node?.disconnect();if(value&&value.context.state!=='closed')void value.context.close()},[]);
 return {resume:initialize,reset:()=>state.current?.node?.port.postMessage({reset:true}),markStop:()=>{stopAt.current=state.current?.node&&element.current&&!element.current.paused&&!element.current.ended?{time:performance.now(),report:callback.current}:null}};
}
