export type AlfredStatus =
  | 'idle'
  | 'wake_word_listening'
  | 'listening'
  | 'thinking'
  | 'executing_action'
  | 'generating_voice'
  | 'speaking'
  | 'voice_paused'
  | 'suspended'
  | 'error'
  | 'cancelled'
  | 'waiting_confirmation';

export type ConversationStatus = 'complete' | 'failed' | 'cancelled' | 'pending';
export interface ConversationSession { id:number; title:string; createdAt:string; updatedAt:string; messageCount:number; }

export interface ChatMessage {
  sessionId?: number;
  requestId?: string;
  status?: ConversationStatus;
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  createdAt: string;
}

export interface MemoryRecord {
  preferenceKey?: string | null;
  id: number;
  type: string;
  content: string;
  importance: number;
  tags: string;
  created_at: string;
  updated_at: string;
}

export interface MemoryInput {
  preferenceKey?: string;
  type?: string;
  content: string;
  importance?: number;
  tags?: string;
}

export interface NoteRecord {
  id: number;
  title: string | null;
  content: string;
  created_at: string;
  updated_at: string;
}

export interface NoteInput {
  title?: string;
  content: string;
}

export type TaskStatus = 'open' | 'reminder' | 'done' | 'cancelled' | string;

export interface TaskRecord {
  id: number;
  title: string;
  description: string | null;
  status: TaskStatus;
  due_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskInput {
  title: string;
  description?: string;
  status?: TaskStatus;
  dueAt?: string;
}

export interface ServiceStatus {
  hasLocalChat?: boolean;
  hasLocalAsr?: boolean;
  localChatModel?: string;
  hasVoiceProvider?: boolean;
  hasOpenAI: boolean;
  hasElevenLabs: boolean;
  hasElevenLabsApiKey: boolean;
  hasElevenLabsVoiceId: boolean;
  voiceVerification?: 'unverified' | 'verified' | 'rejected';
  hasMemory: boolean;
}

export type LogLevel = 'log' | 'error';

export interface LogEntry {
  id: string;
  timestamp: string;
  level: LogLevel;
  scope: string;
  message: string;
  data?: string;
}

export interface ActionExecutionResult {
  type: string;
  ok: boolean;
  summary: string;
  context?: string;
  needsConfirmation?: boolean;
}

export interface SpeechResult {
  jobId?: string; requestId?: string; voiceId?: string; engineId?: string;
  audioSha256?: string; delivery?: string; adapterElapsedMs?: number;
  audioBase64: string;
  mimeType: string;
  text: string;
}

export interface TranscriptionResult {
  text: string;
  durationMs?: number;
  requestId?: string;
  attemptId?: string;
  capture?: CaptureMetadata;
  audioSha256?: string;
  model?: string;
}
export interface CaptureMetadata { id:string; source:'microphone'|'file'; device_id?:string; device_label?:string; started_ms?:number; ended_ms?:number }

export interface AlfredVideoAsset {
  path: string;
  fileName: string;
  url: string;
}

export interface ChatResponse {
  llm?: Record<string, unknown>;
  requestId?: string;
  sessionId?: number;
  cancelled?: boolean;
  message: ChatMessage;
  actionSummary: string[];
  memories: MemoryRecord[];
  notes: NoteRecord[];
  tasks: TaskRecord[];
  audioBase64?: string;
  audioMimeType?: string;
  voiceError?: string;
  llmError?: string;
  pendingMemorySuggestion?: string;
}

export interface AppSnapshot {
  sessionId: number;
  sessions: ConversationSession[];
  conversations: ChatMessage[];
  memories: MemoryRecord[];
  notes: NoteRecord[];
  tasks: TaskRecord[];
  services: ServiceStatus;
  logs: LogEntry[];
  selectedVideo?: AlfredVideoAsset | null;
  videoIssue?: string;
}

export interface FileReadResult {
  truncated?: boolean;
  attachmentId?: string;
  ok: boolean;
  fileName?: string;
  filePath?: string;
  extension?: string;
  content?: string;
  error?: string;
}

export interface SendMessageInput { requestId:string; sessionId:number; instruction:string; attachmentId?:string; approval?:{id:string;digest:string}; }
