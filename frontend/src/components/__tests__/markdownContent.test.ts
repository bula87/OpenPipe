import { describe, expect, it } from 'vitest';
import React from 'react';
import { renderInlineMarkdown, stripInlineLangTags } from '../MarkdownContent';

function flattenText(nodes: React.ReactNode): string {
  if (typeof nodes === 'string' || typeof nodes === 'number') return String(nodes);
  if (Array.isArray(nodes)) return nodes.map(flattenText).join('');
  if (React.isValidElement(nodes)) return flattenText((nodes.props as any).children);
  return '';
}

describe('renderInlineMarkdown', () => {
  it('handles nested **bold** inside *italic* without leaking asterisks', () => {
    const out = renderInlineMarkdown('*Yo **ciclo** por el Turia.*', 't1');
    expect(flattenText(out)).toBe('Yo ciclo por el Turia.');
  });

  it('handles nested *italic* inside **bold** without leaking asterisks', () => {
    const out = renderInlineMarkdown('**Compré flores *por* mi madre.**', 't2');
    expect(flattenText(out)).toBe('Compré flores por mi madre.');
  });

  it('handles ***bold italic*** cleanly', () => {
    const out = renderInlineMarkdown('Use ***por favor*** to be polite.', 't3');
    expect(flattenText(out)).toBe('Use por favor to be polite.');
  });

  it('strips inline multilingual TTS language tags cleanly without touching visible text or rich Markdown', () => {
    expect(stripInlineLangTags('Cześć! <es>Hola, me llamo Sofia.</es> Zaczynamy!')).toBe(
      'Cześć! Hola, me llamo Sofia. Zaczynamy!',
    );
    expect(stripInlineLangTags('Try <lang:es>**¿Qué tal?**</lang> and <en>Good morning</en>.')).toBe(
      'Try **¿Qué tal?** and Good morning.',
    );
    expect(
      stripInlineLangTags('### <pl>Powitania</pl>\n\n| <es>**Hola**</es> | <pl>Cześć</pl> |'),
    ).toBe('### Powitania\n\n| **Hola** | Cześć |');
  });
});
