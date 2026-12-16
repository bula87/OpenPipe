import type { ExamResult } from '../../components/exam/types';

export interface ChatAudioPayload {
  id?: string;
  data: string;
  format?: string;
  mime_type?: string;
  transcript?: string;
}

export interface ChatMsg {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  annotatedContent?: string | null;
  quickReplies?: string[] | null;
  runId?: string;
  createdAt?: string | null;
  examResult?: ExamResult | null;
  audio?: ChatAudioPayload | null;
  transcript?: string | null;
  sttLanguage?: string | null;
  autoPlayAudio?: boolean;
}

function resolveAudioMime(audio: ChatAudioPayload): string {
  return (
    audio.mime_type ||
    (audio.format === 'wav'
      ? 'audio/wav'
      : audio.format === 'opus' || audio.format === 'ogg'
      ? 'audio/ogg'
      : audio.format === 'webm'
      ? 'audio/webm'
      : audio.format === 'flac'
      ? 'audio/flac'
      : 'audio/mpeg')
  );
}

export function audioPayloadToDataUrl(audio?: ChatAudioPayload | null): string | null {
  if (!audio?.data) return null;
  if (audio.data.startsWith('data:')) return audio.data;
  return `data:${resolveAudioMime(audio)};base64,${audio.data}`;
}

export function audioPayloadToBlobUrl(
  audio?: ChatAudioPayload | null,
): { url: string; revoke: () => void } | null {
  if (!audio?.data) return null;
  try {
    let mime = resolveAudioMime(audio);
    let b64 = audio.data;
    if (b64.startsWith('data:')) {
      const commaIdx = b64.indexOf(',');
      if (commaIdx > 0) {
        const header = b64.slice(5, commaIdx);
        const semi = header.indexOf(';');
        if (semi > 0) mime = header.slice(0, semi);
        b64 = b64.slice(commaIdx + 1);
      }
    }
    if (typeof atob === 'function' && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      const binary = atob(b64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) {
        bytes[i] = binary.charCodeAt(i);
      }
      const blob = new Blob([bytes], { type: mime });
      const url = URL.createObjectURL(blob);
      return { url, revoke: () => URL.revokeObjectURL(url) };
    }
  } catch {
    // Fallback to data URL below
  }
  const dataUrl = audioPayloadToDataUrl(audio);
  return dataUrl ? { url: dataUrl, revoke: () => {} } : null;
}

export function formatMessageTimestamp(iso?: string | null): string {
  if (!iso) return '';
  try {
    const normalized = /([zZ]|[+-]\d{2}:\d{2})$/.test(iso) ? iso : `${iso}Z`;
    const d = new Date(normalized);
    if (Number.isNaN(d.getTime())) return '';
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    const timeStr = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (sameDay) return timeStr;
    const dateStr = d.toLocaleDateString([], { month: 'short', day: 'numeric' });
    return `${dateStr}, ${timeStr}`;
  } catch {
    return '';
  }
}

export function stripPreviewMarkdown(text: string): string {
  return text
    .replace(/<\/?(?:lang(?::[a-z]{2})?|(?:en|pl|es|de|fr|it|pt|ru|ja|ko|zh))>/gi, '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/#{1,6}\s+/g, '')
    .replace(/(\*\*|__|~~|`)/g, '')
    .replace(/\*([^*\n]+)\*/g, '$1')
    .replace(/\*/g, '')
    .replace(/\|/g, ' ')
    .replace(/^\s*[-+>]+\s+/gm, '')
    .replace(/---+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function formatRelativeTime(iso?: string | null): string {
  if (!iso) return '';
  try {
    const normalized = /([zZ]|[+-]\d{2}:\d{2})$/.test(iso) ? iso : `${iso}Z`;
    const d = new Date(normalized);
    const diffMs = Math.max(0, Date.now() - d.getTime());
    const mins = Math.floor(diffMs / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h`;
    const days = Math.floor(hrs / 24);
    if (days < 7) return `${days}d`;
    return d.toLocaleDateString();
  } catch {
    return '';
  }
}

export interface ParsedSseEvent {
  delta?: string;
  audio?: ChatAudioPayload;
  stage?: string;
  userTranscript?: { text: string; language?: string };
  annotatedContent?: string;
  quickReplies?: string[];
  done?: boolean;
}

export function parseOpenAISseLine(line: string): ParsedSseEvent {
  const trimmed = line.trim();
  if (!trimmed.startsWith('data:')) return {};
  const payload = trimmed.slice(5).trim();
  if (payload === '[DONE]') return { done: true };
  try {
    const obj = JSON.parse(payload);
    if (obj?.openpipe_event && typeof obj.openpipe_event === 'object') {
      const ev = obj.openpipe_event;
      if (ev.type === 'stage' && typeof ev.stage === 'string' && ev.stage) {
        return { stage: ev.stage };
      }
      if (ev.type === 'user_transcript' && typeof ev.text === 'string' && ev.text.trim()) {
        return {
          userTranscript: {
            text: ev.text.trim(),
            language: typeof ev.language === 'string' ? ev.language : undefined,
          },
        };
      }
      if (ev.type === 'annotated_content' && typeof ev.content === 'string' && ev.content.trim()) {
        return { annotatedContent: ev.content };
      }
      if (ev.type === 'quick_replies' && Array.isArray(ev.items)) {
        const items = ev.items
          .map((x: unknown) => (typeof x === 'string' ? x.trim() : ''))
          .filter(Boolean);
        if (items.length > 0) {
          return { quickReplies: items };
        }
      }
      return {};
    }
    const deltaObj = obj?.choices?.[0]?.delta;
    const delta = typeof deltaObj?.content === 'string' ? deltaObj.content : undefined;
    const rawAudio = deltaObj?.audio;
    const audio: ChatAudioPayload | undefined =
      rawAudio && typeof rawAudio === 'object' && typeof rawAudio.data === 'string' && rawAudio.data
        ? rawAudio
        : undefined;
    if (delta || audio) {
      return { ...(delta ? { delta } : {}), ...(audio ? { audio } : {}) };
    }
    return {};
  } catch {
    return {};
  }
}
