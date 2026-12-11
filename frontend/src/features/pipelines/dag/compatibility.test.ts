import { describe, expect, it } from 'vitest';
import { checkPortCompatibility } from './compatibility';
import { parseOpenAISseLine } from '../../playground/PlaygroundPage';

describe('checkPortCompatibility', () => {
  it('allows matching text batch ports as full', () => {
    expect(checkPortCompatibility({ io_type: 'text', stream_modes: ['batch'] }, { io_type: 'text', stream_modes: ['batch', 'stream'] }).level).toBe('full');
  });

  it('marks stream-to-batch as soft adaptation', () => {
    expect(checkPortCompatibility({ io_type: 'text', stream_modes: ['stream'] }, { io_type: 'text', stream_modes: ['batch'] }).level).toBe('soft');
  });

  it('blocks mismatched io_type as hard error', () => {
    expect(checkPortCompatibility({ io_type: 'image', stream_modes: ['batch'] }, { io_type: 'text', stream_modes: ['batch'] }).level).toBe('hard');
  });
});

describe('parseOpenAISseLine', () => {
  it('parses OpenAI SSE delta content and DONE sentinel', () => {
    expect(parseOpenAISseLine('data: {"choices":[{"delta":{"content":"Hola"}}]}')).toEqual({ delta: 'Hola' });
    expect(parseOpenAISseLine('data: [DONE]')).toEqual({ done: true });
    expect(parseOpenAISseLine('')).toEqual({});
  });
});
