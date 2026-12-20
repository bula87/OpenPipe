import { describe, expect, it } from 'vitest';
import {
  buildExamCancelMessage,
  buildExamSubmissionMessage,
  EXAM_SUBMISSION_PREFIX,
  extractSubmittedExamId,
  getActiveExams,
  isQuestionAnswered,
  type ExamPayload,
  type ExamQuestion,
  type ProgressionApiResponse,
  type ProgressionStateData,
} from '../types';

describe('Interactive Exam Toolbox helpers', () => {
  const sampleQuestions: ExamQuestion[] = [
    { id: 'q1', type: 'single_choice', prompt: 'Pick one', points: 15, options: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }] },
    { id: 'q2', type: 'multiple_choice', prompt: 'Pick many', points: 15, options: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }] },
    { id: 'q3', type: 'fill_blank', prompt: 'Fill', sentence_template: 'Yo ___ español', blank_count: 1, points: 15 },
    { id: 'q4', type: 'matching', prompt: 'Match', left_items: [{ id: 'l1', label: 'hola' }], right_items: [{ id: 'r1', label: 'hello' }], points: 15 },
    { id: 'q5', type: 'word_order', prompt: 'Order', tiles: ['Hola', 'mundo'], points: 15 },
    { id: 'q6', type: 'true_false', prompt: 'T/F', points: 10 },
    { id: 'q7', type: 'short_answer', prompt: 'Write', points: 15 },
  ];

  it('detects answered state accurately for all 7 question types', () => {
    expect(isQuestionAnswered(sampleQuestions[0], '')).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[0], 'a')).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[1], [])).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[1], ['a', 'b'])).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[2], [''])).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[2], ['hablo'])).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[3], {})).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[3], { l1: 'r1' })).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[4], ['Hola'])).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[4], ['Hola', 'mundo'])).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[5], undefined)).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[5], false)).toBe(true);

    expect(isQuestionAnswered(sampleQuestions[6], '   ')).toBe(false);
    expect(isQuestionAnswered(sampleQuestions[6], 'Me llamo Ana.')).toBe(true);
  });

  it('serializes structured exam submission with prefix and readable summary', () => {
    const exam: ExamPayload = {
      exam_id: 'ex-1',
      title: 'A1->A2',
      instructions: 'Go',
      target_stage_id: 'A2',
      questions: [sampleQuestions[0], sampleQuestions[5]],
    };
    const msg = buildExamSubmissionMessage(exam, { q1: 'b', q6: true });
    expect(msg).toContain('1. b');
    expect(msg).toContain('2. True');
    expect(msg).toContain(EXAM_SUBMISSION_PREFIX);
    const jsonPart = msg.split(EXAM_SUBMISSION_PREFIX)[1].trim();
    const parsed = JSON.parse(jsonPart);
    expect(parsed.exam_id).toBe('ex-1');
    expect(parsed.answers).toEqual({ q1: 'b', q6: true });
  });

  const makeProgression = (state: Partial<ProgressionStateData>): ProgressionApiResponse => ({
    enabled: true,
    pipeline_id: 'pipe-1',
    session_key: 'sess-1',
    stages: [],
    state: {
      current_stage_id: 'A1',
      current_stage_label: 'A1',
      stage_index: 0,
      total_stages: 2,
      next_stage_id: 'A2',
      next_stage_label: 'A2',
      readiness_score: 0,
      completed_milestones: [],
      pending_milestones: [],
      phase: 'active',
      turns_in_stage: 0,
      total_turns: 0,
      cooldown_remaining: 0,
      active_exam: null,
      last_evaluation: null,
      assessment_history: [],
      ...state,
    },
  });

  const makeExam = (id: string, scope: ExamPayload['exam_scope']): ExamPayload => ({
    exam_id: id,
    exam_scope: scope,
    title: id,
    instructions: 'Go',
    target_stage_id: 'A2',
    questions: [sampleQuestions[0]],
  });

  it('returns all active_exams concurrently and deduplicates ids', () => {
    const a = makeExam('practice-1', 'practice');
    const b = makeExam('practice-2', 'practice');
    const stage = makeExam('stage-1', 'stage');
    const prog = makeProgression({
      phase: 'test_in_progress',
      active_exam: stage,
      active_exams: [a, b, stage, { ...a }, { exam_id: 'bad' } as any, null as any],
    });
    expect(getActiveExams(prog).map((e) => e.exam_id)).toEqual(['practice-1', 'practice-2', 'stage-1']);
    expect(getActiveExams(null)).toEqual([]);
    expect(getActiveExams(undefined)).toEqual([]);
  });

  it('trusts active_exams even when empty and hides stale legacy single-slot exams', () => {
    const staleStage = makeExam('stage-stale', 'stage');
    const saved = makeExam('stage-saved', 'stage');
    const hidden = makeExam('step-hidden', 'step');
    const practice = makeExam('practice-legacy', 'practice');

    // New backend payload with explicit empty active_exams hides any legacy ghost exam.
    const emptyNew = makeProgression({
      phase: 'active',
      active_exam: staleStage,
      active_exams: [],
    });
    expect(getActiveExams(emptyNew)).toEqual([]);

    // Legacy payload in active phase: only standalone practice quizzes remain visible.
    expect(getActiveExams(makeProgression({ phase: 'active', active_exam: staleStage }))).toEqual([]);
    expect(getActiveExams(makeProgression({ phase: 'active', active_exam: hidden }))).toEqual([]);
    expect(
      getActiveExams(makeProgression({ phase: 'active', active_exam: practice })).map((e) => e.exam_id)
    ).toEqual(['practice-legacy']);

    // Legacy payload in matching gated phases still shows its gated exam.
    expect(
      getActiveExams(makeProgression({ phase: 'test_in_progress', active_exam: saved })).map((e) => e.exam_id)
    ).toEqual(['stage-saved']);
    expect(
      getActiveExams(makeProgression({ phase: 'welcome_test_in_progress', active_exam: makeExam('w1', 'welcome') })).map(
        (e) => e.exam_id
      )
    ).toEqual(['w1']);
    expect(
      getActiveExams(makeProgression({ phase: 'step_test_in_progress', active_exam: makeExam('s1', 'step') })).map(
        (e) => e.exam_id
      )
    ).toEqual(['s1']);
    expect(
      getActiveExams(makeProgression({ phase: 'step_check_in_progress', active_exam: makeExam('c1', 'step_check') })).map(
        (e) => e.exam_id
      )
    ).toEqual(['c1']);
  });

  it('builds id-targeted cancel messages and extracts submitted exam ids', () => {
    expect(buildExamCancelMessage({ exam_id: 'practice-123456' })).toBe('Cancel quiz practice-123456');

    const exam = makeExam('practice-123456', 'practice');
    const msg = buildExamSubmissionMessage(exam, { q1: 'a' });
    expect(extractSubmittedExamId(msg)).toBe('practice-123456');

    // Parser tolerates surrounding text around the JSON payload.
    expect(extractSubmittedExamId(`Submitted.\n${EXAM_SUBMISSION_PREFIX} note {"exam_id":"abc-1","answers":{}} trailing`)).toBe(
      'abc-1'
    );
    // Legacy/malformed submissions without an exam id return null.
    expect(extractSubmittedExamId(`${EXAM_SUBMISSION_PREFIX} {"answers":{"q1":"a"}}`)).toBeNull();
    expect(extractSubmittedExamId(`${EXAM_SUBMISSION_PREFIX} not-json`)).toBeNull();
    expect(extractSubmittedExamId('plain user message')).toBeNull();
  });
});
