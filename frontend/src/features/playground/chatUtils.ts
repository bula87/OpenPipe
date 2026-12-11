import type { ExamResult } from '../../components/exam/types';

export interface ChatMsg {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  runId?: string;
  examResult?: ExamResult | null;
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

export function parseOpenAISseLine(line: string): { delta?: string; done?: boolean } {
  const trimmed = line.trim();
  if (!trimmed.startsWith('data:')) return {};
  const payload = trimmed.slice(5).trim();
  if (payload === '[DONE]') return { done: true };
  try {
    const obj = JSON.parse(payload);
    const delta = obj?.choices?.[0]?.delta?.content;
    return delta ? { delta } : {};
  } catch {
    return {};
  }
}
