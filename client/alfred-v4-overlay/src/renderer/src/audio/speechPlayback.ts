import { studioTrace } from './studioTrace';
import { recordVoiceMetric } from './voiceMetrics';
import type { SpeechResult } from '../../../main/types';

export type PlaybackState = 'idle' | 'loading' | 'playing' | 'paused' | 'ended' | 'error';
export interface SpeechSnapshot { state: PlaybackState; text?: string; error?: string }
export class SpeechPlaybackController {
  private audio: HTMLAudioElement | null = null;
  private epoch = 0;
  private playingSince: number | null = null;
  private last: SpeechResult | null = null;
  private outputDevice = '';
  private snapshot: SpeechSnapshot = { state: 'idle' };
  private listeners = new Set<() => void>();
  private detach: (() => void) | null = null;
  constructor(private createAudio: () => HTMLAudioElement = () => new Audio()) {}
  getSnapshot = (): SpeechSnapshot => this.snapshot;
  subscribe = (listener: () => void): (() => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  private emit(state: PlaybackState, error?: string): void {
    this.snapshot = { state, text: this.last?.text, ...(error ? { error } : {}) };
    this.listeners.forEach((listener) => listener());
  }
  async setOutputDevice(deviceId: string): Promise<void> {
    if (deviceId && this.audio && typeof this.audio.setSinkId !== 'function') throw new Error('Esta versión no permite seleccionar la salida de audio.');
    if (this.audio?.setSinkId) await this.audio.setSinkId(deviceId);
    this.outputDevice = deviceId;
  }
  async play(speech: SpeechResult): Promise<void> {
    if (!speech.audioBase64 || !/^audio\/(mpeg|mp4|wav|webm|ogg)$/.test(speech.mimeType)) throw new Error('El audio de voz no es válido.');
    this.stop();
    const epoch = this.epoch;
    this.last = speech; studioTrace('received',speech);
    const audio = this.audio ??= this.createAudio();
    this.emit('loading');
    const started = performance.now();
    let firstPlaying = true;
    const current = (): boolean => epoch === this.epoch;
    const playing = (event:Event): void => { if (current()) { if (firstPlaying) { recordVoiceMetric('playback-start', performance.now() - started); firstPlaying = false; } if (this.playingSince === null) this.playingSince = performance.now(); this.emit('playing'); studioTrace('playing',speech,{native:event.isTrusted,duration:audio.duration,currentTime:audio.currentTime,sinkId:audio.sinkId,muted:audio.muted,volume:audio.volume}); } };
    const pause = (): void => { if (current() && !audio.ended) { this.measurePlayback('paused'); this.emit('paused'); studioTrace('paused',speech,{currentTime:audio.currentTime}); } };
    const ended = (event:Event): void => { if (current()) { this.measurePlayback('completed'); this.emit('ended'); studioTrace('ended',speech,{native:event.isTrusted,duration:audio.duration,currentTime:audio.currentTime}); } };
    const error = (): void => { if (current()) { this.measurePlayback('error'); this.emit('error', 'No se pudo reproducir la voz. Compruebe la salida de sonido.'); } };
    audio.addEventListener('playing', playing);
    audio.addEventListener('pause', pause);
    audio.addEventListener('ended', ended);
    audio.addEventListener('error', error);
    this.detach = () => {
      audio.removeEventListener('playing', playing); audio.removeEventListener('pause', pause);
      audio.removeEventListener('ended', ended); audio.removeEventListener('error', error);
    };
    try {
      if (audio.setSinkId) await audio.setSinkId(this.outputDevice);
      else if (this.outputDevice) throw new Error('La salida de audio seleccionada no está disponible.');
      if (!current()) return;
      audio.src = `data:${speech.mimeType};base64,${speech.audioBase64}`;
      await audio.play();
      // Only the native 'playing' event marks playback, never synthesis or a promise alone.
    } catch (cause) {
      if (current()) this.emit('error', cause instanceof Error ? cause.message : 'Reproducción bloqueada.');
    }
  }
  pause(): void { this.audio?.pause(); }
  async resume(): Promise<void> {
    if (!this.audio || this.snapshot.state !== 'paused') return;
    const epoch = this.epoch;
    try { await this.audio.play(); } catch { if (epoch === this.epoch) this.emit('error', 'No se pudo continuar la voz.'); }
  }
  async replay(): Promise<void> { if (this.last) await this.play(this.last); }
  private measurePlayback(outcome: 'completed' | 'paused' | 'cancelled' | 'error'): void {
    if (this.playingSince === null) return;
    recordVoiceMetric('playback', performance.now() - this.playingSince, outcome); this.playingSince = null;
  }
  stop(): void {
    this.measurePlayback('cancelled');
    this.epoch++;
    this.detach?.(); this.detach = null;
    if (this.audio) { this.audio.pause(); this.audio.removeAttribute('src'); this.audio.load(); }
    this.emit('idle'); studioTrace('stopped',this.last||undefined,{paused:this.audio?.paused,currentTime:this.audio?.currentTime});
  }
}
export const speechPlayback = new SpeechPlaybackController();
