import { contextBridge, ipcRenderer } from 'electron';
import type { AlfredVideoAsset, AppSnapshot, ChatResponse, FileReadResult, LogEntry, MemoryInput, MemoryRecord, NoteInput, NoteRecord, ServiceStatus, SpeechResult, TaskInput, TaskRecord, CaptureMetadata, TranscriptionResult, SendMessageInput, ConversationSession, ChatMessage } from './types';
import type { TaskProgress } from './runtime';
import type { Approval } from './confirmations';
import type { getSettings } from './settings';
import type { FileLocation } from './authorizedFiles';
import type { WindowsApp } from './windowsTools';
import type { MusicState } from './music/model';
import type { ManagedProfile } from './music/profiles';
const invoke = <T = unknown>(name: string, ...args: unknown[]): Promise<T> => ipcRenderer.invoke('alfred:' + name, ...args);
const subscribe = <T>(name: string, callback: (value: T) => void) => { const listener = (_e: Electron.IpcRendererEvent, value: T) => callback(value); ipcRenderer.on('alfred:' + name, listener); return () => ipcRenderer.removeListener('alfred:' + name, listener); };
const alfredApi = {
    localChat: (input: SendMessageInput) => invoke<ChatResponse>('local-chat',input),
    studioConfig: () => invoke<import('./studio-provider').StudioConfig>('studio-config'),
    saveStudioConfig: (c:import('./studio-provider').StudioConfig) => invoke<import('./studio-provider').StudioConfig>('studio-config-save',c),
    studioVoices: () => invoke<Array<{id:string;name:string;engine_id:string;languages:string[]}>>('studio-voices'),
    getSnapshot: () => invoke<AppSnapshot>('get-snapshot'),
    sendMessage: (input: SendMessageInput) => invoke<ChatResponse>('send-message', input),
    speak: (text: string, requestId?: string, retry = false) => invoke<SpeechResult>('speak', text, requestId, retry),
    repeatLast: (requestId?: string) => invoke<SpeechResult>('repeat-last', requestId),
    transcribeAudio: (base64: string, mime: string, requestId?: string, capture?: CaptureMetadata) => invoke<TranscriptionResult>('transcribe-audio', base64, mime, requestId, capture),
    transcriptionReview: (asrId:string,turnId:string,text:string,mode:string)=>invoke('transcription-review',asrId,turnId,text,mode),
    voiceTrace:(value:Record<string,unknown>)=>invoke('voice-trace',value),
    cancelTask: (requestId?: string, clearPending = false) => invoke<boolean>('cancel-task', requestId, clearPending),
    cancelTranscription: (requestId: string) => invoke('cancel-transcription', requestId),
    onTaskProgress: (callback: (state: TaskProgress) => void) => subscribe('task-progress', callback),
    onClosing: (callback: () => void) => subscribe('closing', callback),
    wakeStatus: () => invoke<{
        available: boolean;
        reason?: string;
        recognizers: string[];
    }>('wake-status'),
    startWake: () => invoke<void>('wake-start'), stopWake: () => invoke<void>('wake-stop'),
    sendWakeAudio: (base64: string) => ipcRenderer.send('alfred:wake-audio', base64),
    onWakeEvent: (callback: (event: {
        type: 'ready' | 'wake' | 'stop' | 'error' | 'ended';
        message?: string;
    }) => void) => subscribe('wake-event', callback),
    beginDucking: () => invoke('duck-start'), endDucking: () => invoke('duck-end'),
    clearCurrentThread: () => invoke<AppSnapshot>('clear-current-thread'), softReset: () => invoke<AppSnapshot>('soft-reset'),
    historySessions: (offset = 0) => invoke<ConversationSession[]>('history-sessions', offset), historySearch: (query: string, offset = 0) => invoke<ChatMessage[]>('history-search', query, offset),
    historyPage: (sessionId: number, beforeId?: number) => invoke<ChatMessage[]>('history-page', sessionId, beforeId), taskHistory: (sessionId: number) => invoke<TaskProgress[]>('task-history', sessionId),
    historySelect: (sessionId: number) => invoke<AppSnapshot>('history-select', sessionId),
    listVideos: () => invoke<AlfredVideoAsset[]>('list-videos'), getSelectedVideo: () => invoke<AlfredVideoAsset | null>('get-selected-video'), selectVideo: () => invoke<AlfredVideoAsset | null>('select-video'), clearVideo: () => invoke<null>('clear-video'),
    getMemories: () => invoke<MemoryRecord[]>('get-memories'), saveMemory: (memory: MemoryInput) => invoke<MemoryRecord>('save-memory', memory), deleteMemory: (id: number) => invoke<boolean>('delete-memory', id), updateMemory: (id: number, data: Partial<MemoryInput>) => invoke<MemoryRecord>('update-memory', id, data),
    getNotes: () => invoke<NoteRecord[]>('get-notes'), createNote: (data: NoteInput) => invoke<NoteRecord>('create-note', data),
    getTasks: () => invoke<TaskRecord[]>('get-tasks'), createTask: (data: TaskInput) => invoke<TaskRecord>('create-task', data),
    selectAndReadFile: () => invoke<FileReadResult>('select-and-read-file'),
    attachmentPreview: (attachmentId: string) => invoke<FileReadResult>('attachment-preview', attachmentId),
    attachmentApproval: (attachmentId: string, requestId: string, sessionId: number) => invoke<Approval>('attachment-approval', attachmentId, requestId, sessionId),
    checkServices: () => invoke<ServiceStatus>('check-services'), getLogs: () => invoke<LogEntry[]>('get-logs'),
    logEvent: (scope: string, message: string, data?: unknown, level: 'log' | 'error' = 'log') => invoke<void>('renderer-log', level, scope, message),
    getSettings: () => invoke<ReturnType<typeof getSettings>>('settings-get'), saveSettings: (input: Record<string, unknown>) => invoke<ReturnType<typeof getSettings>>('settings-save', input),
    databaseHealth: () => invoke<{
        ready: boolean;
        recoveryAvailable: boolean;
        error?: string;
    }>('database-health'), recoverDatabase: () => invoke<AppSnapshot>('database-recover'),
    locations: () => invoke<FileLocation[]>('locations'), authorizeFolder: () => invoke<FileLocation[]>('authorize-folder'),
    installedApps: () => invoke<WindowsApp[]>('windows-apps'), allowedApps: () => invoke<string[]>('windows-allowed'), configureApps: (ids: string[]) => invoke<string[]>('windows-configure', ids),
    profiles: () => invoke<ManagedProfile[]>('profiles'), createProfile: (name: string) => invoke<ManagedProfile>('profile-create', name), selectProfile: (id: string) => invoke<ManagedProfile>('profile-select', id),
    spotifyConfiguration: () => invoke<{
        clientId: string;
        redirectUri: string;
        configured: boolean;
        requirements: string;
    }>('spotify-configuration'),
    configureSpotify: (input: {
        clientId: string;
        redirectUri: string;
    }) => invoke('spotify-configure', input), authorizeSpotify: (profileId: string) => invoke<{
        status: string;
        summary: string;
    }>('spotify-authorize', profileId),
    spotifyDevices: (profileId: string) => invoke<Array<{
        id: string;
        name: string;
        is_active: boolean;
    }>>('spotify-devices', profileId),
    selectSpotifyDevice: (profileId: string, id: string) => invoke('spotify-device', profileId, id),
    setPlaylistAlias: (input: {
        profileId: string;
        platform: 'youtube' | 'spotify';
        accountId: string;
        alias: string;
        playlistId: string;
    }) => invoke('playlist-alias', input),
    musicState: () => invoke<MusicState | null>('music-state'), openYoutube: () => invoke('open-youtube'), searchYoutube: (query: string) => invoke('search-youtube', query),
    openUrl: (url: string) => invoke('open-url', url), fillInput: (url: string, selector: string, text: string) => invoke('fill-input', url, selector, text), clickSelector: (url: string, selector: string) => invoke('click-selector', url, selector),
    diagnoseVoice: () => invoke<{
        configured: boolean;
        reachable: boolean;
        voiceAccessible: boolean;
        status?: number;
        code?: string;
        message: string;
    }>('voice-diagnose')
};
contextBridge.exposeInMainWorld('alfred', alfredApi);
export type AlfredApi = typeof alfredApi;
