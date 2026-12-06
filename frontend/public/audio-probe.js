// Pass-through probe of the real Web Audio render graph. This is not physical listening.
class AudioProbe extends AudioWorkletProcessor {
  constructor() { super(); this.frames=0; this.peak=0; this.signalled=false; this.port.onmessage=()=>{this.signalled=false}; }
  process(inputs,outputs) {
    const input=inputs[0]||[],output=outputs[0]; let peak=0;
    for(let c=0;c<output.length;c++) {
      const source=input[c]||input[0]; if(source) output[c].set(source); else output[c].fill(0);
      for(let i=0;i<output[c].length;i++) peak=Math.max(peak,Math.abs(output[c][i]));
    }
    if(peak>0.00001&&!this.signalled){this.signalled=true;this.port.postMessage({kind:'signal',frame:currentFrame,sampleRate})}
    this.peak=Math.max(this.peak,peak);this.frames+=output[0]?.length||128;
    if(this.frames>=1024){this.port.postMessage({kind:'level',peak:this.peak,frame:currentFrame,sampleRate});this.frames=0;this.peak=0}
    return true;
  }
}
registerProcessor('avs-audio-probe',AudioProbe);
