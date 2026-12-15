import { describe, expect, it } from 'vitest';
import { audioPayloadToDataUrl, formatRelativeTime, parseOpenAISseLine, stripPreviewMarkdown } from '../chatUtils';

describe('chatUtils', () => {
  it('strips markdown formatting for clean session previews', () => {
    expect(stripPreviewMarkdown('## **Hola** `amigo` — *bienvenido*')).toBe('Hola amigo — bienvenido');
    expect(stripPreviewMarkdown('```js\nconst x = 1;\n```\nHello world')).toBe('Hello world');
  });

  it('parses OpenAI SSE data lines, audio deltas, and [DONE]', () => {
    expect(parseOpenAISseLine('data: {"choices":[{"delta":{"content":"Hola"}}]}')).toEqual({ delta: 'Hola' });
    expect(
      parseOpenAISseLine('data: {"choices":[{"delta":{"audio":{"id":"a1","data":"UklGRg==","format":"wav","mime_type":"audio/wav"}}}]}'),
    ).toEqual({
      audio: { id: 'a1', data: 'UklGRg==', format: 'wav', mime_type: 'audio/wav' },
    });
    expect(parseOpenAISseLine('data: [DONE]')).toEqual({ done: true });
    expect(parseOpenAISseLine(': keep-alive')).toEqual({});
    expect(parseOpenAISseLine('data: not-json')).toEqual({});
  });

  it('builds playable data URLs from ChatAudioPayload', () => {
    expect(audioPayloadToDataUrl({ data: 'UklGRg==', format: 'wav' })).toBe('data:audio/wav;base64,UklGRg==');
    expect(audioPayloadToDataUrl({ data: 'SUQz', mime_type: 'audio/mpeg' })).toBe('data:audio/mpeg;base64,SUQz');
    expect(audioPayloadToDataUrl(null)).toBeNull();
  });

  it('formats recent UTC timestamps cleanly', () => {
    expect(formatRelativeTime(null)).toBe('');
    expect(formatRelativeTime(new Date().toISOString())).toBe('just now');
  });
});
