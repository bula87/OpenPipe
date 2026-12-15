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
  runId?: string;
  examResult?: ExamResult | null;
  audio?: ChatAudioPayload | null;
}

export function audioPayloadToDataUrl(audio?: ChatAudioPayload | null): string | null {
  if (!audio?.data) return null;
  if (audio.data.startsWith('data:')) return audio.data;
  const mime = audio.mime_type || (audio.format === 'wav' ? 'audio/wav' : audio.format === 'opus' || audio.format === 'ogg' ? 'audio/ogg' : audio.format === 'flac' ? 'audio/flac' : 'audio/mpeg');
  return `data:${mime};base64,${audio.data}`;
}

export function stripPreviewMarkdown(text: string): string {
  return text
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

export function parseOpenAISseLine(line: string): { delta?: string; audio?: ChatAudioPayload; done?: boolean } {
  const trimmed = line.trim();
  if (!trimmed.startsWith('data:')) return {};
  const payload = trimmed.slice(5).trim();
  if (payload === '[DONE]') return { done: true };
  try {
    const obj = JSON.parse(payload);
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
