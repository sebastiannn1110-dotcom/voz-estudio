import { app, BrowserWindow, ipcMain, net, protocol, session, type IpcMainInvokeEvent } from 'electron';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { config } from 'dotenv';
import { randomUUID } from 'node:crypto';
import { localChatStatus, generateLocalChat, cancelLocalChat } from './local-chat';
import { studioSpeech, studioAvailable, studioConfig, saveStudioConfig, studioVoices } from './studio-provider';
import { synthesizeSpeech, diagnoseElevenLabs, speechVerification } from './elevenlabs';
import { localAsrStatus, transcribeLocalAudio, cancelLocalAsr, recordAsrReview } from './local-asr';
import { appendFileSync } from 'node:fs';
import { selectAndReadFile } from './fileReader';
import { getRecentLogs, logError, log } from './logger';
import * as memory from './memory';
import { clearSelectedAlfredVideo, getSelectedAlfredVideo, getAlfredVideoSelection, listAlfredVideos, selectAlfredVideo, resolveAlfredVideoUrl } from './videoAssets';
import { getWakeStatus, startWakeRecognition, stopWakeRecognition, writeWakeAudio } from './wakeRecognition';
import * as music from './music';
import { getSettings, saveSettings, loadSettings } from './settings';
import { TaskRuntime, safeError, type TaskProgress } from './runtime';
import { runAgent } from './agent';
import { validate, object, text, nullable, id, boundedText, enumeration } from './validation';
import { confirmations } from './confirmations';
import { authorizeFolder, locations, inspectAttachment, consumeAttachment } from './authorizedFiles';
import { listInstalledApps, allowedApps, configureApps } from './windowsTools';
import { openAllowedUrl } from './webAutomation';
import type { AppSnapshot, ChatResponse, SendMessageInput, ServiceStatus } from './types';
const testing = process.env.ALFRED_TEST_MODE === '1';
if (testing && process.env.ALFRED_TEST_PROFILE) {
    app.setPath('userData', process.env.ALFRED_TEST_PROFILE);
    app.setPath('sessionData', process.env.ALFRED_TEST_PROFILE);
}
if (!testing && !app.isPackaged)
    config({ quiet: true });
let mainWindow: BrowserWindow | null = null, closing = false;
const io = new Map<string, AbortController>();
let taskGeneration = 0;
let studioChanging = false;
let progressPersistence: Promise<void> = Promise.resolve();
const runtime = new TaskRuntime((state: TaskProgress) => { progressPersistence = progressPersistence.then(() => memory.saveTaskProgress(state)).catch(e => logError('progress', 'No se pudo persistir el progreso', e)); if (mainWindow && !mainWindow.isDestroyed())
    mainWindow.webContents.send('alfred:task-progress', state); });
const clarifications = new Map<number, {
    instruction: string;
    observations: unknown[];
}>();
const lastText = new Map<number, string>();
const ownShutdown = new AbortController();
const hasLock = app.requestSingleInstanceLock();
if (!hasLock)
    app.quit();
else {
    app.on('second-instance', () => { if (mainWindow) {
        if (mainWindow.isMinimized())
            mainWindow.restore();
        mainWindow.focus();
    } });
    app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
    protocol.registerSchemesAsPrivileged([{ scheme: 'alfred-video', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true } }]);
    app.whenReady().then(async () => {
        if (!testing) {
            config({ path: join(app.getPath('userData'), '.env'), override: false, quiet: true });
            try {
                loadSettings();
            }
            catch (e) {
                logError('config', 'No se pudo cargar configuración cifrada', e);
            }
        }
        protocol.handle('alfred-video', async (request) => { if (!['GET', 'HEAD'].includes(request.method))
            return new Response('Método no permitido', { status: 405 }); try {
            const path = await resolveAlfredVideoUrl(request.url);
            if (!path)
                return new Response('Recurso no autorizado', { status: 403 });
            const origin = request.headers.get('Origin');
            const allowedOrigin = process.env.ELECTRON_RENDERER_URL && !app.isPackaged ? new URL(process.env.ELECTRON_RENDERER_URL).origin : 'null';
            if (origin && origin !== allowedOrigin)
                return new Response('Origen no autorizado', { status: 403 });
            const resource = await net.fetch(pathToFileURL(path).toString(), { headers: request.headers, method: request.method });
            const headers = new Headers(resource.headers);
            headers.set('Access-Control-Allow-Origin', allowedOrigin);
            headers.set('Vary', 'Origin');
            return new Response(request.method === 'HEAD' ? null : resource.body, { status: resource.status, statusText: resource.statusText, headers });
        }
        catch {
            return new Response('Video no disponible', { status: 404 });
        } });
        registerIpc();
        createWindow();
        session.defaultSession.setPermissionRequestHandler((contents, permission, callback) => callback(contents === mainWindow?.webContents && permission === 'media'));
        session.defaultSession.setPermissionCheckHandler((contents, permission) => contents === mainWindow?.webContents && permission === 'media');
        try {
            await memory.initMemoryDatabase();
            if (app.isPackaged && !process.env.PORTABLE_EXECUTABLE_DIR && !testing && await memory.getUserPreference('startup_configured') !== '1') {
                app.setLoginItemSettings({ openAtLogin: true, path: process.execPath, args: [] });
                await memory.setUserPreference('startup_configured', '1');
            }
        }
        catch (e) {
            logError('db', 'La base necesita recuperación', e);
        }
    }).catch(e => logError('main', 'Inicio fallido', e));
}
app.on('before-quit', () => { cancel(); stopWakeRecognition(); ownShutdown.abort(); });
app.on('window-all-closed', () => app.quit());
process.on('uncaughtException', e => logError('process', 'Error no controlado', e));
process.on('unhandledRejection', e => logError('process', 'Promesa rechazada', e));
function createWindow() {
    mainWindow = new BrowserWindow({ width: 1420, height: 960, minWidth: 1000, minHeight: 700, backgroundColor: '#050505', title: 'ALFRED', show: false, webPreferences: { preload: join(__dirname, '../preload/preload.js'), contextIsolation: true, nodeIntegration: false, sandbox: true } });
    mainWindow.webContents.on('render-process-gone', () => cancel());
    mainWindow.webContents.on('did-start-loading', () => cancel());
    mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    mainWindow.webContents.on('will-navigate', (event, url) => { if (!trustedUrl(url))
        event.preventDefault(); });
    mainWindow.once('ready-to-show', () => mainWindow?.show());
    mainWindow.on('close', event => { if (closing)
        return; event.preventDefault(); closing = true; void shutdown(); });
    if (process.env.ELECTRON_RENDERER_URL && !app.isPackaged)
        void mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL);
    else
        void mainWindow.loadFile(join(__dirname, '../renderer/index.html'));
}
function trustedUrl(url: string) { const target = process.env.ELECTRON_RENDERER_URL && !app.isPackaged ? process.env.ELECTRON_RENDERER_URL : pathToFileURL(join(__dirname, '../renderer/index.html')).toString(); try {
    const a = new URL(url), b = new URL(target);
    return a.protocol === b.protocol && a.host === b.host && a.pathname === b.pathname;
}
catch {
    return false;
} }
function assertSender(e: IpcMainInvokeEvent) { if (!mainWindow || mainWindow.isDestroyed() || e.sender.isDestroyed() || e.sender !== mainWindow.webContents || e.senderFrame !== e.sender.mainFrame || !trustedUrl(e.senderFrame.url))
    throw new Error('Remitente IPC no autorizado.'); }
function handle(name: string, fn: (...args: any[]) => any) { ipcMain.handle('alfred:' + name, (e, ...args) => { if(closing && ['wake-stop','cancel-task','cancel-transcription','duck-end','renderer-log'].includes(name))return;if(closing)throw new Error('ALFRED se está cerrando.'); assertSender(e); return fn(...args); }); }
function cancel(requestId?: string) { taskGeneration++; runtime.cancel(requestId); confirmations.cancel(requestId); for (const [key, controller] of io)
    if (!requestId || key === requestId) {
        controller.abort();
        io.delete(key);
    } void music.endMusicDucking().catch(() => { }); }
async function shutdown() { cancel(); stopWakeRecognition(); ownShutdown.abort(); mainWindow?.webContents.send('alfred:closing'); await Promise.race([music.disposeMusic(), new Promise(resolve => setTimeout(resolve, 15000))]); await progressPersistence; await memory.closeMemoryDatabase(); for (const w of BrowserWindow.getAllWindows())
    w.destroy(); app.quit(); }
async function serviceStatus(): Promise<ServiceStatus> { const chat=await localChatStatus(),asr=await localAsrStatus();return {hasLocalAsr:asr.available,hasLocalChat:chat.available,localChatModel:chat.model, hasVoiceProvider: await studioAvailable(), hasOpenAI: !!process.env.OPENAI_API_KEY, hasElevenLabsApiKey: !!process.env.ELEVENLABS_API_KEY, hasElevenLabsVoiceId: !!process.env.ELEVENLABS_VOICE_ID, hasElevenLabs: !!process.env.ELEVENLABS_API_KEY && !!process.env.ELEVENLABS_VOICE_ID, voiceVerification: speechVerification().state, hasMemory: await memory.memoryReady() }; }
async function snapshot(): Promise<AppSnapshot> { const services = await serviceStatus(); const video = services.hasMemory ? await getAlfredVideoSelection() : { asset: null, issue: 'La preferencia de vídeo no se pudo leer porque la memoria local no está disponible.' }; return { sessionId: services.hasMemory ? await memory.getCurrentSessionId() : 0, sessions: services.hasMemory ? await memory.listConversationSessions() : [], conversations: services.hasMemory ? await memory.getRecentConversations(100) : [], memories: services.hasMemory ? await memory.listMemories(100) : [], notes: services.hasMemory ? await memory.listNotes(100) : [], tasks: services.hasMemory ? await memory.listTasks(100) : [], logs: getRecentLogs(90), services, selectedVideo: video.asset, videoIssue: video.issue }; }
async function cancellable<T>(requestId: string, fn: (signal: AbortSignal) => Promise<T>) { if(studioChanging)throw Error('Espere a que termine el cambio de voz.'); boundedText(requestId, 100); if (io.has(requestId))
    throw new Error('Solicitud duplicada.'); const controller = new AbortController(); io.set(requestId, controller); try {
    const result = await fn(controller.signal);
    controller.signal.throwIfAborted();
    return result;
}
finally {
    io.delete(requestId);
} }
function registerIpc() {
    handle('get-snapshot', snapshot);
    handle('check-services', serviceStatus);
    handle('get-logs', () => getRecentLogs(90));
    handle('renderer-log', (_level, scope, event) => { boundedText(scope,80);boundedText(event,120);const metric=/^(capture|playback-start|playback) (completed|paused|cancelled|error) elapsedMs=(\d{1,9})$/.exec(event);if(scope==='voice-metrics'&&metric)log('renderer:voice-metrics','Voice phase measured',{phase:metric[1],status:metric[2],elapsedMs:Number(metric[3])}); });
    handle('settings-get', getSettings);
    handle('settings-save', (input) => { if (!input || typeof input !== 'object' || Array.isArray(input))
        throw new Error('Configuración inválida.'); return saveSettings(input); });
    handle('database-health', memory.getDatabaseHealth);
    handle('database-recover', async () => { cancel(); await memory.restoreDatabaseBackup(); return snapshot(); });
    handle('studio-config', () => studioConfig());
    handle('studio-config-save', async input => { if(studioChanging)throw Error('Hay un cambio de voz en curso.');studioChanging=true;cancel();try{return await saveStudioConfig(input);}finally{studioChanging=false;} });
    handle('studio-voices', () => studioVoices());
    handle('speak', (value, requestId = randomUUID(), retry = false) => { if (typeof retry !== 'boolean') throw new Error('Reintento de voz inválido.'); const content = boundedText(value, 20000); return cancellable(requestId, signal => studioSpeech(content, { signal, requestId, retry })); });
    handle('repeat-last', async (requestId = randomUUID()) => { const sid = await memory.getCurrentSessionId(); const messages = await memory.getSessionConversations(sid, 1000); const value = lastText.get(sid) || messages.filter(m => m.role === 'assistant' && m.status !== 'cancelled').at(-1)?.content; if (!value)
        throw new Error('No hay una respuesta que repetir.'); return cancellable(requestId, signal => studioSpeech(value, { signal, requestId, retry: true })); });
    handle('transcribe-audio', (audio, mime, requestId = randomUUID(), capture) => cancellable(requestId, signal => transcribeLocalAudio(boundedText(audio, 16777216), boundedText(mime, 100), requestId, capture, signal)));
    handle('transcription-review', (asrId,turnId,text,mode)=>recordAsrReview(boundedText(asrId,100),boundedText(turnId,100),boundedText(text,12000),boundedText(mode,10)));
    handle('voice-trace', (value) => { if(process.env.ALFRED_V6_TRACE!=='1')return;const raw=JSON.stringify(value);if(raw.length>5000)throw Error('Traza demasiado grande.');appendFileSync(join(app.getPath('userData'),'voice-trace-v6.jsonl'),raw+'\n','utf8'); });
    handle('cancel-task', async (requestId?: string, clearPending = false) => { if (typeof clearPending !== 'boolean') throw new Error('Cancelación inválida.'); if (requestId !== undefined)
        boundedText(requestId, 100); const pending=[...io.keys()].filter(key=>!requestId||key===requestId);cancel(requestId); if (clearPending) clarifications.clear();await Promise.all(pending.flatMap(key=>[cancelLocalChat(key),cancelLocalAsr(key)]));return true; });
    handle('cancel-transcription', async (requestId: string) => {boundedText(requestId,100);cancel(requestId);await cancelLocalAsr(requestId);});
    handle('wake-status', getWakeStatus);
    handle('wake-start', () => startWakeRecognition(event => { if (mainWindow && !mainWindow.isDestroyed())
        mainWindow.webContents.send('alfred:wake-event', event); }));
    handle('wake-stop', stopWakeRecognition);
    ipcMain.on('alfred:wake-audio', (e, audio) => { try {
        assertSender(e as unknown as IpcMainInvokeEvent);
        writeWakeAudio(boundedText(audio, 100000));
    }
    catch {
        stopWakeRecognition();
    } });
    handle('duck-start', music.beginMusicDucking);
    handle('duck-end', music.endMusicDucking);
    handle('clear-current-thread', async () => { cancel(); clarifications.clear(); await memory.clearCurrentThread(); return snapshot(); });
    handle('soft-reset', async () => { cancel(); clarifications.clear(); stopWakeRecognition(); return snapshot(); });
    handle('history-sessions', (offset = 0) => memory.listConversationSessions(100, offset));
    handle('history-page', (sessionId, beforeId) => memory.getSessionConversationPage(id(sessionId), beforeId === undefined ? undefined : id(beforeId), 100));
    handle('task-history', async (sessionId) => { await progressPersistence; return memory.listTaskProgress(id(sessionId)); });
    handle('history-search', (query, offset = 0) => memory.searchConversations(boundedText(query, 500), 100, offset));
    handle('history-select', async (sessionId) => { cancel(); await memory.selectConversationSession(id(sessionId)); return snapshot(); });
    handle('list-videos', listAlfredVideos);
    handle('get-selected-video', getSelectedAlfredVideo);
    handle('select-video', () => selectAlfredVideo(mainWindow));
    handle('clear-video', async () => { await clearSelectedAlfredVideo(); return null; });
    handle('get-memories', () => memory.listMemories(100));
    handle('get-notes', () => memory.listNotes(100));
    handle('get-tasks', () => memory.listTasks(100));
    const memSchema = object({ content: text(5000), type: text(100), importance: { type: 'number', minimum: 1, maximum: 5 }, tags: text(500), preferenceKey: text(120) }, ['content']);
    handle('save-memory', input => { validate(input, memSchema); return memory.saveMemory(input); });
    handle('update-memory', (key, input) => { validate(input, { ...memSchema, required: [] }); return memory.updateMemory(id(key), input); });
    handle('delete-memory', key => memory.deleteMemory(id(key)));
    handle('create-note', input => { validate(input, object({ title: text(300), content: text(12000) }, ['content'])); return memory.createNote(input); });
    handle('create-task', input => { validate(input, object({ title: text(500), description: text(5000), dueAt: text(100), status: enumeration(['open', 'done', 'reminder', 'cancelled']) }, ['title'])); return memory.createTask(input); });
    handle('select-and-read-file', () => selectAndReadFile(mainWindow));
    handle('attachment-preview', attachmentId => inspectAttachment(boundedText(attachmentId, 100)));
    handle('attachment-approval', async (attachmentId, requestId, sessionId) => { boundedText(requestId, 100); if (id(sessionId) !== await memory.getCurrentSessionId())
        throw new Error('La conversación cambió.'); const file = inspectAttachment(boundedText(attachmentId, 100)); return confirmations.create({ requestId, sessionId, action: 'analyze_attachment', destination: 'OpenAI', content: JSON.stringify({ attachmentId, fileName: file.fileName, characters: file.content?.length }) }); });
    handle('locations', locations);
    handle('authorize-folder', () => authorizeFolder(mainWindow));
    handle('windows-apps', listInstalledApps);
    handle('windows-allowed', allowedApps);
    handle('windows-configure', (ids) => { validate(ids, { type: 'array', items: text(1000), maxItems: 100 }); return configureApps(ids); });
    handle('profiles', music.listProfiles);
    handle('profile-create', name => music.createProfile(boundedText(name, 80)));
    handle('profile-select', profileId => music.selectProfile(boundedText(profileId, 100)));
    handle('spotify-configuration', music.getSpotifyConfiguration);
    handle('spotify-configure', input => { validate(input, object({ clientId: text(200), redirectUri: text(500) })); return music.configureSpotify(input); });
    handle('spotify-authorize', profileId => music.authorizeSpotify(boundedText(profileId, 100), ownShutdown.signal));
    handle('spotify-device', (profileId, deviceId) => music.selectSpotifyDevice(boundedText(profileId, 100), boundedText(deviceId, 200)));
    handle('playlist-alias', input => { validate(input, object({ profileId: text(100), platform: enumeration(['youtube', 'spotify']), accountId: text(200), alias: text(150), playlistId: text(500) })); if (input.platform === 'youtube')
        music.setYoutubeAccount(input.profileId, input.accountId); return music.setPlaylistAlias(input); });
    handle('voice-diagnose', () => diagnoseElevenLabs(ownShutdown.signal));
    handle('spotify-devices', profileId => music.listSpotifyDevices(boundedText(profileId, 100), ownShutdown.signal));
    handle('music-state', () => music.getMusicState({}));
    handle('open-youtube', () => openAllowedUrl('https://www.youtube.com/', ownShutdown.signal));
    handle('search-youtube', query => music.executeMusicAction({ action: 'search', platform: 'youtube', query: boundedText(query, 1000) }, { signal: ownShutdown.signal }));
    handle('open-url', () => ({ status: 'unavailable', summary: 'Use una herramienta específica de navegación.' }));
    handle('fill-input', () => ({ status: 'confirmation', summary: 'La escritura genérica en páginas no está habilitada: no puede eludir la confirmación de formularios.' }));
    handle('click-selector', () => ({ status: 'confirmation', summary: 'Los clics genéricos no están habilitados: no pueden eludir la política de confirmaciones.' }));
    handle('send-message', sendMessage);
    handle('local-chat', sendLocalChat);
}
async function relevantMemories(instruction:string){const relevant=await memory.recallMemories(instruction.slice(0,2000),12);const preferences=(await memory.listMemories(100)).filter(item=>['preference','style','behavior'].includes(item.type)).slice(0,12);return [...new Map([...relevant,...preferences].map(item=>[item.id,item])).values()];}
async function sendMessage(input: SendMessageInput): Promise<ChatResponse> {
    const generation = taskGeneration;
    validate(input, object({ requestId: text(100), sessionId: { type: 'number', minimum: 1 }, instruction: text(20000), attachmentId: text(100), approval: object({ id: text(100), digest: text(100) }) }, ['requestId', 'sessionId', 'instruction']));
    if (!input.instruction.trim())
        throw new Error('Escriba una instrucción.');
    const sessionId = id(input.sessionId);
    if (sessionId !== await memory.getCurrentSessionId())
        throw new Error('La conversación cambió. Vuelva a enviar la instrucción.');
    if (/^(?:alfred[,\s]*)?(?:detente|para|cancela|deten lo que estas haciendo|detén lo que estás haciendo|silencio)[.!\s]*$/i.test(input.instruction)) {
        cancel();
        clarifications.delete(sessionId);
        return { message: await memory.saveConversation('assistant', 'Tarea cancelada.', sessionId, input.requestId, 'cancelled'), actionSummary: [], memories: await memory.listMemories(), notes: await memory.listNotes(), tasks: await memory.listTasks(), cancelled: true, sessionId, requestId: input.requestId };
    }
    if (await memory.getTaskProgress(input.requestId))
        throw new Error('Esta solicitud ya está registrada; no se repetirá.');
    if (generation !== taskGeneration)
        throw new Error('La solicitud fue cancelada antes de comenzar.');
    let attachment;
    if (input.attachmentId) {
        if (!input.approval)
            throw new Error('Falta la confirmación para enviar este archivo a OpenAI.');
        const approval = confirmations.consume(input.approval.id, input.requestId, sessionId, input.approval.digest);
        const stored = JSON.parse(approval.content);
        if (stored.attachmentId !== input.attachmentId || approval.action !== 'analyze_attachment')
            throw new Error('La confirmación no corresponde al archivo.');
        const file = consumeAttachment(input.attachmentId);
        attachment = { fileName: file.fileName, content: file.content };
    }
    const context = runtime.start(input.requestId, sessionId, input.instruction);
    let placeholder: Awaited<ReturnType<typeof memory.saveConversation>> | undefined;
    try {
        const history = await memory.getSessionConversations(sessionId, 16);
        context.signal.throwIfAborted();
        await memory.saveConversation('user', input.instruction, sessionId, input.requestId, 'complete');
        context.signal.throwIfAborted();
        placeholder = await memory.saveConversation('assistant', '', sessionId, input.requestId, 'pending');
        const result = await runAgent({ instruction: input.instruction, history, memories: await relevantMemories(input.instruction), attachment, clarification: clarifications.get(sessionId) }, context, runtime);
        context.signal.throwIfAborted();
        const failed = !!result.providerError || result.results.some(step => step.status === 'failed');
        await memory.updateConversationStatus(placeholder.id, failed ? 'failed' : 'complete', result.text);
        context.signal.throwIfAborted();
        if (result.needsClarification)
            clarifications.set(sessionId, { instruction: clarifications.get(sessionId)?.instruction || input.instruction, observations: [...(clarifications.get(sessionId)?.observations || []), ...result.results] });
        else
            clarifications.delete(sessionId);
        lastText.set(sessionId, result.text);
        runtime.finish(input.requestId, result.needsClarification ? 'waiting' : failed ? 'failed' : 'complete', result.needsClarification ? 'Esperando aclaración' : 'Finalizado');
        return { sessionId, requestId: input.requestId, message: { ...placeholder, content: result.text, status: failed ? 'failed' : 'complete' }, actionSummary: result.results.map(r => r.summary), memories: await memory.listMemories(100), notes: await memory.listNotes(100), tasks: await memory.listTasks(100), llmError: result.providerError };
    }
    catch (e) {
        const cancelled = context.signal.aborted;
        const effects = runtime.get(input.requestId)?.steps.filter(step => step.result).map(step => step.result!.summary) || [];
        const value = cancelled ? 'Tarea cancelada.' + (effects.length ? '\n' + effects.join('\n') : '') : safeError(e);
        if (placeholder)
            await memory.updateConversationStatus(placeholder.id, cancelled ? 'cancelled' : 'failed', value);
        runtime.finish(input.requestId, cancelled ? 'cancelled' : 'failed', value);
        return { sessionId, requestId: input.requestId, cancelled, message: { id: placeholder?.id || input.requestId, role: 'assistant', createdAt: placeholder?.createdAt || new Date().toISOString(), sessionId, requestId: input.requestId, content: value, status: cancelled ? 'cancelled' : 'failed' }, actionSummary: effects, memories: await memory.listMemories(), notes: await memory.listNotes(), tasks: await memory.listTasks(), llmError: cancelled ? undefined : value };
    }
}

async function sendLocalChat(input:SendMessageInput):Promise<ChatResponse>{
 validate(input,object({requestId:text(100),sessionId:{type:'number',minimum:1},instruction:text(12000)},['requestId','sessionId','instruction']));
 const origin=id(input.sessionId),generation=taskGeneration;
 if(origin!==await memory.getCurrentSessionId())throw Error('La conversación cambió.');
 return cancellable(input.requestId,async signal=>{
  const history=(await memory.getSessionConversations(origin,10)).filter(m=>['user','assistant'].includes(m.role)&&(!m.status||m.status==='complete'));
  const messages=history.map(m=>({role:m.role as 'user'|'assistant',content:m.content}));
  while(messages.length&&messages.reduce((sum,m)=>sum+m.content.length,0)+input.instruction.length>24000)messages.shift();
  messages.push({role:'user',content:input.instruction});
  signal.throwIfAborted();
  const user=await memory.saveConversation('user',input.instruction,origin,input.requestId,'pending');
  let assistantId:string|undefined;
  try{
   signal.throwIfAborted();
   const result=await generateLocalChat(messages,input.requestId,signal);signal.throwIfAborted();
   if(generation!==taskGeneration||origin!==await memory.getCurrentSessionId())throw Error('Respuesta descartada por cambio de conversación.');
   await memory.updateConversationStatus(user.id,'complete',input.instruction);
   signal.throwIfAborted();
   const message=await memory.saveConversation('assistant',result.text,origin,input.requestId,'complete');assistantId=message.id;
   signal.throwIfAborted();if(generation!==taskGeneration||origin!==await memory.getCurrentSessionId())throw Error('Respuesta descartada por cambio de conversación.');lastText.set(origin,result.text);
   const {text:_,...llm}=result;
   return {requestId:input.requestId,sessionId:origin,message,llm,actionSummary:[],memories:await memory.listMemories(),notes:await memory.listNotes(),tasks:await memory.listTasks()};
  }catch(error){if(assistantId)await memory.updateConversationStatus(assistantId,'cancelled','Respuesta descartada al cancelar el turno.');await memory.updateConversationStatus(user.id,signal.aborted?'cancelled':'failed',input.instruction);throw error;}
 });
}
