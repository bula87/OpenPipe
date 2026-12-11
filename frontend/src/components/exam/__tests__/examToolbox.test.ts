import { describe, expect, it } from 'vitest';
import {
  buildExamSubmissionMessage,
  EXAM_SUBMISSION_PREFIX,
  isQuestionAnswered,
  type ExamPayload,
  type ExamQuestion,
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
});
