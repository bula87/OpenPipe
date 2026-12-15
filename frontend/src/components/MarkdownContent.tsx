import React from 'react';

interface MarkdownContentProps {
  content: string;
}

/**
 * Render inline markdown (**bold**, *italic*, ~~strike~~, `code`, [text](url))
 * as safe React nodes without dangerouslySetInnerHTML.
 */
export function renderInlineMarkdown(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  // Match inline code, ***bold italic***, **bold** (allowing nested *italic*), *italic* (allowing nested **bold**), ~~strike~~, or safe http(s) links
  const pattern =
    /(`[^`\n]+`|\*\*\*[^*\n]+?\*\*\*|\*\*(?:(?!\*\*).)+?\*\*|__(?:(?!__).)+?__|~~[^~\n]+?~~|\*(?!\*|\s)(?:\*\*[^*\n]+?\*\*|[^*\n])+?(?<!\*)\*(?!\*)|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\))/g;

  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let k = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIdx) {
      nodes.push(text.slice(lastIdx, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-i-${k++}`;

    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code
          key={key}
          className="px-1.5 py-0.5 rounded-md bg-[#F7F5F0] border border-[#EAE4DA] font-mono text-[0.86em] text-[#C85F28]"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith('***') && token.endsWith('***') && token.length > 6) {
      nodes.push(
        <strong key={key} className="font-bold italic text-[#1E1D1B]">
          {renderInlineMarkdown(token.slice(3, -3), key)}
        </strong>,
      );
    } else if ((token.startsWith('**') && token.endsWith('**')) || (token.startsWith('__') && token.endsWith('__'))) {
      nodes.push(
        <strong key={key} className="font-bold text-[#1E1D1B]">
          {renderInlineMarkdown(token.slice(2, -2), key)}
        </strong>,
      );
    } else if (token.startsWith('~~') && token.endsWith('~~')) {
      nodes.push(
        <del key={key} className="line-through text-[#8E8980]">
          {renderInlineMarkdown(token.slice(2, -2), key)}
        </del>,
      );
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(
        <em key={key} className="italic">
          {renderInlineMarkdown(token.slice(1, -1).trim(), key)}
        </em>,
      );
    } else if (match[2] && match[3]) {
      nodes.push(
        <a
          key={key}
          href={match[3]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-[#D4622A] underline underline-offset-2 hover:text-[#B84A16]"
        >
          {match[2]}
        </a>,
      );
    } else {
      nodes.push(token);
    }

    lastIdx = pattern.lastIndex;
  }

  if (lastIdx < text.length) {
    nodes.push(text.slice(lastIdx));
  }
  return nodes;
}

const renderInline = renderInlineMarkdown;

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('-')) return false;
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(trimmed);
}

function parseTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

const INLINE_LANG_TAG_RE = /<\/?(?:lang(?::[a-z]{2})?|(?:en|pl|es|de|fr|it|pt|ru|ja|ko|zh))>/gi;

export function stripInlineLangTags(text: string): string {
  return (text || '').replace(INLINE_LANG_TAG_RE, '');
}

export const MarkdownContent: React.FC<MarkdownContentProps> = ({ content }) => {
  const lines = stripInlineLangTags(content).replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let bKey = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    // Blank line
    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // skip closing fence
      blocks.push(
        <div key={`b-${bKey++}`} className="rounded-2xl border border-[#EAE4DA] bg-[#F7F5F0] overflow-hidden my-2">
          {lang && (
            <div className="px-3 py-1 text-[10px] font-mono uppercase tracking-wider text-[#7A746B] border-b border-[#EAE4DA] bg-[#F2EFE8]">
              {lang}
            </div>
          )}
          <pre className="p-3 text-xs font-mono text-[#1E1D1B] overflow-x-auto leading-relaxed">
            <code>{codeLines.join('\n')}</code>
          </pre>
        </div>,
      );
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`b-${bKey++}`} className="border-t border-[#EAE4DA] my-3" />);
      i += 1;
      continue;
    }

    // Headings
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2];
      const key = `b-${bKey++}`;
      const cls =
        level === 1
          ? 'text-base font-extrabold text-[#1E1D1B] mt-3 mb-1.5'
          : level === 2
          ? 'text-[15px] font-bold text-[#1E1D1B] mt-3 mb-1'
          : 'text-sm font-bold text-[#2F2D2A] mt-2.5 mb-1';
      blocks.push(
        <div key={key} className={cls}>
          {renderInline(text, key)}
        </div>,
      );
      i += 1;
      continue;
    }

    // GFM Table
    if (trimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = parseTableRow(lines[i]);
      i += 2; // skip header & separator
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim() !== '') {
        rows.push(parseTableRow(lines[i]));
        i += 1;
      }
      const key = `b-${bKey++}`;
      blocks.push(
        <div key={key} className="my-2.5 w-full max-w-full overflow-x-auto rounded-2xl border border-[#EAE4DA] bg-white">
          <table className="w-full min-w-max text-[11px] sm:text-xs text-left border-collapse">
            <thead>
              <tr className="bg-[#F7F5F0] border-b border-[#EAE4DA]">
                {headers.map((h, hi) => (
                  <th key={hi} className="px-2 py-1.5 font-bold text-[#1E1D1B] align-bottom">
                    {renderInline(h, `${key}-th-${hi}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F0EBE1]">
              {rows.map((row, ri) => (
                <tr key={ri} className="hover:bg-[#FCFBF8]">
                  {headers.map((_, ci) => (
                    <td key={ci} className="px-2 py-1.5 text-[#3F3D39] align-top break-words">
                      {renderInline(row[ci] || '', `${key}-td-${ri}-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const qLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        qLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      const key = `b-${bKey++}`;
      blocks.push(
        <blockquote
          key={key}
          className="my-2 pl-3.5 pr-2 py-1.5 border-l-[3px] border-[#F7945E] bg-[#FFFBF8] rounded-r-xl text-[#4F4B45] space-y-1"
        >
          {qLines.map((ql, qi) =>
            /^[-*+]\s+/.test(ql) ? (
              <div key={qi} className="flex items-start gap-1.5 leading-relaxed">
                <span className="text-[#E57A42] font-bold">•</span>
                <span>{renderInline(ql.replace(/^[-*+]\s+/, ''), `${key}-q-${qi}`)}</span>
              </div>
            ) : (
              <p key={qi} className="leading-relaxed">
                {renderInline(ql, `${key}-q-${qi}`)}
              </p>
            ),
          )}
        </blockquote>,
      );
      continue;
    }

    // Unordered / Checkbox List
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: { text: string; checkbox?: boolean }[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        const raw = lines[i].trim().replace(/^[-*+]\s+/, '');
        const cb = /^\[( |x|X)\]\s+(.*)$/.exec(raw);
        if (cb) {
          items.push({ text: cb[2], checkbox: cb[1].toLowerCase() === 'x' });
        } else {
          items.push({ text: raw });
        }
        i += 1;
      }
      const key = `b-${bKey++}`;
      blocks.push(
        <ul key={key} className="my-1.5 space-y-1 pl-4 list-disc marker:text-[#E57A42]">
          {items.map((it, ii) =>
            it.checkbox !== undefined ? (
              <li key={ii} className="list-none -ml-4 flex items-start gap-2 leading-relaxed">
                <span
                  className={`mt-1 w-3.5 h-3.5 rounded border inline-flex items-center justify-center text-[10px] shrink-0 ${
                    it.checkbox
                      ? 'bg-[#F7945E] border-[#F7945E] text-white'
                      : 'bg-white border-[#CFC8BC] text-transparent'
                  }`}
                >
                  ✓
                </span>
                <span>{renderInline(it.text, `${key}-li-${ii}`)}</span>
              </li>
            ) : (
              <li key={ii} className="leading-relaxed">
                {renderInline(it.text, `${key}-li-${ii}`)}
              </li>
            ),
          )}
        </ul>,
      );
      continue;
    }

    // Ordered List (preserve starting number across separated items)
    const olStartMatch = /^(\d+)[.)]\s+/.exec(trimmed);
    if (olStartMatch) {
      const startNum = Math.max(1, parseInt(olStartMatch[1], 10) || 1);
      const items: string[] = [];
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ''));
        i += 1;
      }
      const key = `b-${bKey++}`;
      blocks.push(
        <ol
          key={key}
          start={startNum}
          className="my-1.5 space-y-1 pl-5 list-decimal marker:text-[#E57A42] marker:font-semibold"
        >
          {items.map((it, ii) => (
            <li key={ii} className="leading-relaxed">
              {renderInline(it, `${key}-ol-${ii}`)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (collect consecutive plain lines)
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !lines[i].trim().startsWith('```') &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith('>') &&
      !/^[-*+]\s+/.test(lines[i].trim()) &&
      !/^\d+[.)]\s+/.test(lines[i].trim()) &&
      !(lines[i].trim().includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    const key = `b-${bKey++}`;
    blocks.push(
      <p key={key} className="leading-relaxed">
        {paraLines.map((pl, pi) => (
          <React.Fragment key={pi}>
            {pi > 0 && <br />}
            {renderInline(pl, `${key}-p-${pi}`)}
          </React.Fragment>
        ))}
      </p>,
    );
  }

  return <div className="space-y-2 break-words min-w-0 max-w-full">{blocks}</div>;
};
