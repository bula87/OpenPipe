import React, { useMemo, useState } from 'react';
import {
  Check,
  CheckSquare,
  CircleDot,
  ClipboardCheck,
  Link2,
  Maximize2,
  Minimize2,
  RotateCcw,
  Send,
  Square,
  X,
} from 'lucide-react';
import {
  buildExamSubmissionMessage,
  isQuestionAnswered,
  type ExamAnswers,
  type ExamPayload,
  type ExamQuestion,
} from './types';
import { renderInlineMarkdown } from '../MarkdownContent';

interface ExamRunnerProps {
  exam: ExamPayload;
  disabled?: boolean;
  initialFullscreen?: boolean;
  onSubmit: (submissionMessage: string, answers: ExamAnswers) => void;
  onCancel?: () => void;
  onCloseFullscreen?: () => void;
}

const PAIR_COLORS = [
  'bg-[#FFF4ED] border-[#F7945E] text-[#9C4417]',
  'bg-[#EAF6EF] border-[#4CA976] text-[#1F5E3A]',
  'bg-[#EEF2FF] border-[#7C8CF8] text-[#3543A8]',
  'bg-[#FDF2F8] border-[#EC75B0] text-[#9D2C64]',
  'bg-[#ECFEFF] border-[#38BDF8] text-[#0E5E82]',
  'bg-[#F5F3FF] border-[#A78BFA] text-[#5B21B6]',
];

export const ExamRunner: React.FC<ExamRunnerProps> = ({
  exam,
  disabled = false,
  initialFullscreen = false,
  onSubmit,
  onCancel,
  onCloseFullscreen,
}) => {
  const [answers, setAnswers] = useState<ExamAnswers>({});
  const [fullscreen, setFullscreen] = useState(initialFullscreen);

  const answeredCount = useMemo(
    () => exam.questions.filter((q) => isQuestionAnswered(q, answers[q.id])).length,
    [exam.questions, answers],
  );
  const totalCount = exam.questions.length;

  const setAnswer = (qid: string, val: any) => {
    setAnswers((prev) => ({ ...prev, [qid]: val }));
  };

  const handleSubmit = () => {
    if (disabled) return;
    if (fullscreen) {
      setFullscreen(false);
      onCloseFullscreen?.();
    }
    onSubmit(buildExamSubmissionMessage(exam, answers), answers);
  };

  const toggleFullscreen = () => {
    const next = !fullscreen;
    setFullscreen(next);
    if (!next) onCloseFullscreen?.();
  };

  const wrapperCls = fullscreen
    ? 'fixed inset-0 z-50 flex flex-col bg-[#F7F5F0] text-[#1E1D1B] safe-pb'
    : 'rounded-3xl border border-[#EAE4DA] bg-[#FCFBF8] text-[#1E1D1B] shadow-soft overflow-hidden flex flex-col';

  return (
    <div className={wrapperCls}>
      {/* Header */}
      <div className="px-4 py-3.5 bg-white border-b border-[#EAE4DA] flex items-start justify-between gap-3 shrink-0">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="w-7 h-7 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
              <ClipboardCheck className="w-4 h-4" />
            </span>
            <h3 className="text-sm font-bold text-[#1E1D1B] truncate">{exam.title}</h3>
          </div>
          {exam.instructions && <p className="text-xs text-[#6E6A63] mt-1">{exam.instructions}</p>}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={toggleFullscreen}
            title={fullscreen ? 'Exit full screen' : 'Full-screen quiz mode'}
            className="p-2 rounded-full border border-[#EAE4DA] bg-[#F7F5F0] text-[#5C5852] hover:text-[#1E1D1B]"
          >
            {fullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>
          {onCancel && (
            <button
              type="button"
              onClick={() => {
                if (fullscreen) {
                  setFullscreen(false);
                  onCloseFullscreen?.();
                }
                onCancel();
              }}
              disabled={disabled}
              title="Cancel exam"
              className="p-2 rounded-full border border-[#EAE4DA] bg-[#F7F5F0] text-[#5C5852] hover:text-[#D64545]"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Dribbble-style Segmented Pill Progress Bar */}
      <div className="px-4 py-2.5 bg-[#F7F5F0] border-b border-[#EAE4DA] flex items-center gap-3 shrink-0">
        <div className="flex-1 flex items-center gap-1.5">
          {exam.questions.map((q, qIdx) => {
            const done = isQuestionAnswered(q, answers[q.id]);
            return (
              <div
                key={`${q.id}-${qIdx}`}
                className={`h-2.5 flex-1 rounded-full transition-colors duration-200 ${
                  done ? 'bg-[#F7945E]' : 'bg-[#E6E0D6]'
                }`}
              />
            );
          })}
        </div>
        <span className="text-[11px] font-bold text-[#6E6A63] shrink-0">
          {answeredCount}/{totalCount}
        </span>
      </div>

      {/* Questions */}
      <div className={`p-3.5 sm:p-4 space-y-4 ${fullscreen ? 'flex-1 overflow-y-auto' : ''}`}>
        {exam.questions.map((q, idx) => (
          <div key={q.id} className="rounded-2xl border border-[#EAE4DA] bg-white p-4 space-y-3 shadow-card">
            <div className="flex items-start justify-between gap-2">
              <div className="text-xs sm:text-sm font-bold text-[#1E1D1B] leading-snug">
                <span className="inline-flex items-center justify-center w-6 h-6 rounded-full bg-[#FFF4ED] text-[#E57A42] text-xs font-bold mr-2">
                  {idx + 1}
                </span>
                {renderInlineMarkdown(q.prompt, `eq-${q.id}`)}
              </div>
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#F7F5F0] border border-[#EAE4DA] text-[#7A746B] shrink-0">
                {q.points} pts
              </span>
            </div>

            {q.type === 'single_choice' && (
              <SingleChoiceWidget q={q} value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'multiple_choice' && (
              <MultipleChoiceWidget q={q} value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'fill_blank' && (
              <FillBlankWidget q={q} value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'matching' && (
              <MatchingWidget q={q} value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'word_order' && (
              <WordOrderWidget q={q} value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'true_false' && (
              <TrueFalseWidget value={answers[q.id]} onChange={(v) => setAnswer(q.id, v)} disabled={disabled} />
            )}
            {q.type === 'short_answer' && (
              <textarea
                rows={3}
                disabled={disabled}
                value={answers[q.id] || ''}
                onChange={(e) => setAnswer(q.id, e.target.value)}
                placeholder={q.placeholder || 'Type your answer here...'}
                className="w-full rounded-2xl border border-[#EAE4DA] bg-[#FCFBF8] px-3.5 py-2.5 text-xs sm:text-sm text-[#1E1D1B] placeholder:text-[#9A948A] focus:border-[#F7945E] focus:outline-none"
              />
            )}
          </div>
        ))}
      </div>

      {/* Footer */}
      <div className="px-4 py-3 border-t border-[#EAE4DA] bg-white flex items-center justify-between gap-3 shrink-0">
        <button
          type="button"
          onClick={() => setAnswers({})}
          disabled={disabled}
          className="flex items-center gap-1.5 px-3 py-2 rounded-full text-xs font-semibold text-[#7A746B] hover:text-[#1E1D1B] hover:bg-[#F7F5F0]"
        >
          <RotateCcw className="w-3.5 h-3.5" /> Clear
        </button>
        <button
          type="button"
          onClick={handleSubmit}
          disabled={disabled || answeredCount === 0}
          className="px-5 py-2.5 min-h-[44px] rounded-full bg-[#21201E] hover:bg-[#353330] disabled:opacity-40 text-white text-xs sm:text-sm font-bold flex items-center gap-2 shadow-soft transition-colors"
        >
          <Send className="w-3.5 h-3.5 text-[#F7945E]" /> Submit Exam ({answeredCount}/{totalCount})
        </button>
      </div>
    </div>
  );
};

/* ---------------- 1. Single Choice (Radio) ---------------- */
const SingleChoiceWidget: React.FC<{
  q: ExamQuestion;
  value: string | undefined;
  onChange: (v: string) => void;
  disabled: boolean;
}> = ({ q, value, onChange, disabled }) => (
  <div className="space-y-2">
    {(q.options || []).map((opt) => {
      const selected = value === opt.id;
      return (
        <button
          key={opt.id}
          type="button"
          disabled={disabled}
          onClick={() => onChange(opt.id)}
          className={`w-full min-h-[44px] text-left px-3.5 py-2.5 rounded-2xl border text-xs sm:text-sm flex items-center gap-2.5 transition-all ${
            selected
              ? 'border-[#F7945E] bg-[#FFF4ED] text-[#1E1D1B] font-semibold shadow-card'
              : 'border-[#EAE4DA] bg-[#FCFBF8] text-[#4F4B45] hover:border-[#DCD4C8]'
          }`}
        >
          <CircleDot className={`w-4 h-4 shrink-0 ${selected ? 'text-[#E57A42]' : 'text-[#CFC8BC]'}`} />
          <span className="font-mono text-[11px] uppercase text-[#8E8980]">{opt.id}.</span>
          <span>{opt.label}</span>
        </button>
      );
    })}
  </div>
);

/* ---------------- 2. Multiple Choice (Checkboxes) ---------------- */
const MultipleChoiceWidget: React.FC<{
  q: ExamQuestion;
  value: string[] | undefined;
  onChange: (v: string[]) => void;
  disabled: boolean;
}> = ({ q, value = [], onChange, disabled }) => {
  const toggle = (oid: string) => {
    const next = value.includes(oid) ? value.filter((x) => x !== oid) : [...value, oid];
    onChange(next);
  };
  return (
    <div className="space-y-2">
      <div className="text-[11px] text-[#7A746B] font-medium">Select all that apply:</div>
      {(q.options || []).map((opt) => {
        const checked = value.includes(opt.id);
        return (
          <button
            key={opt.id}
            type="button"
            disabled={disabled}
            onClick={() => toggle(opt.id)}
            className={`w-full min-h-[44px] text-left px-3.5 py-2.5 rounded-2xl border text-xs sm:text-sm flex items-center gap-2.5 transition-all ${
              checked
                ? 'border-[#F7945E] bg-[#FFF4ED] text-[#1E1D1B] font-semibold shadow-card'
                : 'border-[#EAE4DA] bg-[#FCFBF8] text-[#4F4B45] hover:border-[#DCD4C8]'
            }`}
          >
            {checked ? (
              <CheckSquare className="w-4 h-4 text-[#E57A42] shrink-0" />
            ) : (
              <Square className="w-4 h-4 text-[#CFC8BC] shrink-0" />
            )}
            <span className="font-mono text-[11px] uppercase text-[#8E8980]">{opt.id}.</span>
            <span>{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
};

/* ---------------- 3. Fill Missing Word(s) + Word Bank ---------------- */
const FillBlankWidget: React.FC<{
  q: ExamQuestion;
  value: string[] | undefined;
  onChange: (v: string[]) => void;
  disabled: boolean;
}> = ({ q, value, onChange, disabled }) => {
  const template = q.sentence_template || q.prompt;
  const parts = template.split(/_{3,}/);
  const blanksCount = Math.max(1, parts.length - 1);
  const blanks = Array.from({ length: blanksCount }, (_, i) => (Array.isArray(value) ? value[i] || '' : ''));
  const [activeBlank, setActiveBlank] = useState(0);

  const setBlank = (index: number, word: string) => {
    const next = [...blanks];
    next[index] = word;
    onChange(next);
  };

  const applyWordChip = (word: string) => {
    const emptyIdx = blanks.findIndex((b) => !b.trim());
    const target = blanks[activeBlank]?.trim() === '' ? activeBlank : emptyIdx >= 0 ? emptyIdx : activeBlank;
    setBlank(target, word);
    setActiveBlank(Math.min(blanksCount - 1, target + 1));
  };

  return (
    <div className="space-y-3">
      <div className="p-3.5 rounded-2xl bg-[#F7F5F0] border border-[#EAE4DA] text-xs sm:text-sm text-[#1E1D1B] leading-loose flex flex-wrap items-center gap-1.5">
        {parts.map((part, idx) => (
          <React.Fragment key={idx}>
            {part && <span>{part}</span>}
            {idx < blanksCount && (
              <input
                type="text"
                disabled={disabled}
                value={blanks[idx]}
                onFocus={() => setActiveBlank(idx)}
                onChange={(e) => setBlank(idx, e.target.value)}
                placeholder={`blank ${idx + 1}`}
                className={`w-28 sm:w-32 px-2.5 py-1 rounded-xl border text-xs sm:text-sm font-bold text-center bg-white text-[#C85F28] focus:outline-none ${
                  activeBlank === idx ? 'border-[#F7945E] ring-2 ring-[#F7945E]/25' : 'border-[#DCD4C8]'
                }`}
              />
            )}
          </React.Fragment>
        ))}
      </div>

      {q.word_bank && q.word_bank.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-[11px] text-[#7A746B] font-medium">Tap a word to fill blank:</div>
          <div className="flex flex-wrap gap-1.5">
            {q.word_bank.map((word, wi) => (
              <button
                key={`${word}-${wi}`}
                type="button"
                disabled={disabled}
                onClick={() => applyWordChip(word)}
                className="px-3 py-1.5 rounded-full border border-[#FCCCA9] bg-[#FFF4ED] hover:bg-[#FFE6D5] text-xs text-[#9C4417] font-semibold"
              >
                {word}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

/* ---------------- 4. Matching (Movable / Connectable Boxes) ---------------- */
const MatchingWidget: React.FC<{
  q: ExamQuestion;
  value: Record<string, string> | undefined;
  onChange: (v: Record<string, string>) => void;
  disabled: boolean;
}> = ({ q, value = {}, onChange, disabled }) => {
  const left = q.left_items || [];
  const right = q.right_items || [];
  const [selectedLeft, setSelectedLeft] = useState<string | null>(null);
  const [draggedLeft, setDraggedLeft] = useState<string | null>(null);

  const pairIndexByLeft: Record<string, number> = {};
  const pairIndexByRight: Record<string, number> = {};
  left.forEach((l, i) => {
    const rid = value[l.id];
    if (rid) {
      pairIndexByLeft[l.id] = i;
      pairIndexByRight[rid] = i;
    }
  });

  const connect = (lid: string, rid: string) => {
    const next: Record<string, string> = {};
    for (const [k, v] of Object.entries(value)) {
      if (v !== rid && k !== lid) next[k] = v;
    }
    next[lid] = rid;
    onChange(next);
    setSelectedLeft(null);
  };

  const unpairLeft = (lid: string) => {
    const next = { ...value };
    delete next[lid];
    onChange(next);
  };

  return (
    <div className="space-y-2.5">
      <div className="text-[11px] text-[#7A746B] flex items-center gap-1.5">
        <Link2 className="w-3.5 h-3.5 text-[#E57A42] shrink-0" />
        <span>
          {selectedLeft
            ? 'Now tap the matching box on the right (or tap the selected box again to cancel).'
            : 'Tap a box on the left, then tap its match on the right (or drag & drop).'}
        </span>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <div className="space-y-2">
          {left.map((item, idx) => {
            const pIdx = pairIndexByLeft[item.id];
            const isSelected = selectedLeft === item.id;
            const cls =
              pIdx !== undefined
                ? PAIR_COLORS[pIdx % PAIR_COLORS.length]
                : isSelected
                  ? 'border-[#F7945E] bg-[#FFF4ED] text-[#1E1D1B] ring-2 ring-[#F7945E]/30 font-semibold'
                  : 'border-[#EAE4DA] bg-[#FCFBF8] text-[#1E1D1B] hover:border-[#DCD4C8]';
            return (
              <div
                key={item.id}
                draggable={!disabled}
                onDragStart={() => setDraggedLeft(item.id)}
                onDragEnd={() => setDraggedLeft(null)}
                onClick={() => {
                  if (disabled) return;
                  if (pIdx !== undefined) unpairLeft(item.id);
                  else setSelectedLeft(isSelected ? null : item.id);
                }}
                className={`min-h-[44px] px-3.5 py-2.5 rounded-2xl border text-xs sm:text-sm cursor-grab active:cursor-grabbing flex items-center justify-between gap-2 transition-all select-none ${cls}`}
              >
                <span>{item.label}</span>
                {pIdx !== undefined ? (
                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-white/80">#{idx + 1} ×</span>
                ) : (
                  <span className="text-[10px] font-mono text-[#9A948A]">#{idx + 1}</span>
                )}
              </div>
            );
          })}
        </div>

        <div className="space-y-2">
          {right.map((item) => {
            const pIdx = pairIndexByRight[item.id];
            const cls =
              pIdx !== undefined
                ? PAIR_COLORS[pIdx % PAIR_COLORS.length]
                : selectedLeft || draggedLeft
                  ? 'border-dashed border-[#F7945E] bg-[#FFFBF8] text-[#1E1D1B] hover:bg-[#FFF4ED]'
                  : 'border-[#EAE4DA] bg-[#FCFBF8] text-[#1E1D1B] hover:border-[#DCD4C8]';
            return (
              <div
                key={item.id}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (!disabled && draggedLeft) {
                    connect(draggedLeft, item.id);
                    setDraggedLeft(null);
                  }
                }}
                onClick={() => {
                  if (!disabled && selectedLeft) connect(selectedLeft, item.id);
                }}
                className={`min-h-[44px] px-3.5 py-2.5 rounded-2xl border text-xs sm:text-sm cursor-pointer flex items-center justify-between gap-2 transition-all select-none ${cls}`}
              >
                <span>{item.label}</span>
                {pIdx !== undefined && (
                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-white/80">#{pIdx + 1}</span>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

/* ---------------- 5. Word / Step Order (Duolingo Tiles) ---------------- */
const WordOrderWidget: React.FC<{
  q: ExamQuestion;
  value: string[] | undefined;
  onChange: (v: string[]) => void;
  disabled: boolean;
}> = ({ q, value = [], onChange, disabled }) => {
  const allTiles = q.tiles || [];
  const remaining: { tile: string; idx: number }[] = [];
  const usedCounts: Record<string, number> = {};
  for (const w of value) usedCounts[w] = (usedCounts[w] || 0) + 1;
  allTiles.forEach((tile, idx) => {
    if (usedCounts[tile] && usedCounts[tile] > 0) {
      usedCounts[tile] -= 1;
    } else {
      remaining.push({ tile, idx });
    }
  });

  const addTile = (word: string) => onChange([...value, word]);
  const removeAt = (pos: number) => onChange(value.filter((_, i) => i !== pos));

  return (
    <div className="space-y-3">
      <div className="min-h-[50px] p-2.5 rounded-2xl border border-dashed border-[#F7945E]/70 bg-[#FFFBF8] flex flex-wrap gap-1.5 items-center">
        {value.length === 0 && (
          <span className="text-xs text-[#9A948A]">Tap tiles below in the correct order…</span>
        )}
        {value.map((w, i) => (
          <button
            key={`${w}-${i}`}
            type="button"
            disabled={disabled}
            onClick={() => removeAt(i)}
            className="px-3 py-1.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold shadow-card flex items-center gap-1"
          >
            <span>{w}</span>
            <X className="w-3 h-3 text-[#F7945E]" />
          </button>
        ))}
      </div>

      <div className="flex flex-wrap gap-1.5">
        {remaining.map(({ tile, idx }) => (
          <button
            key={`${tile}-${idx}`}
            type="button"
            disabled={disabled}
            onClick={() => addTile(tile)}
            className="px-3 py-2 rounded-full border border-[#EAE4DA] bg-[#F7F5F0] hover:border-[#F7945E] hover:bg-[#FFF4ED] text-xs text-[#1E1D1B] font-semibold"
          >
            {tile}
          </button>
        ))}
      </div>
    </div>
  );
};

/* ---------------- 6. True / False ---------------- */
const TrueFalseWidget: React.FC<{
  value: boolean | undefined;
  onChange: (v: boolean) => void;
  disabled: boolean;
}> = ({ value, onChange, disabled }) => (
  <div className="grid grid-cols-2 gap-2.5">
    {[
      { label: 'True', val: true },
      { label: 'False', val: false },
    ].map((opt) => {
      const active = value === opt.val;
      return (
        <button
          key={opt.label}
          type="button"
          disabled={disabled}
          onClick={() => onChange(opt.val)}
          className={`min-h-[44px] py-2.5 rounded-2xl border text-xs sm:text-sm font-bold flex items-center justify-center gap-1.5 transition-all ${
            active
              ? 'border-[#F7945E] bg-[#FFF4ED] text-[#1E1D1B] shadow-card'
              : 'border-[#EAE4DA] bg-[#FCFBF8] text-[#5C5852] hover:border-[#DCD4C8]'
          }`}
        >
          {active && <Check className="w-4 h-4 text-[#E57A42]" />}
          {opt.label}
        </button>
      );
    })}
  </div>
);
