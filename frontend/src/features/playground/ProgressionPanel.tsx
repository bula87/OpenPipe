import React from 'react';
import {
  Award,
  BookOpen,
  CheckCircle2,
  Circle,
  ClipboardCheck,
  FastForward,
  Flame,
  Maximize2,
  Play,
  RotateCcw,
  Target,
  TrendingUp,
  Trophy,
  Zap,
} from 'lucide-react';
import { ExamResultCard } from '../../components/exam/ExamResultCard';
import { getActiveExams } from '../../components/exam/types';
import type { ExamResult, ProgressionApiResponse } from '../../components/exam/types';

interface ProgressionPanelProps {
  progression: ProgressionApiResponse | null;
  sending: boolean;
  onDispatchTurn: (userText: string, displayUserText?: string) => void;
  onTriggerProposeExam: () => void;
  onOpenExamSheet?: (examId?: string) => void;
}

export function hasActiveQuiz(progression: ProgressionApiResponse | null): boolean {
  return getActiveExams(progression).length > 0;
}

/* Dribbble-inspired Segmented Coral Semicircular Arc Gauge */
const SegmentedArcGauge: React.FC<{
  percent: number;
  stageLabel: string;
  nextLabel?: string | null;
  phase?: string;
}> = ({ percent, stageLabel, nextLabel, phase }) => {
  const segments = 10;
  const clamped = Math.max(0, Math.min(100, percent));
  const filledCount = Math.round((clamped / 100) * segments);
  const cx = 120;
  const cy = 112;
  const radius = 84;

  return (
    <div className="flex flex-col items-center pt-1 pb-2">
      <div className="relative w-[240px] h-[132px]">
        <svg viewBox="0 0 240 132" className="w-full h-full overflow-visible">
          {Array.from({ length: segments }).map((_, i) => {
            const angleDeg = 180 - (i / (segments - 1)) * 180;
            const rad = (angleDeg * Math.PI) / 180;
            const x = cx + radius * Math.cos(rad);
            const y = cy - radius * Math.sin(rad);
            const rot = 90 - angleDeg;
            const isFilled = i < filledCount;
            return (
              <rect
                key={i}
                x={x - 10}
                y={y - 16}
                width={20}
                height={32}
                rx={7}
                fill={isFilled ? '#F7945E' : '#E6E0D6'}
                transform={`rotate(${rot} ${x} ${y})`}
                className="transition-colors duration-300"
              />
            );
          })}
        </svg>

        <div className="absolute inset-x-0 bottom-2 flex flex-col items-center text-center pointer-events-none">
          <Flame className="w-4 h-4 text-[#F7945E] mb-0.5" />
          <div className="text-[11px] text-[#7A746B] font-medium truncate max-w-[130px]">{stageLabel}</div>
          <div className="text-2xl font-extrabold tracking-tight text-[#1E1D1B] leading-tight">{clamped}%</div>
        </div>
      </div>
      <div className="mt-1 px-3 py-0.5 rounded-full bg-[#FFF4ED] border border-[#FADAC5] text-[11px] font-semibold text-[#C85F28] truncate max-w-full">
        {nextLabel ? `Goal: ${nextLabel}` : phase || 'Mastery'}
      </div>
    </div>
  );
};

export const ProgressionPanel: React.FC<ProgressionPanelProps> = ({
  progression,
  sending,
  onDispatchTurn,
  onTriggerProposeExam,
  onOpenExamSheet,
}) => {
  if (!progression?.enabled) {
    return (
      <div className="rounded-3xl border border-[#EAE4DA] bg-white p-5 text-xs text-[#6E6A63] shadow-card space-y-2">
        <div className="flex items-center gap-2 text-[#1E1D1B] font-bold text-sm">
          <span className="w-8 h-8 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center">
            <TrendingUp className="w-4 h-4" />
          </span>
          No Progression Node Attached
        </div>
        <p className="leading-relaxed">
          This pipeline does not include a <strong>Progression &amp; Exam Tracker</strong> node yet. Add one in the DAG
          editor (or try the <strong>Spanish Teacher</strong>, <strong>Electronics Store</strong>, or{' '}
          <strong>Technical Support</strong> templates) to see live stages, step plans, achievements, and interactive
          quizzes here.
        </p>
      </div>
    );
  }

  const st = progression.state;
  const activeExams = getActiveExams(progression);
  const quizLive = activeExams.length > 0;

  return (
    <div className="space-y-4">
      {/* Prominent Active Quiz / Exam Launcher Banner */}
      {quizLive && (
        <div className="rounded-3xl bg-[#21201E] text-white p-4 space-y-3 shadow-soft">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="text-[10px] uppercase tracking-wider font-bold text-[#F7945E] flex items-center gap-1.5">
                <ClipboardCheck className="w-3.5 h-3.5" />
                {activeExams.length > 1
                  ? `${activeExams.length} Interactive Quizzes Ready`
                  : 'Interactive Quiz Ready'}
              </div>
            </div>
            {activeExams.length > 1 && (
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-white/10 text-[#F7945E] border border-white/10 shrink-0">
                {activeExams.length} active
              </span>
            )}
          </div>
          <div className="space-y-2">
            {activeExams.map((exam) => (
              <div
                key={exam.exam_id}
                className="rounded-2xl border border-white/10 bg-white/5 p-3 space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-white truncate">{exam.title}</div>
                    <div className="text-[11px] text-[#B8B2A7] mt-0.5">
                      {exam.questions.length} interactive question(s) ready to answer
                    </div>
                  </div>
                  {exam.exam_scope === 'practice' && (
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#F7945E]/15 text-[#F7945E] border border-[#F7945E]/30 shrink-0">
                      Practice
                    </span>
                  )}
                </div>
                {onOpenExamSheet && (
                  <button
                    type="button"
                    onClick={() => onOpenExamSheet(exam.exam_id)}
                    className="w-full py-2 px-4 rounded-full bg-[#F7945E] hover:bg-[#EB7F46] text-[#1E1D1B] text-xs font-bold flex items-center justify-center gap-2 shadow transition-colors"
                  >
                    <Maximize2 className="w-3.5 h-3.5" /> Open Interactive Quiz
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Main Warm Editorial Progression Card */}
      <div className="rounded-3xl border border-[#EAE4DA] bg-white p-4 space-y-4 shadow-card">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="w-7 h-7 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center">
              <TrendingUp className="w-4 h-4" />
            </span>
            <h2 className="text-sm font-bold tracking-tight text-[#1E1D1B]">Progress</h2>
          </div>
          {st && (
            <span className="text-[10px] font-semibold px-2.5 py-1 rounded-full bg-[#F7F5F0] text-[#6E6A63] border border-[#EAE4DA]">
              {st.phase.replace(/_/g, ' ')}
            </span>
          )}
        </div>

        {st ? (
          <>
            <SegmentedArcGauge
              percent={st.readiness_score}
              stageLabel={st.current_stage_label}
              nextLabel={st.next_stage_label}
              phase={st.phase}
            />

            {st.phase === 'welcome_proposed' && (
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={sending}
                  onClick={() => onDispatchTurn("Yes, let's take the welcome placement test!")}
                  className="py-2.5 px-3 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold shadow-card"
                >
                  Take Welcome Test
                </button>
                <button
                  type="button"
                  disabled={sending}
                  onClick={() => onDispatchTurn('Skip the welcome test and start from the beginning.')}
                  className="py-2.5 px-3 rounded-full border border-[#E5DFD5] bg-[#F7F5F0] hover:bg-[#EFECE4] text-[#5C5852] text-xs font-semibold"
                >
                  Skip Test
                </button>
              </div>
            )}

            {/* Dynamic Step-by-Step Progression Plan */}
            {st.plan && st.plan.steps?.length > 0 && (
              <div className="space-y-2.5 pt-2 border-t border-[#EFECE4]">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-[#1E1D1B]">
                    Learning Plan ({st.plan.from_stage_id} → {st.plan.to_stage_id})
                  </span>
                  {st.plan.is_revisiting && (
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-[#FFF4ED] text-[#C85F28] font-semibold border border-[#FCCCA9]">
                      Revisiting
                    </span>
                  )}
                </div>

                <div className="space-y-2">
                  {st.plan.steps.map((step) => {
                    const isActive = step.index === st.plan!.active_step_index;
                    const teachEnabled = Boolean(st.plan!.enable_teach_and_check);
                    const stepMode = step.step_mode || 'teaching';
                    const subs = step.sub_phases || [];
                    const activeSpIdx = step.active_subphase_index || 1;
                    return (
                      <div
                        key={step.id}
                        className={`rounded-2xl border p-3 space-y-2 transition-all ${
                          isActive
                            ? 'border-[#F7945E] bg-[#FFFBF8] shadow-card'
                            : 'border-[#EFECE4] bg-[#F7F5F0]/70'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-start gap-2 min-w-0">
                            {isActive ? (
                              <span className="w-5 h-5 rounded-full bg-[#F7945E] text-[#1E1D1B] flex items-center justify-center shrink-0 mt-0.5">
                                <Play className="w-2.5 h-2.5 fill-current" />
                              </span>
                            ) : step.status === 'passed_by_test' ? (
                              <Zap className="w-4 h-4 text-[#E57A42] shrink-0 mt-0.5" />
                            ) : step.status === 'skipped' ? (
                              <FastForward className="w-4 h-4 text-[#9A948A] shrink-0 mt-0.5" />
                            ) : step.ever_completed ? (
                              <CheckCircle2 className="w-4 h-4 text-[#2E8B57] shrink-0 mt-0.5" />
                            ) : (
                              <Circle className="w-4 h-4 text-[#CFC8BC] shrink-0 mt-0.5" />
                            )}
                            <div
                              className={`text-xs font-semibold leading-snug ${
                                isActive ? 'text-[#1E1D1B]' : step.ever_completed ? 'text-[#4F4B45]' : 'text-[#8E8980]'
                              }`}
                            >
                              Step {step.index}: {step.title}
                            </div>
                          </div>

                          {!isActive && step.ever_completed && st.phase === 'active' && (
                            <button
                              type="button"
                              disabled={sending}
                              onClick={() => onDispatchTurn(`Let's redo step ${step.index}`)}
                              className="px-2.5 py-1 rounded-full border border-[#E5DFD5] bg-white hover:border-[#F7945E] text-[10px] font-semibold text-[#5C5852] hover:text-[#1E1D1B] flex items-center gap-1 shrink-0"
                            >
                              <RotateCcw className="w-2.5 h-2.5" /> Redo
                            </button>
                          )}
                        </div>

                        {/* Active Step: Teaching Sub-Phases vs Checking */}
                        {isActive && teachEnabled && (
                          <div className="space-y-2 pl-1">
                            <div className="flex items-center flex-wrap gap-1.5 text-[10px]">
                              <span
                                className={`px-2.5 py-0.5 rounded-full border flex items-center gap-1 font-semibold ${
                                  stepMode === 'teaching'
                                    ? 'border-[#FCCCA9] bg-[#FFF4ED] text-[#C85F28]'
                                    : 'border-[#EAE4DA] bg-white text-[#9A948A]'
                                }`}
                              >
                                <BookOpen className="w-2.5 h-2.5" />
                                1. Teaching {subs.length > 0 ? `(${Math.min(activeSpIdx, subs.length)}/${subs.length})` : ''}
                              </span>
                              <span className="text-[#C7BEB0]">→</span>
                              <span
                                className={`px-2.5 py-0.5 rounded-full border flex items-center gap-1 font-semibold ${
                                  stepMode === 'checking'
                                    ? 'border-[#BFE3CE] bg-[#EAF6EF] text-[#236B42]'
                                    : 'border-[#EAE4DA] bg-white text-[#9A948A]'
                                }`}
                              >
                                <ClipboardCheck className="w-2.5 h-2.5" />
                                2. Checking
                              </span>
                            </div>

                            {stepMode === 'teaching' && subs.length > 0 && (
                              <div className="space-y-1">
                                {subs.map((sp) => {
                                  const spCurrent = sp.index === activeSpIdx;
                                  return (
                                    <div
                                      key={sp.index}
                                      className={`text-[11px] flex items-center gap-1.5 ${
                                        spCurrent ? 'text-[#1E1D1B] font-semibold' : sp.completed ? 'text-[#2E8B57]' : 'text-[#8E8980]'
                                      }`}
                                    >
                                      <span>{sp.completed ? '✓' : spCurrent ? '▶' : '○'}</span>
                                      <span className="truncate">
                                        {step.index}.{sp.index} {sp.title}
                                      </span>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        )}

                        {/* Active Step: Achievements & Target Items */}
                        {isActive && step.achievements && step.achievements.length > 0 && (
                          <div className="space-y-1.5 pl-1 pt-0.5">
                            <div className="text-[10px] text-[#7A746B] font-semibold flex items-center gap-1">
                              <Target className="w-3 h-3 text-[#E57A42]" />
                              Step Achievements &amp; Targets
                            </div>
                            {step.achievements.map((ach) => (
                              <div
                                key={ach.id}
                                className={`rounded-xl border px-2.5 py-2 text-[11px] space-y-1.5 ${
                                  ach.unlocked
                                    ? 'border-[#BFE3CE] bg-[#EAF6EF] text-[#1F5E3A]'
                                    : 'border-[#EAE4DA] bg-white text-[#4F4B45]'
                                }`}
                              >
                                <div className="flex items-center gap-1.5 font-semibold">
                                  {ach.unlocked ? (
                                    <Trophy className="w-3.5 h-3.5 text-[#E57A42] shrink-0" />
                                  ) : (
                                    <Circle className="w-3 h-3 text-[#C7BEB0] shrink-0" />
                                  )}
                                  <span>{ach.title}</span>
                                </div>
                                {ach.target_items && ach.target_items.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {ach.target_items.slice(0, 10).map((item, ii) => (
                                      <span
                                        key={ii}
                                        className="px-2 py-0.5 rounded-full bg-[#F7F5F0] border border-[#EAE4DA] text-[10px] font-medium text-[#4F4B45]"
                                      >
                                        {item}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Touch-friendly step action buttons */}
                        {isActive &&
                          (st.phase === 'active' || st.phase === 'step_check_in_progress') &&
                          !st.plan!.awaiting_post_revisit_choice && (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {teachEnabled && stepMode === 'teaching' && (
                                <>
                                  {subs.length > 0 && activeSpIdx < subs.length && (
                                    <button
                                      type="button"
                                      disabled={sending}
                                      onClick={() => onDispatchTurn('Next lesson part please.')}
                                      className="px-3.5 py-2 min-h-[40px] sm:min-h-0 sm:py-1.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs sm:text-[11px] font-semibold"
                                    >
                                      Next Part →
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    disabled={sending}
                                    onClick={() => onDispatchTurn("I'm ready for the exercises now.")}
                                    className="px-3.5 py-2 min-h-[40px] sm:min-h-0 sm:py-1.5 rounded-full bg-[#F7945E] hover:bg-[#EB7F46] text-[#1E1D1B] text-xs sm:text-[11px] font-bold"
                                  >
                                    Start Exercises
                                  </button>
                                </>
                              )}

                              {teachEnabled && stepMode === 'checking' && (
                                <button
                                  type="button"
                                  disabled={sending}
                                  onClick={() => onDispatchTurn('Back to teaching — please explain this rule again.')}
                                  className="px-3 py-1.5 rounded-full border border-[#E5DFD5] bg-white hover:bg-[#F7F5F0] text-[11px] font-semibold text-[#4F4B45]"
                                >
                                  ← Back to Teaching
                                </button>
                              )}

                              {st.plan!.is_revisiting ? (
                                <button
                                  type="button"
                                  disabled={sending}
                                  onClick={() => onDispatchTurn(`That's enough for step ${step.index}, I'm done reviewing.`)}
                                  className="px-3 py-1.5 rounded-full bg-[#21201E] text-white text-[11px] font-semibold"
                                >
                                  Done Reviewing
                                </button>
                              ) : (
                                st.phase === 'active' && (
                                  <>
                                    <button
                                      type="button"
                                      disabled={sending}
                                      onClick={() => onDispatchTurn('Just skip this step and go to the next step.')}
                                      className="px-3 py-2 min-h-[40px] sm:min-h-0 sm:py-1.5 rounded-full border border-[#E5DFD5] bg-white hover:bg-[#F7F5F0] text-xs sm:text-[11px] font-medium text-[#6E6A63] flex items-center gap-1"
                                    >
                                      <FastForward className="w-3 h-3" /> Skip
                                    </button>
                                    <button
                                      type="button"
                                      disabled={sending}
                                      onClick={() => onDispatchTurn('Skip this step with a test.')}
                                      className="px-3 py-2 min-h-[40px] sm:min-h-0 sm:py-1.5 rounded-full border border-[#FCCCA9] bg-[#FFF4ED] hover:bg-[#FFE6D5] text-xs sm:text-[11px] font-semibold text-[#C85F28] flex items-center gap-1"
                                    >
                                      <Zap className="w-3 h-3" /> Skip via Test
                                    </button>
                                  </>
                                )
                              )}
                            </div>
                          )}
                      </div>
                    );
                  })}
                </div>

                {st.plan.awaiting_post_revisit_choice && (
                  <div className="rounded-2xl border border-[#FCCCA9] bg-[#FFF4ED] p-3.5 space-y-2">
                    <div className="text-xs text-[#9C4417] font-bold">
                      Review complete! Where would you like to continue?
                    </div>
                    <div className="grid grid-cols-1 gap-1.5">
                      {st.plan.resume_frontier_step_index && (
                        <button
                          type="button"
                          disabled={sending}
                          onClick={() =>
                            onDispatchTurn(`Jump back to unfinished step ${st.plan!.resume_frontier_step_index}`)
                          }
                          className="py-2 px-3 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold text-center"
                        >
                          Jump back to unfinished Step {st.plan.resume_frontier_step_index}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={sending}
                        onClick={() => onDispatchTurn('Do the following steps again in order.')}
                        className="py-2 px-3 rounded-full border border-[#E5DFD5] bg-white hover:bg-[#F7F5F0] text-[#4F4B45] text-xs font-semibold text-center"
                      >
                        Redo following steps sequentially
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Fallback milestones list when step plan is disabled */}
            {!st.plan && (st.completed_milestones.length > 0 || st.pending_milestones.length > 0) && (
              <div className="space-y-1.5 pt-2 border-t border-[#EFECE4]">
                <div className="text-[11px] font-bold text-[#1E1D1B]">Milestones</div>
                {st.completed_milestones.map((m) => (
                  <div key={m} className="flex items-center gap-1.5 text-xs text-[#2E8B57] font-medium">
                    <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                    <span>{m}</span>
                  </div>
                ))}
                {st.pending_milestones.map((m) => (
                  <div key={m} className="flex items-center gap-1.5 text-xs text-[#7A746B]">
                    <Circle className="w-3.5 h-3.5 shrink-0 text-[#CFC8BC]" />
                    <span>{m}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Cumulative Unlocked Achievements Shelf */}
            {st.unlocked_achievements && st.unlocked_achievements.length > 0 && (
              <div className="space-y-2 pt-2 border-t border-[#EFECE4]">
                <div className="text-xs font-bold text-[#1E1D1B] flex items-center gap-1.5">
                  <Trophy className="w-3.5 h-3.5 text-[#E57A42]" />
                  Unlocked Achievements ({st.unlocked_achievements.length})
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {st.unlocked_achievements.map((ach, ai) => (
                    <span
                      key={`${ach.id}-${ai}`}
                      title={(ach.target_items || []).join(', ')}
                      className="px-2.5 py-1 rounded-full border border-[#FCCCA9] bg-[#FFF4ED] text-[11px] text-[#9C4417] font-semibold"
                    >
                      🏆 {ach.title}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {st.phase === 'active' && st.next_stage_id && (
              <button
                type="button"
                onClick={onTriggerProposeExam}
                className="w-full py-2.5 rounded-full border border-[#EAE4DA] bg-[#F7F5F0] hover:bg-[#EFECE4] text-[#1E1D1B] text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors"
              >
                <ClipboardCheck className="w-4 h-4 text-[#E57A42]" /> Propose Stage Exam Now
              </button>
            )}

            {(st.last_evaluation?.type === 'exam' ||
              st.last_evaluation?.type === 'welcome_placement' ||
              st.last_evaluation?.type === 'step_test' ||
              st.last_evaluation?.type === 'step_check' ||
              st.last_evaluation?.type === 'practice_quiz') && (
              <ExamResultCard result={st.last_evaluation as ExamResult} />
            )}

            {st.last_evaluation?.type === 'continuous' && st.last_evaluation.reasoning && (
              <div className="text-xs text-[#5C5852] bg-[#F7F5F0] rounded-2xl p-3 border border-[#EAE4DA] leading-relaxed">
                <span className="text-[#1E1D1B] font-semibold">Latest AI Eval: </span>
                {st.last_evaluation.reasoning}
              </div>
            )}
          </>
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-[#6E6A63]">Send a message in Chat to start tracking your progress and step plan.</p>
            <button
              type="button"
              onClick={onTriggerProposeExam}
              className="w-full py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold flex items-center justify-center gap-1.5"
            >
              <Award className="w-4 h-4 text-[#F7945E]" /> Propose Exam on Next Turn
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
