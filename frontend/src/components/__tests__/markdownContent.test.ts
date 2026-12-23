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

  it('renders only http(s) links as safe anchor elements', () => {
    const out = renderInlineMarkdown('Read [the docs](https://example.com/guide?x=1) now.', 'link-ok');
    expect(flattenText(out)).toBe('Read the docs now.');
    const anchors: React.ReactElement[] = [];
    const walk = (n: React.ReactNode) => {
      if (Array.isArray(n)) {
        n.forEach(walk);
      } else if (React.isValidElement(n)) {
        if (n.type === 'a') anchors.push(n);
        walk((n.props as any).children);
      }
    };
    walk(out);
    expect(anchors).toHaveLength(1);
    expect((anchors[0].props as any).href).toBe('https://example.com/guide?x=1');
    expect((anchors[0].props as any).target).toBe('_blank');
    expect((anchors[0].props as any).rel).toContain('noopener');
    expect((anchors[0].props as any).rel).toContain('noreferrer');
  });

  it('never renders javascript: or data: markdown links as anchors', () => {
    for (const payload of [
      '[x](javascript:alert(1))',
      '[x](data:text/html,<script>alert(1)</script>)',
      '[x](vbscript:msgbox(1))',
    ]) {
      const out = renderInlineMarkdown(payload, 'link-bad');
      const anchors: React.ReactElement[] = [];
      const walk = (n: React.ReactNode) => {
        if (Array.isArray(n)) {
          n.forEach(walk);
        } else if (React.isValidElement(n)) {
          if (n.type === 'a') anchors.push(n);
          walk((n.props as any).children);
        }
      };
      walk(out);
      expect(anchors).toHaveLength(0);
      expect(flattenText(out)).toBe(payload);
    }
  });

  it('renders <lang:xx> spans as text (or clickable phrase spans when onSpeakPhrase is provided) without leaking tags', () => {
    const plain = renderInlineMarkdown('Try <lang:es>**¿Qué tal?**</lang> today.', 'lang-plain');
    expect(flattenText(plain)).toBe('Try ¿Qué tal? today.');
    expect(flattenText(plain)).not.toContain('<lang');
    expect(flattenText(plain)).not.toContain('**');

    const spoken: Array<{ text: string; lang: string }> = [];
    const interactive = renderInlineMarkdown('Try <lang:es>**¿Qué tal?**</lang> today.', 'lang-btn', {
      onSpeakPhrase: (text, lang) => spoken.push({ text, lang }),
    });
    expect(flattenText(interactive)).toBe('Try ¿Qué tal? today.');
    const buttons: React.ReactElement[] = [];
    const findButtons = (n: React.ReactNode) => {
      if (Array.isArray(n)) {
        n.forEach(findButtons);
      } else if (React.isValidElement(n)) {
        if ((n.props as any).role === 'button') buttons.push(n);
        findButtons((n.props as any).children);
      }
    };
    findButtons(interactive);
    expect(buttons).toHaveLength(1);
    expect((buttons[0].props as any)['data-phrase-lang']).toBe('es');
    expect((buttons[0].props as any)['data-phrase-text']).toBe('¿Qué tal?');
    (buttons[0].props as any).onClick({ stopPropagation: () => {} });
    expect(spoken).toEqual([{ text: '¿Qué tal?', lang: 'es' }]);
  });

  it('renders clickable <es> pronunciation spans when onSpeakPhrase is provided and preserves nested bold', () => {
    const spoken: Array<{ text: string; lang: string }> = [];
    const out = renderInlineMarkdown(
      'Powiedz **<es>Buenos días</es>** lub <es>*¡Hola!*</es> rano.',
      't4',
      {
        onSpeakPhrase: (text, lang) => spoken.push({ text, lang }),
      },
    );
    expect(flattenText(out)).toBe('Powiedz Buenos días lub ¡Hola! rano.');

    // Find interactive button spans recursively and invoke onClick
    const buttons: React.ReactElement[] = [];
    const walk = (n: React.ReactNode) => {
      if (Array.isArray(n)) {
        n.forEach(walk);
      } else if (React.isValidElement(n)) {
        if ((n.props as any).role === 'button') buttons.push(n);
        walk((n.props as any).children);
      }
    };
    walk(out);
    expect(buttons).toHaveLength(2);
    expect((buttons[0].props as any)['data-phrase-lang']).toBe('es');
    expect((buttons[0].props as any)['data-phrase-text']).toBe('Buenos días');
    (buttons[0].props as any).onClick({ stopPropagation: () => {} });
    (buttons[1].props as any).onClick({ stopPropagation: () => {} });
    expect(spoken).toEqual([
      { text: 'Buenos días', lang: 'es' },
      { text: '¡Hola!', lang: 'es' },
    ]);
  });
});
