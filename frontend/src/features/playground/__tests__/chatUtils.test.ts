import { describe, expect, it } from 'vitest';
import {
  audioPayloadToDataUrl,
  formatMessageTimestamp,
  formatRelativeTime,
  parseOpenAISseLine,
  stripPreviewMarkdown,
} from '../chatUtils';

describe('chatUtils', () => {
  it('strips markdown formatting for clean session previews', () => {
    expect(stripPreviewMarkdown('## **Hola** `amigo` — *bienvenido*')).toBe('Hola amigo — bienvenido');
    expect(stripPreviewMarkdown('```js\nconst x = 1;\n```\nHello world')).toBe('Hello world');
    expect(stripPreviewMarkdown('Cześć! <es>Hola, ¿qué tal?</es> <lang:en>Welcome</lang>')).toBe(
      'Cześć! Hola, ¿qué tal? Welcome',
    );
  });

  it('parses OpenAI SSE data lines, audio deltas, openpipe_event, and [DONE]', () => {
    expect(parseOpenAISseLine('data: {"choices":[{"delta":{"content":"Hola"}}]}')).toEqual({ delta: 'Hola' });
    expect(
      parseOpenAISseLine('data: {"choices":[{"delta":{"audio":{"id":"a1","data":"UklGRg==","format":"wav","mime_type":"audio/wav"}}}]}'),
    ).toEqual({
      audio: { id: 'a1', data: 'UklGRg==', format: 'wav', mime_type: 'audio/wav' },
    });
    expect(parseOpenAISseLine('data: {"openpipe_event":{"type":"stage","stage":"synthesizing"}}')).toEqual({
      stage: 'synthesizing',
    });
    expect(
      parseOpenAISseLine('data: {"openpipe_event":{"type":"user_transcript","text":"Cześć!","language":"pl"}}'),
    ).toEqual({
      userTranscript: { text: 'Cześć!', language: 'pl' },
    });
    expect(parseOpenAISseLine('data: [DONE]')).toEqual({ done: true });
    expect(parseOpenAISseLine(': keepalive')).toEqual({});
    expect(parseOpenAISseLine('data: not-json')).toEqual({});
  });

  it('builds playable data URLs from ChatAudioPayload', () => {
    expect(audioPayloadToDataUrl({ data: 'UklGRg==', format: 'wav' })).toBe('data:audio/wav;base64,UklGRg==');
    expect(audioPayloadToDataUrl({ data: 'SUQz', mime_type: 'audio/mpeg' })).toBe('data:audio/mpeg;base64,SUQz');
    expect(audioPayloadToDataUrl(null)).toBeNull();
  });

  it('formats recent UTC timestamps and message clocks cleanly', () => {
    expect(formatRelativeTime(null)).toBe('');
    expect(formatRelativeTime(new Date().toISOString())).toBe('just now');
    expect(formatMessageTimestamp(null)).toBe('');
    expect(formatMessageTimestamp(new Date().toISOString()).length).toBeGreaterThan(3);
  });
});
