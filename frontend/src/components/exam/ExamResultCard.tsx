import React, { useState } from 'react';
import {
  ArrowDownRight,
  ArrowUpRight,
  Award,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  Minus,
  XCircle,
} from 'lucide-react';
import type { ExamResult } from './types';
import { renderInlineMarkdown } from '../MarkdownContent';

function formatAnswerValue(val: any): string {
  if (val === null || val === undefined || val === '') return '(no answer)';
  if (typeof val === 'boolean') return val ? 'True' : 'False';
  if (Array.isArray(val)) return val.filter((x) => x !== null && x !== undefined && String(x).trim() !== '').join(', ') || '(no answer)';
  if (typeof val === 'object') {
    const entries = Object.entries(val);
    if (entries.length === 0) return '(no answer)';
    return entries.map(([k, v]) => `${k} → ${v}`).join(' · ');
  }
  return String(val);
}

export const ExamResultCard: React.FC<{ result: ExamResult }> = ({ result }) => {
  const [expandedAll, setExpandedAll] = useState(false);
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  const toggleItem = (key: string) => {
    setExpandedIds((prev) => ({ ...prev, [key]: !(expandedAll ? prev[key] !== false : Boolean(prev[key])) }));
  };

  const isItemOpen = (key: string) => {
    if (key in expandedIds) return expandedIds[key];
    return expandedAll;
  };

  const verdictMeta =
    result.verdict === 'placed'
      ? {
          label: `Placed at ${result.new_stage_id}`,
          cls: 'bg-[#FFF4ED] border-[#FCCCA9] text-[#C85F28]',
          Icon: Award,
        }
      : result.verdict === 'step_passed'
        ? {
            label: `Step ${result.step_index ?? ''} Passed`,
            cls: 'bg-[#EAF6EF] border-[#BFE3CE] text-[#1F5E3A]',
            Icon: CheckCircle2,
          }
        : result.verdict === 'step_failed'
          ? {
              label: `Keep Practicing Step ${result.step_index ?? ''}`,
              cls: 'bg-[#FFF4ED] border-[#FCCCA9] text-[#C85F28]',
              Icon: Minus,
            }
          : result.verdict === 'practice_passed'
            ? {
                label: 'Practice Passed',
                cls: 'bg-[#EAF6EF] border-[#BFE3CE] text-[#1F5E3A]',
                Icon: CheckCircle2,
              }
            : result.verdict === 'practice_failed'
              ? {
                  label: 'Keep Practicing',
                  cls: 'bg-[#FFF4ED] border-[#FCCCA9] text-[#C85F28]',
                  Icon: Minus,
                }
              : result.verdict === 'promote'
            ? {
                label: `Promoted: ${result.previous_stage_id} → ${result.new_stage_id}`,
                cls: 'bg-[#EAF6EF] border-[#BFE3CE] text-[#1F5E3A]',
                Icon: ArrowUpRight,
              }
            : result.verdict === 'demote'
              ? {
                  label: `Decreased: ${result.previous_stage_id} → ${result.new_stage_id}`,
                  cls: 'bg-[#FDECEC] border-[#F5C2C2] text-[#B83232]',
                  Icon: ArrowDownRight,
                }
              : {
                  label: `Stayed at ${result.new_stage_id}`,
                  cls: 'bg-[#FFF4ED] border-[#FCCCA9] text-[#C85F28]',
                  Icon: Minus,
                };

  const VerdictIcon = verdictMeta.Icon;

  return (
    <div className="rounded-3xl border border-[#EAE4DA] bg-white p-4 space-y-3 shadow-card">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <span className="w-7 h-7 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
            <Award className="w-4 h-4" />
          </span>
          <span className="text-xs sm:text-sm font-bold text-[#1E1D1B] truncate">
            {result.exam_title || 'Exam Result'}
          </span>
        </div>
        <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full border text-[11px] font-semibold shrink-0 ${verdictMeta.cls}`}>
          <VerdictIcon className="w-3.5 h-3.5" />
          {verdictMeta.label}
        </span>
      </div>

      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-extrabold tracking-tight text-[#1E1D1B]">{result.score}</span>
          <span className="text-xs text-[#7A746B] font-medium">
            {result.verdict === 'placed'
              ? '/ 100 (placement)'
              : result.type === 'practice_quiz'
                ? `/ 100 (practice pass: ${result.pass_score}%)`
                : `/ 100 (pass: ${result.pass_score}%)`}
          </span>
        </div>

        {result.question_breakdown && result.question_breakdown.length > 0 && (
          <button
            type="button"
            onClick={() => {
              const next = !expandedAll;
              setExpandedAll(next);
              setExpandedIds({});
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] text-[11px] font-semibold text-[#5C5852] hover:text-[#D4622A] transition-colors"
          >
            <Eye className="w-3.5 h-3.5" />
            {expandedAll ? 'Collapse Details' : 'Review All Questions'}
          </button>
        )}
      </div>

      {result.feedback_summary && <p className="text-xs text-[#5C5852] leading-relaxed">{result.feedback_summary}</p>}

      {result.question_breakdown && result.question_breakdown.length > 0 && (
        <div className="space-y-1.5 pt-1">
          {result.question_breakdown.map((item, i) => {
            const key = String(item.id || i);
            const open = isItemOpen(key);
            const hasUserAns = item.user_answer !== undefined && item.user_answer !== null && item.user_answer !== '';
            const hasExpAns =
              item.expected_answer !== undefined && item.expected_answer !== null && item.expected_answer !== '';

            return (
              <div
                key={key}
                className="rounded-2xl border border-[#EFECE4] bg-[#F7F5F0] overflow-hidden transition-colors"
              >
                <button
                  type="button"
                  onClick={() => toggleItem(key)}
                  className="w-full text-left p-2.5 text-xs flex items-start gap-2 hover:bg-[#F2EFE8]/70 transition-colors"
                >
                  {item.correct ? (
                    <CheckCircle2 className="w-4 h-4 text-[#2E8B57] shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="w-4 h-4 text-[#D64545] shrink-0 mt-0.5" />
                  )}
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-start justify-between gap-2">
                      <span className={`text-[#1E1D1B] font-semibold leading-snug ${open ? 'break-words' : 'line-clamp-2'}`}>
                        <span className="text-[#8E8980] mr-1">Q{i + 1}.</span>
                        {renderInlineMarkdown(item.prompt, `er-p-${key}`)}
                      </span>
                      <div className="flex items-center gap-1 shrink-0 mt-0.5">
                        <span className="font-mono text-[10px] text-[#7A746B]">
                          {item.earned_points}/{item.max_points}
                        </span>
                        {open ? (
                          <ChevronUp className="w-3.5 h-3.5 text-[#8E8980]" />
                        ) : (
                          <ChevronDown className="w-3.5 h-3.5 text-[#8E8980]" />
                        )}
                      </div>
                    </div>
                    {!open && item.note && (
                      <div className="text-[11px] text-[#6E6A63] line-clamp-2">
                        {renderInlineMarkdown(item.note, `er-n-${key}`)}
                      </div>
                    )}
                  </div>
                </button>

                {open && (
                  <div className="px-3 pb-3 pt-1.5 border-t border-[#EAE4DA]/70 bg-white/70 space-y-1.5 text-[11px]">
                    {hasUserAns && (
                      <div className="flex flex-wrap gap-1">
                        <span className="font-semibold text-[#7A746B]">Your answer:</span>
                        <span className="text-[#1E1D1B] break-words">{formatAnswerValue(item.user_answer)}</span>
                      </div>
                    )}
                    {hasExpAns && (
                      <div className="flex flex-wrap gap-1">
                        <span className="font-semibold text-[#236B42]">Expected:</span>
                        <span className="text-[#1F5E3A] font-medium break-words">
                          {formatAnswerValue(item.expected_answer)}
                        </span>
                      </div>
                    )}
                    {item.note && (
                      <div className="text-[#5C5852] leading-relaxed pt-0.5">
                        {renderInlineMarkdown(item.note, `er-nf-${key}`)}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
