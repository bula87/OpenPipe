import React, { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api/client';
import { FieldWrapper } from './FieldWrapper';

interface StageDraft {
  id: string;
  label: string;
  order?: number;
  description?: string;
  criteria?: string;
  milestones?: string[];
  behavior_instructions?: string;
  advancement_mode?: string;
  min_turns?: number;
  min_minutes?: number;
  pass_threshold?: number;
  test_instructions?: string;
}

const QUESTION_TYPE_OPTIONS: { id: string; label: string; hint: string }[] = [
  { id: 'single_choice', label: 'Radio (Single)', hint: 'Pick 1 option' },
  { id: 'multiple_choice', label: 'Checkboxes (Multi)', hint: 'Select all that apply' },
  { id: 'fill_blank', label: 'Fill Missing Word', hint: 'Blanks + word bank' },
  { id: 'matching', label: 'Match Pairs', hint: 'Movable/connectable boxes' },
  { id: 'word_order', label: 'Word / Step Order', hint: 'Duolingo tile builder' },
  { id: 'true_false', label: 'True / False', hint: 'Binary toggle cards' },
  { id: 'short_answer', label: 'Open Answer', hint: 'Free text + AI rubric' },
];

export const QuestionTypesField: React.FC<{
  title: string;
  description?: string;
  value: string[];
  onChange: (next: string[]) => void;
}> = ({ title, description, value, onChange }) => {
  const toggle = (id: string) => {
    const exists = value.includes(id);
    if (exists && value.length <= 1) return; // keep at least 1 enabled
    onChange(exists ? value.filter((x) => x !== id) : [...value, id]);
  };

  return (
    <FieldWrapper title={title} description={description}>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
        {QUESTION_TYPE_OPTIONS.map((opt) => {
          const active = value.includes(opt.id);
          return (
            <button
              key={opt.id}
              type="button"
              onClick={() => toggle(opt.id)}
              className={`text-left px-2.5 py-2 rounded-lg border transition-colors ${
                active
                  ? 'border-indigo-500/70 bg-indigo-600/20 text-indigo-100'
                  : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700'
              }`}
            >
              <div className="text-xs font-medium">{opt.label}</div>
              <div className="text-[10px] opacity-75">{opt.hint}</div>
            </button>
          );
        })}
      </div>
    </FieldWrapper>
  );
};

export const ProgressionStagesField: React.FC<{
  title: string;
  description?: string;
  value: string;
  onChange: (v: string) => void;
  onApplyPreset: (preset: any) => void;
}> = ({ title, description, value, onChange, onApplyPreset }) => {
  const [mode, setMode] = useState<'visual' | 'json'>('visual');
  const [presets, setPresets] = useState<any[]>([]);
  const [expandedIdx, setExpandedIdx] = useState<number | null>(0);

  useEffect(() => {
    api
      .get<{ presets: any[] }>('/api/v1/progression/presets')
      .then((res) => setPresets(res.data.presets || []))
      .catch(() => {});
  }, []);

  let stages: StageDraft[] = [];
  let parseError = false;
  try {
    const parsed = JSON.parse(value || '[]');
    if (Array.isArray(parsed)) stages = parsed;
    else parseError = true;
  } catch {
    parseError = true;
  }

  const commitStages = (next: StageDraft[]) => {
    onChange(JSON.stringify(next, null, 2));
  };

  const updateStage = (idx: number, patch: Partial<StageDraft>) => {
    const next = stages.map((s, i) => (i === idx ? { ...s, ...patch } : s));
    commitStages(next);
  };

  const moveStage = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= stages.length) return;
    const next = [...stages];
    [next[idx], next[target]] = [next[target], next[idx]];
    commitStages(next);
    setExpandedIdx(target);
  };

  const addStage = () => {
    const n = stages.length + 1;
    const next = [
      ...stages,
      {
        id: `stage_${n}`,
        label: `Stage ${n}`,
        advancement_mode: 'inherit',
        min_turns: 3,
        min_minutes: 0,
        milestones: [],
        criteria: '',
        behavior_instructions: '',
        test_instructions: '',
      },
    ];
    commitStages(next);
    setExpandedIdx(next.length - 1);
  };

  const removeStage = (idx: number) => {
    if (stages.length <= 1) return;
    commitStages(stages.filter((_, i) => i !== idx));
    setExpandedIdx(null);
  };

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <label className="text-xs font-medium text-slate-200">{title}</label>
        <div className="flex items-center gap-1 bg-slate-900 border border-slate-800 rounded-md p-0.5 text-[10px]">
          <button
            type="button"
            onClick={() => setMode('visual')}
            className={`px-2 py-0.5 rounded ${mode === 'visual' ? 'bg-indigo-600 text-white' : 'text-slate-400'}`}
          >
            Visual
          </button>
          <button
            type="button"
            onClick={() => setMode('json')}
            className={`px-2 py-0.5 rounded ${mode === 'json' ? 'bg-indigo-600 text-white' : 'text-slate-400'}`}
          >
            JSON
          </button>
        </div>
      </div>

      {presets.length > 0 && (
        <select
          defaultValue=""
          onChange={(e) => {
            const found = presets.find((p) => p.id === e.target.value);
            if (found) onApplyPreset(found);
            e.target.value = '';
          }}
          className="w-full rounded-lg border border-amber-500/40 bg-slate-900 px-2.5 py-1.5 text-xs text-amber-200"
        >
          <option value="">Load domain preset (Spanish DELE, Generic Language, Physics/STEM, Text RPG, Partner, Sales, Support)…</option>
          {presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      )}

      {mode === 'json' || parseError ? (
        <textarea
          rows={10}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-[11px] font-mono text-slate-100 focus:border-indigo-500 focus:outline-none"
        />
      ) : (
        <div className="space-y-2">
          {stages.map((st, idx) => {
            const isOpen = expandedIdx === idx;
            return (
              <div key={`${st.id}-${idx}`} className="rounded-lg border border-slate-800 bg-slate-900/90 overflow-hidden">
                <div
                  onClick={() => setExpandedIdx(isOpen ? null : idx)}
                  className="px-2.5 py-2 flex items-center justify-between gap-2 cursor-pointer hover:bg-slate-800/50"
                >
                  <div className="flex items-center gap-1.5 min-w-0">
                    {isOpen ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 shrink-0">
                      {st.id}
                    </span>
                    <span className="text-xs font-medium text-slate-200 truncate">{st.label}</span>
                  </div>
                  <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                    <button type="button" onClick={() => moveStage(idx, -1)} className="p-1 text-slate-500 hover:text-slate-200">
                      <ArrowUp className="w-3 h-3" />
                    </button>
                    <button type="button" onClick={() => moveStage(idx, 1)} className="p-1 text-slate-500 hover:text-slate-200">
                      <ArrowDown className="w-3 h-3" />
                    </button>
                    <button type="button" onClick={() => removeStage(idx)} className="p-1 text-slate-500 hover:text-rose-400">
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                </div>

                {isOpen && (
                  <div className="px-2.5 pb-3 pt-1.5 border-t border-slate-800 space-y-2.5 text-xs">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] text-slate-400">Stage ID</label>
                        <input
                          value={st.id}
                          onChange={(e) => updateStage(idx, { id: e.target.value })}
                          className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs font-mono text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-slate-400">Display Label</label>
                        <input
                          value={st.label}
                          onChange={(e) => updateStage(idx, { label: e.target.value })}
                          className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="text-[10px] text-slate-400">Gate Override</label>
                        <select
                          value={st.advancement_mode || 'inherit'}
                          onChange={(e) => updateStage(idx, { advancement_mode: e.target.value })}
                          className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100"
                        >
                          <option value="inherit">Inherit</option>
                          <option value="test_gated">Exam Gated</option>
                          <option value="ai_evaluation">AI Direct</option>
                        </select>
                      </div>
                      <div>
                        <label className="text-[10px] text-slate-400">Min Turns</label>
                        <input
                          type="number"
                          min={0}
                          value={st.min_turns ?? 0}
                          onChange={(e) => updateStage(idx, { min_turns: parseInt(e.target.value, 10) || 0 })}
                          className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-slate-400">Min Mins</label>
                        <input
                          type="number"
                          min={0}
                          value={st.min_minutes ?? 0}
                          onChange={(e) => updateStage(idx, { min_minutes: parseInt(e.target.value, 10) || 0 })}
                          className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="text-[10px] text-slate-400">Milestones (one per line)</label>
                      <textarea
                        rows={3}
                        value={(st.milestones || []).join('\n')}
                        onChange={(e) =>
                          updateStage(idx, {
                            milestones: e.target.value
                              .split('\n')
                              .map((x) => x.trim())
                              .filter(Boolean),
                          })
                        }
                        className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                      />
                    </div>

                    <div>
                      <label className="text-[10px] text-slate-400">Written Advancement Criteria / Rules</label>
                      <textarea
                        rows={2}
                        value={st.criteria || ''}
                        onChange={(e) => updateStage(idx, { criteria: e.target.value })}
                        className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                      />
                    </div>

                    <div>
                      <label className="text-[10px] text-slate-400">Assistant Behavior Guide at This Stage</label>
                      <textarea
                        rows={2}
                        value={st.behavior_instructions || ''}
                        onChange={(e) => updateStage(idx, { behavior_instructions: e.target.value })}
                        className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                      />
                    </div>

                    <div>
                      <label className="text-[10px] text-slate-400">Exam / Test Focus Instructions (optional)</label>
                      <textarea
                        rows={2}
                        value={st.test_instructions || ''}
                        onChange={(e) => updateStage(idx, { test_instructions: e.target.value })}
                        className="w-full mt-0.5 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                      />
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          <button
            type="button"
            onClick={addStage}
            className="w-full py-1.5 rounded-lg border border-dashed border-slate-700 hover:border-indigo-500 text-xs text-slate-300 hover:text-indigo-300 flex items-center justify-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" /> Add Stage
          </button>
        </div>
      )}

      {description && <p className="text-[11px] text-slate-400 leading-relaxed">{description}</p>}
    </div>
  );
};
