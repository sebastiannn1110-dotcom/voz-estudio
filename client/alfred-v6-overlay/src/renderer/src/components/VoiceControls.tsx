import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { ReactElement } from 'react';
import { Ear, Mic, MicOff, Radio, Square } from 'lucide-react';
import type { AlfredStatus, TranscriptionResult } from '../../../main/types';
import { speechPlayback } from '../audio/speechPlayback';
import { recordVoiceMetric } from '../audio/voiceMetrics';
import { VoiceActivityDetector, defaultVad } from '../audio/vad';
import { bytesToBase64, captureWakePcm, pcmToWav } from '../audio/wakePcm';

type WakeEvent = { type: 'ready' | 'wake' | 'stop' | 'error' | 'ended'; message?: string };
interface VoiceBridge {
  wakeStatus(): Promise<{ available: boolean; recognizers: string[]; reason?: string }>;
  startWake(): Promise<void>; stopWake(): Promise<void>; sendWakeAudio(base64: string): void;
  onWakeEvent(listener: (event: WakeEvent) => void): () => void;
  transcribeAudio(base64: string, mime: string, requestId?: string): Promise<TranscriptionResult>;
  cancelTranscription(requestId: string): Promise<void>;
}
interface VoiceControlsProps {
  disabled: boolean; suspended: boolean; cancelToken?: number;
  onCommand(command: string): void; onStatus(status: AlfredStatus): void; onNotice(notice: string): void;
  onMicState(available: boolean): void; onSupportState(supported: boolean): void; onWakeState(enabled: boolean): void;
  onCaptureState?(active: boolean): void; onStopSpeech?(): void;
}
interface Recording { epoch: number; chunks: Int16Array[]; elapsed: number; vad: VoiceActivityDetector }
function readSetting(key: string, fallback: string): string { try { return localStorage.getItem(`alfred.voice.${key}`) ?? fallback; } catch { return fallback; } }
function writeSetting(key: string, value: string): void { try { localStorage.setItem(`alfred.voice.${key}`, value); } catch { /* Ephemeral configuration still works. */ } }
export function VoiceControls(props: VoiceControlsProps): ReactElement {
  const latest = useRef(props); latest.current = props;
  const api = window.alfred as unknown as VoiceBridge | undefined;
  const [enabled, setEnabled] = useState(() => readSetting('wakeEnabled', 'true') === 'true');
  const enabledRef = useRef(enabled); enabledRef.current = enabled;
  const [supported, setSupported] = useState(false);
  const supportedRef = useRef(false);
  const [micReady, setMicReady] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [inputId, setInputId] = useState(() => readSetting('input', ''));
  const [outputId, setOutputId] = useState(() => readSetting('output', ''));
  const [silenceMs, setSilenceMs] = useState(() => Math.max(500, Math.min(3000, Number(readSetting('silenceMs', '1100')) || 1100)));
  const [maxSeconds, setMaxSeconds] = useState(() => Math.max(10, Math.min(120, Number(readSetting('maxSeconds', '45')) || 45)));
  const settingsRef = useRef({ inputId, silenceMs, maxSeconds }); settingsRef.current = { inputId, silenceMs, maxSeconds };
  const [phase, setPhase] = useState<'off' | 'starting' | 'wake' | 'recording' | 'transcribing'>('off');
  const phaseRef = useRef(phase); phaseRef.current = phase;
  const [lastTranscript, setLastTranscript] = useState('');
  const [error, setError] = useState('');
  const playback = useSyncExternalStore(speechPlayback.subscribe, speechPlayback.getSnapshot);
  const generation = useRef(0);
  const streamRef = useRef<MediaStream | null>(null);
  const closePcm = useRef<(() => void) | null>(null);
  const recording = useRef<Recording | null>(null);
  const preRoll = useRef<Int16Array[]>([]);
  const requestId = useRef<string | null>(null);
  const mounted = useRef(false);
  const nativeActive = useRef(false);
  const restartTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const echoCooldown = useRef(0);

  function updatePhase(next: typeof phase): void { phaseRef.current = next; if (mounted.current) setPhase(next); }
  function stopStreams(): void {
    nativeActive.current = false;
    void api?.stopWake?.().catch(() => {});
    closePcm.current?.(); closePcm.current = null;
    const stream = streamRef.current; streamRef.current = null;
    stream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    preRoll.current = [];
  }
  function cancelCapture(notify = false): void {
    const hadCapture = Boolean(recording.current || requestId.current);
    generation.current++;
    if (restartTimer.current) clearTimeout(restartTimer.current);
    if (recording.current) recordVoiceMetric('capture', recording.current.elapsed, 'cancelled');
    recording.current = null;
    if (requestId.current) void api?.cancelTranscription?.(requestId.current).catch(() => {});
    requestId.current = null;
    stopStreams(); updatePhase('off');
    latest.current.onCaptureState?.(false);
    if (hadCapture && mounted.current && !latest.current.suspended) latest.current.onStatus('cancelled');
    if (notify) latest.current.onNotice('Captura y transcripción detenidas.');
  }
  async function refreshDevices(): Promise<void> {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    const list = await navigator.mediaDevices.enumerateDevices();
    if (mounted.current) setDevices(list.filter((item) => item.kind === 'audioinput' || item.kind === 'audiooutput'));
  }
  function scheduleWake(): void {
    if (restartTimer.current) clearTimeout(restartTimer.current);
    if (!mounted.current || !enabledRef.current || !supportedRef.current || latest.current.suspended || latest.current.disabled) return;
    restartTimer.current = setTimeout(() => { void startWake(); }, 700);
  }
  async function openStream(epoch: number): Promise<boolean> {
    if (streamRef.current) return true;
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('La captura de audio no está disponible.');
    const input = settingsRef.current.inputId;
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { deviceId: input ? { exact: input } : undefined, channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    if (!mounted.current || epoch !== generation.current) { stream.getTracks().forEach((track) => track.stop()); return false; }
    streamRef.current = stream;
    stream.getAudioTracks().forEach((track) => { track.onended = () => { cancelCapture(); setMicReady(false); latest.current.onMicState(false); setError('El micrófono se desconectó. Seleccione otro o vuelva a conectarlo.'); }; });
    const stop = await captureWakePcm(stream, (pcm) => receivePcm(pcm, epoch));
    if (!mounted.current || epoch !== generation.current) { stop(); stream.getTracks().forEach((track) => track.stop()); return false; }
    closePcm.current = stop; setMicReady(true); latest.current.onMicState(true); void refreshDevices(); return true;
  }
  function receivePcm(pcm: Int16Array, epoch: number): void {
    if (epoch !== generation.current || !mounted.current) return;
    const active = recording.current;
    if (active) {
      active.chunks.push(pcm); active.elapsed += pcm.length / 16;
      let square = 0; for (const sample of pcm) square += (sample / 32768) ** 2;
      const decision = active.vad.observe(Math.sqrt(square / pcm.length), active.elapsed);
      if (decision === 'no-speech') { cancelCapture(); latest.current.onNotice('No se detectó una orden. Puede volver a intentarlo.'); scheduleWake(); }
      else if (decision !== 'continue') void finishCapture();
    } else if (nativeActive.current) {
      preRoll.current.push(pcm); if (preRoll.current.length > 12) preRoll.current.shift();
      api?.sendWakeAudio(bytesToBase64(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength)));
    }
  }
  async function startWake(): Promise<void> {
    if (!mounted.current || !enabledRef.current || !supportedRef.current || latest.current.suspended || latest.current.disabled || recording.current || requestId.current || nativeActive.current) return;
    const epoch = generation.current;
    updatePhase('starting');
    try {
      nativeActive.current = true;
      const nativeReady = api!.startWake();
      // Consume native rejection immediately while permission/audio initialization is pending.
      const settled = nativeReady.then(() => null, (failure: unknown) => failure);
      if (!await openStream(epoch)) { await settled; return; }
      const failure = await settled; if (failure) throw failure;
      if (epoch !== generation.current || !mounted.current) return;
      updatePhase('wake'); setError(''); latest.current.onWakeState(true);
      if (!latest.current.disabled) latest.current.onStatus('wake_word_listening');
    } catch (cause) {
      if (epoch !== generation.current || !mounted.current) return;
      stopStreams(); updatePhase('off'); latest.current.onWakeState(false);
      if (!latest.current.disabled && !latest.current.suspended && speechPlayback.getSnapshot().state !== 'playing') latest.current.onStatus('idle');
      setError(cause instanceof Error ? cause.message : 'No se pudo iniciar la escucha local.');
    }
  }
  async function listenOnce(fromWake = false): Promise<void> {
    if (recording.current || requestId.current || latest.current.suspended || latest.current.disabled || phaseRef.current === 'starting') return;
    updatePhase('starting');
    speechPlayback.stop(); latest.current.onStopSpeech?.();
    const epoch = generation.current;
    try {
      nativeActive.current = false; void api?.stopWake?.().catch(() => {});
      latest.current.onCaptureState?.(true);
      if (!await openStream(epoch)) return;
      recording.current = { epoch, chunks: fromWake ? preRoll.current.slice() : [], elapsed: 0,
        vad: new VoiceActivityDetector({ ...defaultVad, silenceMs: settingsRef.current.silenceMs, maxMs: settingsRef.current.maxSeconds * 1000 }) };
      preRoll.current = []; updatePhase('recording'); setError(''); latest.current.onStatus('listening');
      latest.current.onNotice('Lo escucho. La captura termina al dejar de hablar; también puede detenerla.');
    } catch (cause) {
      if (epoch !== generation.current || !mounted.current) return;
      cancelCapture(); setMicReady(false); latest.current.onMicState(false);
      setError(cause instanceof Error ? cause.message : 'No se pudo acceder al micrófono.');
    }
  }
  async function finishCapture(): Promise<void> {
    const active = recording.current; if (!active) return;
    recordVoiceMetric('capture', active.elapsed);
    recording.current = null; stopStreams(); updatePhase('transcribing'); latest.current.onStatus('thinking');
    const id = crypto.randomUUID(); requestId.current = id;
    try {
      const result = await api?.transcribeAudio(bytesToBase64(pcmToWav(active.chunks)), 'audio/wav', id);
      if (!mounted.current || active.epoch !== generation.current || requestId.current !== id) return;
      const text = result?.text.trim().replace(/^alfred[,:\s]*/i, '').trim() ?? '';
      if (!text) throw new Error('No se entendió una orden. Inténtelo de nuevo.');
      setLastTranscript(text); latest.current.onCommand(text);
    } catch (cause) {
      if (mounted.current && active.epoch === generation.current) { setError(cause instanceof Error ? cause.message : 'No se pudo transcribir.'); latest.current.onCaptureState?.(false); latest.current.onStatus('idle'); }
    } finally {
      if (active.epoch === generation.current) { requestId.current = null; updatePhase('off'); scheduleWake(); }
    }
  }
  useEffect(() => {
    mounted.current = true;
    const unsubscribe = api?.onWakeEvent?.((event) => {
      if (!mounted.current || !nativeActive.current) return;
      if (event.type === 'stop') {
        if (latest.current.disabled) return;
        const output = speechPlayback.getSnapshot();
        if (output.state === 'playing' && /alfred\s+(silencio|detente|basta)/i.test(output.text ?? '')) return;
        speechPlayback.stop(); latest.current.onStopSpeech?.(); cancelCapture(); scheduleWake(); return;
      }
      if (event.type === 'wake') {
        // The synthesizer never activates capture: while it plays (plus its echo tail) only stop is accepted.
        if (latest.current.disabled || speechPlayback.getSnapshot().state === 'playing' || Date.now() < echoCooldown.current) return;
        void listenOnce(true);
      }
      if (event.type === 'error' || event.type === 'ended') { cancelCapture(); latest.current.onWakeState(false); if (!latest.current.disabled && !latest.current.suspended && speechPlayback.getSnapshot().state !== 'playing') latest.current.onStatus('idle'); setError(event.message || 'Se interrumpió la escucha local. Pulse Reintentar escucha para recuperarla.'); }
    });
    void refreshDevices();
    void api?.wakeStatus?.().then((result) => {
      if (!mounted.current) return; supportedRef.current = result.available; setSupported(result.available); latest.current.onSupportState(result.available);
      if (!result.available) setError(result.reason || 'Instale el paquete de reconocimiento español de Windows para activar por voz.');
      else scheduleWake();
    }).catch(() => { if (mounted.current) setError('No se pudo comprobar el reconocimiento local.'); });
    const changed = (): void => {
      void navigator.mediaDevices.enumerateDevices().then((list) => {
        if (!mounted.current) return; setDevices(list.filter((item) => item.kind === 'audioinput' || item.kind === 'audiooutput'));
        if (settingsRef.current.inputId && !list.some((item) => item.kind === 'audioinput' && item.deviceId === settingsRef.current.inputId)) {
          cancelCapture(); setInputId(''); writeSetting('input', ''); setError('La entrada seleccionada se desconectó; se usará la predeterminada.'); scheduleWake();
        } else if (phaseRef.current === 'off') scheduleWake();
        const output = readSetting('output', '');
        if (output && !list.some((item) => item.kind === 'audiooutput' && item.deviceId === output)) {
          setOutputId(''); writeSetting('output', ''); void speechPlayback.setOutputDevice('').catch(() => {}); setError('La salida seleccionada se desconectó; se usará la predeterminada.');
        }
      }).catch(() => {});
    };
    navigator.mediaDevices?.addEventListener('devicechange', changed);
    return () => { mounted.current = false; unsubscribe?.(); navigator.mediaDevices?.removeEventListener('devicechange', changed); cancelCapture(); };
  }, []);
  useEffect(() => { if (playback.state === 'playing') echoCooldown.current = Date.now() + 1000; else echoCooldown.current = Date.now() + 600; }, [playback.state]);
  useEffect(() => { if (props.suspended) cancelCapture(); else scheduleWake(); }, [props.suspended]);
  useEffect(() => { if (props.disabled) cancelCapture(); else scheduleWake(); }, [props.disabled]);
  useEffect(() => { cancelCapture(); scheduleWake(); }, [props.cancelToken]);
  useEffect(() => { cancelCapture(); writeSetting('input', inputId); scheduleWake(); }, [inputId]);
  useEffect(() => { writeSetting('output', outputId); void speechPlayback.setOutputDevice(outputId).catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'No se pudo cambiar la salida.')); }, [outputId]);
  function toggleWake(): void {
    const next = !enabledRef.current; enabledRef.current = next; setEnabled(next); writeSetting('wakeEnabled', String(next)); latest.current.onWakeState(next);
    if (next) void startWake(); else cancelCapture();
  }
  return <section className="panel voice-panel"><header><h2>Voz</h2><span>{phase === 'wake' ? 'Activación local lista' : phase === 'recording' ? 'Escuchando orden' : phase === 'transcribing' ? 'Transcribiendo' : phase === 'starting' ? 'Preparando micrófono' : 'Pausada'}</span></header>
    <div className="voice-state">{micReady ? <Mic size={20} /> : <MicOff size={20} />}<div><strong>{supported ? 'Activación local de Windows' : 'Activación no disponible'}</strong><p>Diga «Alfred» y su orden. La captura se pausa al preparar o reproducir una respuesta. Use Detener para interrumpir.</p></div></div>
    <div className="voice-actions"><button type="button" disabled={props.disabled || props.suspended || phase === 'starting' || phase === 'recording' || phase === 'transcribing'} onClick={() => void listenOnce()}><Ear size={18} />Escuchar ahora</button>
      {phase === 'recording' ? <button type="button" onClick={() => void finishCapture()}><Square size={18} />Terminar y transcribir</button> : null}
      {phase === 'recording' || phase === 'transcribing' ? <button type="button" onClick={() => { cancelCapture(true); scheduleWake(); }}><Square size={18} />Cancelar captura</button> : null}
      {enabled && supported && phase === 'off' && !props.suspended ? <button type="button" onClick={() => void startWake()}>Reintentar escucha</button> : null}
      <button type="button" disabled={!supported || props.suspended} onClick={toggleWake}><Radio size={18} />{enabled ? 'Pausar escucha' : 'Activar escucha'}</button>
      <button type="button" onClick={() => { speechPlayback.stop(); latest.current.onStopSpeech?.(); }}><Square size={18} />Detener voz</button></div>
    <label>Micrófono <select aria-label="Micrófono" value={inputId} onChange={(event) => setInputId(event.target.value)}><option value="">Predeterminado</option>{devices.filter((item) => item.kind === 'audioinput' && item.deviceId !== 'default').map((item, index) => <option key={item.deviceId || index} value={item.deviceId}>{item.label || `Entrada ${index + 1}`}</option>)}</select></label>
    <label>Salida de voz <select aria-label="Salida de voz" value={outputId} onChange={(event) => setOutputId(event.target.value)}><option value="">Predeterminada</option>{devices.filter((item) => item.kind === 'audiooutput' && item.deviceId !== 'default').map((item, index) => <option key={item.deviceId || index} value={item.deviceId}>{item.label || `Salida ${index + 1}`}</option>)}</select></label>
    <label>Pausa al terminar de hablar <select aria-label="Pausa al terminar de hablar" value={silenceMs} onChange={(event) => { const value = Number(event.target.value); setSilenceMs(value); writeSetting('silenceMs', String(value)); }}><option value={700}>0,7 segundos</option><option value={1100}>1,1 segundos</option><option value={1600}>1,6 segundos</option><option value={2400}>2,4 segundos</option></select></label>
    <label>Duración máxima <select aria-label="Duración máxima" value={maxSeconds} onChange={(event) => { const value = Number(event.target.value); setMaxSeconds(value); writeSetting('maxSeconds', String(value)); }}><option value={15}>15 segundos</option><option value={45}>45 segundos</option><option value={90}>90 segundos</option></select></label>
    <p>La activación se procesa en este equipo. El dictado requiere su proveedor configurado; la prueba V5 utiliza chat por texto. La voz usa el perfil local seleccionado en ALFRED Voice Studio.</p>
    <div className="voice-debug"><span>Última orden</span><p>{lastTranscript || 'Ninguna todavía.'}</p>{error ? <p className="voice-error" role="alert">{error}</p> : null}</div>
  </section>;
}
