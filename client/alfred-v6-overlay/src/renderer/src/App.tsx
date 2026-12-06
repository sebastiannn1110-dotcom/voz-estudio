import { StudioSettings } from './components/StudioSettings';
import type { StudioConfig } from '../../main/studio-provider';
import { studioTrace } from './audio/studioTrace';
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { ReactElement } from 'react';
import { AlfredAvatar } from './components/AlfredAvatar';
import { ActionDock } from './components/ActionDock';
import { ChatPanel } from './components/ChatPanel';
import { Composer } from './components/Composer';
import { LogsPanel } from './components/LogsPanel';
import { MemoryPanel } from './components/MemoryPanel';
import { NotesPanel } from './components/NotesPanel';
import { StatusPanel } from './components/StatusPanel';
import { TasksPanel } from './components/TasksPanel';
import { PushToTalk, type CaptureContext } from './components/PushToTalk';
import type { TranscriptionResult } from '../../main/types';
import { SettingsPanel } from './components/SettingsPanel';
import { speechPlayback } from './audio/speechPlayback';
import type { AlfredStatus, AlfredVideoAsset, AppSnapshot, ChatMessage, ConversationSession, LogEntry, MemoryInput, MemoryRecord, NoteInput, NoteRecord, ServiceStatus, TaskInput, TaskRecord, SendMessageInput, FileReadResult } from '../../main/types';
import type { TaskProgress } from '../../main/runtime';
import type { MusicState } from '../../main/music/model';
const emptyServices: ServiceStatus = { hasOpenAI: false, hasElevenLabs: false, hasElevenLabsApiKey: false, hasElevenLabsVoiceId: false, hasMemory: false };
export function App(): ReactElement {
    const [studio,setStudio]=useState<StudioConfig|null>(null),[mode,setMode]=useState<'chat'|'read'>(()=>localStorage.getItem('alfred.mode')==='read'?'read':'chat');
    const [messages, setMessages] = useState<ChatMessage[]>([]), [memories, setMemories] = useState<MemoryRecord[]>([]), [notes, setNotes] = useState<NoteRecord[]>([]), [tasks, setTasks] = useState<TaskRecord[]>([]), [logs, setLogs] = useState<LogEntry[]>([]);
    const [services, setServices] = useState(emptyServices), [status, setStatus] = useState<AlfredStatus>('idle'), [suspended, setSuspended] = useState(false), [video, setVideo] = useState<AlfredVideoAsset | null>(null);
    const [videoIssue, setVideoIssue] = useState('');
    const [notice, setNotice] = useState(''), [input, setInput] = useState(''), [sessionId, setSessionId] = useState(0), [sessions, setSessions] = useState<ConversationSession[]>([]);
    const [mic, setMic] = useState<boolean | null>(null), [wake, setWake] = useState(false), [wakeSupported, setWakeSupported] = useState(false), [cancelToken, setCancelToken] = useState(0), [busy, setBusy] = useState(false);
    const [progress, setProgress] = useState<TaskProgress | null>(null), [music, setMusic] = useState<MusicState | null>(null);
    const [localAttachment,setLocalAttachment]=useState<FileReadResult|null>(null);
    const [search, setSearch] = useState(''), [searchResults, setSearchResults] = useState<ChatMessage[]>([]), [recovery, setRecovery] = useState(false);
    const epoch = useRef(0), activeRequest = useRef<string | null>(null), currentSession = useRef(0), suspendedRef = useRef(false), booted = useRef(false), mounted = useRef(false), ducked = useRef(false);
    const draftRevision=useRef(0);
    const [captureActive,setCaptureActive]=useState(false),[transcript,setTranscript]=useState<TranscriptionResult|null>(null);
    const pendingCancellation=useRef<Promise<unknown>>(Promise.resolve());
    const playback = useSyncExternalStore(speechPlayback.subscribe, speechPlayback.getSnapshot);
    currentSession.current = sessionId;
    suspendedRef.current = suspended;
    function apply(snapshot: AppSnapshot) { setLocalAttachment(null); setMessages(snapshot.conversations); setMemories(snapshot.memories); setNotes(snapshot.notes); setTasks(snapshot.tasks); setServices(snapshot.services); setLogs(snapshot.logs); setVideo(snapshot.selectedVideo ?? null); setVideoIssue(snapshot.videoIssue || ''); setSessionId(snapshot.sessionId); currentSession.current = snapshot.sessionId; setSessions(snapshot.sessions); }
    async function guard(fn: () => Promise<unknown>) { try {
        await fn();
    }
    catch (e) {
        setNotice(e instanceof Error ? e.message : 'Error recuperable.');
        setStatus('error');
    } }
    async function refresh() { apply(await window.alfred.getSnapshot()); setStudio(await window.alfred.studioConfig()); }
    async function setDucking(active: boolean) { if (ducked.current === active)
        return; ducked.current = active; try {
        if (active)
            await window.alfred.beginDucking();
        else
            await window.alfred.endDucking();
    }
    catch {
        ducked.current = false;
    } }
    function stopSpeechOnly(clearPending = false) { setTranscript(null);studioTrace('stop-request'); epoch.current++; activeRequest.current = null; speechPlayback.stop(); setBusy(false); setStatus('cancelled'); pendingCancellation.current=window.alfred.cancelTask(undefined,clearPending);void pendingCancellation.current.catch(()=>{}); void setDucking(false); }
    function stop() { stopSpeechOnly(true); setCancelToken(x => x + 1); }
    async function speak(text: string, requestId: string, version: number) { if(version!==epoch.current)return; if (!services.hasVoiceProvider)throw Error('La voz local no está disponible. Compruebe el servicio y el perfil seleccionado.'); if (suspendedRef.current) {
        await setDucking(false);
        return;
    } if (false) { setStatus('idle'); await setDucking(false); return; } setStatus('generating_voice'); await setDucking(true); if(version!==epoch.current||suspendedRef.current)return; studioTrace('tts-request',undefined,{requestId,turnId:version,profile:studio?.profile}); const speech = await window.alfred.speak(text, requestId); if (version !== epoch.current || suspendedRef.current) {studioTrace('discarded',speech);return;} await speechPlayback.play(speech); }
    useEffect(() => {
        mounted.current = true;
        const bootVersion=epoch.current;
        if (!window.alfred) {
            setNotice('Abra ALFRED desde su aplicación de escritorio.');
            return;
        }
        const offProgress = window.alfred.onTaskProgress(p => { if (p.sessionId === currentSession.current) {
            setProgress(p);
            if (p.status === 'running' && activeRequest.current === p.id)
                setStatus('executing_action');
        } });
        const offClose = window.alfred.onClosing(() => { speechPlayback.stop(); setCancelToken(x => x + 1); });
        void guard(async () => {
            const s = await window.alfred.getSnapshot();
            if (!mounted.current||bootVersion!==epoch.current)
                return;
            apply(s);setStudio(await window.alfred.studioConfig());
            setProgress((await window.alfred.taskHistory(s.sessionId))[0] || null);
            const health = await window.alfred.databaseHealth();
            if(!mounted.current||bootVersion!==epoch.current)return;
            setRecovery(health.recoveryAvailable);
            if (!health.ready)
                setNotice(health.error || 'La base de datos no está disponible.');
            booted.current = true;

        });
        const timer = window.setInterval(() => { void window.alfred.musicState().then(setMusic).catch(() => { }); }, 5000);
        return () => { mounted.current = false; epoch.current++; offProgress(); offClose(); clearInterval(timer); speechPlayback.stop(); void window.alfred.cancelTask(); };
    }, []);
    useEffect(() => { if (playback.state === 'playing')
        setStatus('speaking');
    else if (playback.state === 'paused')
        setStatus('voice_paused');
    else if (playback.state === 'error') {
        setStatus('error');
        setNotice(playback.error || 'La voz falló.');
        void setDucking(false);
    }
    else if (['idle', 'ended'].includes(playback.state)) {
        if (!busy)
            setStatus(previous=>['cancelled','listening'].includes(previous)?previous:suspendedRef.current?'suspended':wake?'wake_word_listening':'idle');
        if(playback.state==='ended')void setDucking(false);
    } }, [playback.state]);
    async function prepareCapture():Promise<CaptureContext>{
        stopSpeechOnly();const context={epoch:epoch.current,session:currentSession.current,draftRevision:draftRevision.current};
        await pendingCancellation.current;
        if(context.epoch!==epoch.current||context.session!==currentSession.current||suspendedRef.current)throw Error('Captura sustituida por otra acción.');
        setStatus('listening');return context;
    }
    function receiveTranscript(result:TranscriptionResult,context:CaptureContext){
        if(context.epoch!==epoch.current||context.session!==currentSession.current){studioTrace('transcript-discarded',undefined,{requestId:result.requestId});return;}
        setTranscript(result);setStatus('idle');
        if(context.draftRevision===draftRevision.current){setInput(result.text);draftRevision.current++;setNotice('Transcripción lista. Revise o edite el texto y pulse Enviar.');
            requestAnimationFrame(()=>requestAnimationFrame(()=>studioTrace('transcript-visible',undefined,{requestId:result.requestId,captureId:result.capture?.id,applied:true})));
        }else{setNotice('Conservé lo que escribió. Puede usar la transcripción o seguir editando su borrador.');studioTrace('transcript-visible',undefined,{requestId:result.requestId,applied:false});}
    }
    async function send(content = input, attachment?: {
        id: string;
        approval: {
            id: string;
            digest: string;
        };
        requestId: string;
    }) {
        const value = content.trim();
        if (!value || suspendedRef.current)
            return;
        if (/^(?:alfred[,\s]*)?(?:detente|para|cancela|silencio|detén lo que estás haciendo)[.!\s]*$/i.test(value)) {
            stop();
            return;
        }
        const selectedMode=mode,review=transcript;setTranscript(null);setCancelToken(x=>x+1);
        if(activeRequest.current||busy)stopSpeechOnly();
        const requestId = attachment?.requestId || crypto.randomUUID(), version = ++epoch.current, origin = currentSession.current;
        speechPlayback.stop();
        activeRequest.current = requestId;
        setBusy(true);
        setInput('');
        setNotice('');
        setStatus('thinking');
        setMessages(old => [...old, { id: requestId, role: 'user', content: value, createdAt: new Date().toISOString(), sessionId: origin }]);
        const payload: SendMessageInput = { instruction: value, sessionId: origin, requestId, ...(attachment ? { attachmentId: attachment.id, approval: attachment.approval } : {}) };
        studioTrace('user-submit',undefined,{requestId,turnId:version,mode:selectedMode,asrRequestId:review?.requestId,captureId:review?.capture?.id});
        try {
            await pendingCancellation.current;
            if(version!==epoch.current||origin!==currentSession.current)return;
            if(review?.requestId){await window.alfred.transcriptionReview(review.requestId,requestId,value,selectedMode);if(version!==epoch.current||origin!==currentSession.current)return;}
            if(selectedMode==='read'){setNotice('Leer texto · sin modelo de chat');setBusy(false);await speak(value,requestId,version);return;}
            if(attachment)throw Error('El chat local sólo recibe texto; la autorización existente de archivos no se amplía.');
            if(!services.hasLocalChat)throw Error('Chat local no disponible. Inicie ALFRED V6 con su modelo Qwen3 instalado. Puede usar Leer texto.');
            studioTrace('llm-request',undefined,{requestId,turnId:version,model:services.localChatModel});
            const response = await window.alfred.localChat(payload);
            if (version !== epoch.current || origin !== currentSession.current)
                return;
            setMessages(old => [...old, response.message]);
            await new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())));
            if(version!==epoch.current||origin!==currentSession.current)return;
            studioTrace('llm-final-visible',undefined,{requestId,turnId:version,...response.llm});
            setMemories(response.memories);
            setNotes(response.notes);
            setTasks(response.tasks);
            const updatedSessions=await window.alfred.historySessions();
            if(version!==epoch.current||origin!==currentSession.current)return;
            setSessions(updatedSessions);
            setNotice(response.llmError || '');
            setBusy(false);
            if (response.cancelled) {
                setStatus('cancelled');
                await setDucking(false);
            }
            else
                await speak(response.message.content, requestId, version);
        }
        catch (e) {
            if (version === epoch.current) {
                setNotice(e instanceof Error ? e.message : 'No pude completar la solicitud.');
                setStatus('error');
                await setDucking(false);
            }
        }
        finally {
            if (version === epoch.current) {
                if(activeRequest.current===requestId)activeRequest.current = null;
                setBusy(false);
                if (!services.hasVoiceProvider)
                    setStatus('idle');
                const checked = await window.alfred.checkServices();
                if (version === epoch.current) setServices(checked);
            }
        }
    }
    async function switchSession(id: number) { stop(); apply(await window.alfred.historySelect(id)); setProgress((await window.alfred.taskHistory(id))[0] || null); setSearchResults([]); }
    async function readFile() {
        const f = await window.alfred.selectAndReadFile();
        if (!f.ok || !f.attachmentId) {
            setNotice(f.error || 'Archivo no seleccionado.');
            return;
        }
        setLocalAttachment(f);
        await analyzeAttachment(f);
    }
    async function analyzeAttachment(f:FileReadResult){
        if(!f.attachmentId)return;
        const requestId = crypto.randomUUID(), approval = await window.alfred.attachmentApproval(f.attachmentId, requestId, currentSession.current);
        setStatus('waiting_confirmation');
        if (!window.confirm('Enviar a OpenAI el contenido de ' + f.fileName + ' (' + (f.content?.length || 0) + ' caracteres'+(f.truncated?'; lectura parcial':'')+') para resumirlo en esta conversación?')) {
            setNotice('Archivo leído localmente; no se envió.');
            setStatus('idle');
            return;
        }
        await send('Lee y resume el archivo adjunto.', { id: f.attachmentId, requestId, approval: { id: approval.id, digest: approval.digest } });
    }
    async function voiceTest(repeat = false) { stopSpeechOnly(); setNotice(''); const version = ++epoch.current, requestId = crypto.randomUUID(); setStatus('generating_voice'); await setDucking(true); if(version!==epoch.current||suspendedRef.current)return; try {
        const result = repeat ? await window.alfred.repeatLast(requestId) : await window.alfred.speak('A sus órdenes, señor. Esta es una prueba de voz; el vídeo debe acompañarme solo mientras realmente hablo.', requestId, true);
        if (version === epoch.current)
            await speechPlayback.play(result);
    }
    catch (e) {
        if(version!==epoch.current)return;
        await setDucking(false);
        throw e;
    } finally { if (version === epoch.current) setServices(await window.alfred.checkServices()); } }
    async function createMemory(m: MemoryInput) { await window.alfred.saveMemory(m); setMemories(await window.alfred.getMemories()); }
    async function createNote(n: NoteInput) { await window.alfred.createNote(n); setNotes(await window.alfred.getNotes()); }
    async function createTask(t: TaskInput) { await window.alfred.createTask(t); setTasks(await window.alfred.getTasks()); }
    return <main className="app-shell">
  <header className="app-header"><div><p>Asistente personal de escritorio</p><h1>ALFRED</h1><span>Conversación, memoria y acciones verificables</span></div><StatusPanel status={status} services={services} micAvailable={mic} wakeSupported={wakeSupported} wakeEnabled={wake}/><button className="stop-task" onClick={stop}>Detener</button></header>
  <section className="cockpit"><section className="presence-zone">
   <AlfredAvatar status={status} video={video} issue={videoIssue} cancelToken={cancelToken}/>
   <div className="audio-dock"><span data-studio-state={status}>{status==='generating_voice'?(studio?.profile==='quality'?'Preparando mi voz…':'Preparando voz rápida…'):playback.state==='playing'?'Reproduciendo':playback.state==='paused'?'En pausa':'Listo'} · {studio?.profile==='quality'?'Mi voz · Qwen CPP CPU':'Conversación rápida · Piper'}</span><span>Voz de ALFRED: {playback.state === 'playing' ? 'hablando' : playback.state === 'paused' ? 'en pausa' : 'en reposo'}</span><button disabled={playback.state !== 'playing'} onClick={() => speechPlayback.pause()}>Pausar voz</button><button disabled={playback.state !== 'paused'} onClick={() => void speechPlayback.resume()}>Continuar voz</button><button onClick={stop}>Detener voz</button></div>
   <details className="advanced-actions"><summary>Acciones y vídeo</summary>
   <ActionDock disabled={busy} suspended={suspended} videoReady={!!video} onTestVoice={() => void guard(() => voiceTest())} onRepeatLast={() => void guard(() => voiceTest(true))} onOpenYoutube={() => void guard(async () => { const r = await window.alfred.openYoutube(); setNotice(JSON.stringify(r)); })} onReadFile={() => void guard(readFile)} onToggleSuspend={() => { stop(); setSuspended(!suspended); setStatus(suspended ? 'idle' : 'suspended'); }} onReset={() => void guard(async () => { stop(); apply(await window.alfred.softReset()); setSuspended(false); setProgress(null); })} onNewConversation={() => void guard(async () => { stop(); apply(await window.alfred.clearCurrentThread()); setProgress(null); })} onSelectVideo={() => void guard(async () => { await window.alfred.selectVideo(); const snapshot = await window.alfred.getSnapshot(); setVideo(snapshot.selectedVideo ?? null); setVideoIssue(snapshot.videoIssue || ''); })} onClearVideo={() => void guard(async () => { await window.alfred.clearVideo(); setVideo(null); setVideoIssue(''); })}/>
   </details>
  </section><section className="conversation-zone">
   <details className="history-panel"><summary>Conversaciones e historial</summary><label>Conversaciones<select value={sessionId} onChange={e => void guard(() => switchSession(Number(e.target.value)))}>{sessions.map(s => <option key={s.id} value={s.id}>{s.title} · {s.createdAt.slice(0, 10)} · {s.messageCount}</option>)}</select></label>
    {sessions.length >= 100 && <button onClick={() => void guard(async () => { const more = await window.alfred.historySessions(sessions.length); setSessions(old => [...old, ...more]); })}>Ver más conversaciones</button>}
    <form onSubmit={e => { e.preventDefault(); void guard(async () => setSearchResults(await window.alfred.historySearch(search))); }}><input aria-label="Buscar en todo el historial" value={search} onChange={e => setSearch(e.target.value)} placeholder="Buscar en el historial"/><button>Buscar</button></form>
    {searchResults.length > 0 && <ul>{searchResults.map(r => <li key={r.id}><button onClick={() => void guard(() => switchSession(r.sessionId!))}>{r.createdAt.slice(0, 10)} — {r.content.slice(0, 140)}</button></li>)}</ul>}
    {searchResults.length >= 100 && <button onClick={() => void guard(async () => { const more = await window.alfred.historySearch(search, searchResults.length); setSearchResults(old => [...old, ...more]); })}>Más resultados</button>}
   </details>
   {(sessions.find(s => s.id === sessionId)?.messageCount || 0) > messages.length && <button onClick={() => void guard(async () => { const origin=currentSession.current,version=epoch.current;const older = await window.alfred.historyPage(origin, Number(messages[0]?.id));if(origin===currentSession.current&&version===epoch.current)setMessages(current => [...older, ...current]); })}>Cargar mensajes anteriores</button>}
   <ChatPanel messages={messages} status={status}/>
   {progress && <section className="task-progress" aria-live="polite"><strong>{progress.instruction}</strong><p>{progress.phase}</p><ol>{progress.steps.map(step => <li key={step.id}>{step.label}: {step.result?.summary || 'En curso…'}{step.durationMs !== undefined && <small>{(step.durationMs / 1000).toFixed(1)} s</small>}</li>)}</ol><button onClick={stop}>Detener tarea</button></section>}
   {progress?.steps.map(step=>{const evidence=step.result?.evidence as {attachmentId?:string;fileName?:string}|undefined;return evidence?.attachmentId?<button key={'read-'+step.id} disabled={busy} onClick={()=>void guard(async()=>setLocalAttachment(await window.alfred.attachmentPreview(evidence.attachmentId!)))}>Ver lectura local: {evidence.fileName||'Texto'}</button>:null;})}
   {localAttachment&&<section className="local-reading"><h3>{localAttachment.fileName}</h3><p>{localAttachment.truncated?'Lectura parcial: hasta 120.000 caracteres.':'Contenido local; no se ha enviado a un proveedor.'}</p><pre>{localAttachment.content}</pre><button disabled={busy} onClick={()=>void guard(()=>analyzeAttachment(localAttachment))}>Analizar con OpenAI</button><button onClick={()=>setLocalAttachment(null)}>Cerrar lectura</button></section>}
   {music && <section className="now-playing"><strong>{music.platform === 'spotify' ? 'Spotify' : 'YouTube'} · {music.title || 'Reproductor'}</strong><span>{music.artist} · {music.status === 'playing' ? 'Reproducción observada' : music.status === 'paused' ? 'En pausa' : 'Estado pendiente'}{music.volume !== undefined ? ' · ' + music.volume + ' %' : ''}</span></section>}
   {notice && <div className="notice" role="status">{notice}</div>}
   {recovery && <button onClick={() => void guard(async () => { apply(await window.alfred.recoverDatabase()); setRecovery(false); setNotice('Copia recuperada; el archivo anterior se conservó.'); })}>Recuperar copia local de la base</button>}
   <label className="conversation-mode">Modo de ALFRED<select aria-label="Modo de ALFRED" value={mode} onChange={e=>{stop();const next=e.target.value==='read'?'read':'chat';setMode(next);localStorage.setItem('alfred.mode',next);}}><option value="chat">Chat · respuesta del modelo local</option><option value="read">Leer texto · reproducir lo escrito</option></select></label>
   <p>{mode==='chat'?(services.hasLocalChat?'Chat local · Qwen3 1.7B · respuesta en pantalla y después lectura con tu perfil.':'Chat local no disponible: inicia ALFRED V6 con el modelo instalado. Puedes usar Leer texto.'):'Leer texto reproduce el contenido escrito sin consultar un modelo de chat.'}</p>
   <button type="button" disabled={!playback.text||busy||status==='generating_voice'} onClick={()=>void guard(async()=>{stopSpeechOnly();const version=++epoch.current;await pendingCancellation.current;if(version!==epoch.current)return;await setDucking(true);await speechPlayback.replay();})}>Volver a escuchar el audio</button>
   <StudioSettings onBeforeChange={stop} onSaved={refresh}/>
   <PushToTalk available={Boolean(services.hasLocalAsr)} suspended={suspended} responding={busy||status==='generating_voice'||['playing','paused'].includes(playback.state)} cancelToken={cancelToken} prepare={prepareCapture} onTranscript={receiveTranscript} onNotice={setNotice} onActive={active=>{setCaptureActive(active);void setDucking(active);}}/>
   {transcript&&<section className="transcript-review" aria-label="Revisión de transcripción"><strong>Transcripción original · {transcript.capture?.source==='file'?'archivo de prueba':'micrófono'}</strong><p>{transcript.text}</p><button onClick={()=>{setInput(transcript.text);draftRevision.current++;studioTrace('transcript-applied',undefined,{requestId:transcript.requestId});}}>Usar transcripción</button><p>El campo de abajo contiene el mensaje que se enviará. Editarlo no confirma una transcripción literal.</p></section>}
   <Composer value={input} disabled={!input.trim() || suspended || !sessionId || captureActive} onChange={value=>{setInput(value);draftRevision.current++;}} onSubmit={() => void send()}/>
  </section><aside className="side-zone"><details className="advanced-panels"><summary>Voz, ajustes, memoria y actividad</summary><div className="advanced-panel-grid">
   <SettingsPanel onNotice={setNotice} onSaved={refresh}/>
   <MemoryPanel memories={memories} onCreate={m => void guard(() => createMemory(m))} onUpdate={(id, m) => void guard(async () => { await window.alfred.updateMemory(id, m); setMemories(await window.alfred.getMemories()); })} onDelete={id => void guard(async () => { await window.alfred.deleteMemory(id); setMemories(await window.alfred.getMemories()); })}/>
   <NotesPanel notes={notes} onCreate={n => void guard(() => createNote(n))}/><TasksPanel tasks={tasks} onCreate={t => void guard(() => createTask(t))}/>
   <LogsPanel logs={logs} onRefresh={() => void guard(async () => setLogs(await window.alfred.getLogs()))}/>
  </div></details></aside></section>
 </main>;
}
