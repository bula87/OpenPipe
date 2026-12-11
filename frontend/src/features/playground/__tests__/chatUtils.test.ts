import { describe, expect, it } from 'vitest';
import { formatRelativeTime, parseOpenAISseLine, stripPreviewMarkdown } from '../chatUtils';

describe('chatUtils', () => {
  it('strips markdown formatting for clean session previews', () => {
    expect(stripPreviewMarkdown('## **Hola** `amigo` — *bienvenido*')).toBe('Hola amigo — bienvenido');
    expect(stripPreviewMarkdown('```js\nconst x = 1;\n```\nHello world')).toBe('Hello world');
  });

  it('parses OpenAI SSE data lines and [DONE]', () => {
    expect(parseOpenAISseLine('data: {"choices":[{"delta":{"content":"Hola"}}]}')).toEqual({ delta: 'Hola' });
    expect(parseOpenAISseLine('data: [DONE]')).toEqual({ done: true });
    expect(parseOpenAISseLine(': keep-alive')).toEqual({});
    expect(parseOpenAISseLine('data: not-json')).toEqual({});
  });

  it('formats recent UTC timestamps cleanly', () => {
    expect(formatRelativeTime(null)).toBe('');
    expect(formatRelativeTime(new Date().toISOString())).toBe('just now');
  });
});
