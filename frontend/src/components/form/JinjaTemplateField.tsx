import React, { useRef, useState } from 'react';
import { Sparkles } from 'lucide-react';
import { FieldWrapper } from './FieldWrapper';

export const JinjaTemplateField: React.FC<{
  title: string;
  description?: string;
  value: string;
  onChange: (v: string) => void;
  options: Record<string, any>;
  catalog: { namespace: string; label: string; icon: string; chips: { tag: string; hint: string }[] }[];
}> = ({ title, description, value, onChange, options, catalog }) => {
  const taRef = useRef<HTMLTextAreaElement | null>(null);
  const presets: { id: string; label: string; template: string }[] = options.presets || [];
  const [selectedPreset, setSelectedPreset] = useState('');
  const [chipsOpen, setChipsOpen] = useState(true);

  const insertTag = (tag: string) => {
    const el = taRef.current;
    if (!el) {
      onChange((value || '') + tag);
      return;
    }
    const start = el.selectionStart ?? value.length;
    const end = el.selectionEnd ?? value.length;
    const next = value.slice(0, start) + tag + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + tag.length, start + tag.length);
    });
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <label className="text-xs font-medium text-slate-200">{title}</label>
        <button
          type="button"
          onClick={() => setChipsOpen((o) => !o)}
          className="text-[11px] text-indigo-400 hover:text-indigo-300 flex items-center gap-1"
        >
          <Sparkles className="w-3 h-3" />
          {chipsOpen ? 'Hide Variables' : 'Insert Variables'}
        </button>
      </div>

      {presets.length > 0 && (
        <div className="flex gap-1.5">
          <select
            value={selectedPreset}
            onChange={(e) => setSelectedPreset(e.target.value)}
            className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">Apply a prompt preset…</option>
            {presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!selectedPreset}
            onClick={() => {
              const found = presets.find((p) => p.id === selectedPreset);
              if (found) onChange(found.template);
            }}
            className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-xs font-medium text-white"
          >
            Apply
          </button>
        </div>
      )}

      <textarea
        ref={taRef}
        rows={options.rows || 12}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-slate-100 focus:border-indigo-500 focus:outline-none"
      />

      {chipsOpen && catalog.length > 0 && (
        <div className="rounded-lg border border-slate-800 bg-slate-900/80 p-2.5 space-y-2 max-h-56 overflow-y-auto">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">
            Click a variable chip to insert at cursor
          </div>
          {catalog.map((group) => (
            <div key={group.namespace} className="space-y-1">
              <div className="text-[11px] font-medium text-slate-300 flex items-center gap-1.5">
                <span className="inline-flex w-4 h-4 rounded bg-amber-500/20 text-amber-300 items-center justify-center text-[10px] font-bold">
                  {group.icon || '•'}
                </span>
                {group.label}
              </div>
              <div className="flex flex-wrap gap-1">
                {group.chips.map((chip) => (
                  <button
                    key={chip.tag}
                    type="button"
                    title={chip.hint}
                    onClick={() => insertTag(chip.tag)}
                    className="px-2 py-0.5 rounded bg-slate-800 hover:bg-indigo-600/30 border border-slate-700 hover:border-indigo-500/50 text-[11px] font-mono text-indigo-300 transition-colors"
                  >
                    {chip.tag.length > 42 ? chip.tag.slice(0, 42) + '…' : chip.tag}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
      {description && <p className="text-[11px] text-slate-400">{description}</p>}
    </div>
  );
};

