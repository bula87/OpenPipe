export const EXAM_SUBMISSION_PREFIX = '[OPENPIPE_EXAM_SUBMISSION]';

export type QuestionTypeId =
  | 'single_choice'
  | 'multiple_choice'
  | 'fill_blank'
  | 'matching'
  | 'word_order'
  | 'true_false'
  | 'short_answer';

export interface ChoiceOption {
  id: string;
  label: string;
}

export interface ExamQuestion {
  id: string;
  type: QuestionTypeId;
  prompt: string;
  points: number;
  // single_choice / multiple_choice
  options?: ChoiceOption[];
  // fill_blank
  sentence_template?: string;
  blank_count?: number;
  word_bank?: string[];
  // matching
  left_items?: ChoiceOption[];
  right_items?: ChoiceOption[];
  // word_order
  tiles?: string[];
  // short_answer
  placeholder?: string;
}

export interface ExamPayload {
  exam_id: string;
  exam_scope?: 'welcome' | 'step' | 'step_check' | 'stage';
  step_index?: number | null;
  title: string;
  instructions: string;
  target_stage_id: string;
  questions: ExamQuestion[];
}

export type ExamAnswers = Record<string, any>;

export interface ExamQuestionBreakdown {
  id: string;
  type?: string;
  prompt: string;
  earned_points: number;
  max_points: number;
  correct: boolean;
  user_answer?: any;
  expected_answer?: any;
  note?: string;
}

export interface ExamResult {
  type?: string;
  exam_id?: string;
  exam_title?: string;
  score: number;
  pass_score: number;
  verdict: 'promote' | 'stay' | 'demote' | 'placed' | 'step_passed' | 'step_failed';
  step_index?: number;
  step_title?: string;
  previous_stage_id: string;
  previous_stage_label: string;
  new_stage_id: string;
  new_stage_label: string;
  feedback_summary: string;
  weak_areas?: string[];
  question_breakdown?: ExamQuestionBreakdown[];
  graded_at?: string;
}

export interface StepAchievement {
  id: string;
  title: string;
  category?: string;
  target_items?: string[];
  unlocked: boolean;
  unlocked_at?: string | null;
}

export interface TeachingSubPhase {
  index: number;
  title: string;
  teaching_points?: string;
  examples_hint?: string;
  completed: boolean;
}

export interface UnlockedAchievementRecord {
  id: string;
  title: string;
  category?: string;
  stage_id?: string;
  step_index?: number;
  target_items?: string[];
  unlocked_at?: string;
}

export interface PlanStep {
  index: number;
  id: string;
  title: string;
  guidance?: string;
  criteria?: string;
  step_mode?: 'teaching' | 'checking';
  active_subphase_index?: number;
  sub_phases?: TeachingSubPhase[];
  achievements?: StepAchievement[];
  status: 'pending' | 'in_progress' | 'completed' | 'skipped' | 'passed_by_test';
  ever_completed: boolean;
  mastery_score: number;
  revisit_progress?: number;
  revisit_count?: number;
  completed_at?: string | null;
}

export interface ProgressionPlan {
  plan_id: string;
  from_stage_id: string;
  from_stage_label: string;
  to_stage_id: string;
  to_stage_label: string;
  overview: string;
  enable_teach_and_check?: boolean;
  active_step_index: number;
  is_revisiting: boolean;
  sequential_redo_mode: boolean;
  awaiting_post_revisit_choice: boolean;
  last_revisited_step_index: number | null;
  resume_frontier_step_index: number | null;
  steps: PlanStep[];
}

export interface ProgressionStageSummary {
  id: string;
  label: string;
  milestones: string[];
}

export interface ProgressionStateData {
  current_stage_id: string;
  current_stage_label: string;
  stage_index: number;
  total_stages: number;
  next_stage_id: string | null;
  next_stage_label: string | null;
  readiness_score: number;
  completed_milestones: string[];
  pending_milestones: string[];
  phase:
    | 'welcome_proposed'
    | 'welcome_test_in_progress'
    | 'active'
    | 'step_test_in_progress'
    | 'step_check_in_progress'
    | 'test_ready'
    | 'test_proposed'
    | 'test_in_progress';
  welcome_handled?: boolean;
  turns_in_stage: number;
  total_turns: number;
  cooldown_remaining: number;
  plan?: ProgressionPlan | null;
  unlocked_achievements?: UnlockedAchievementRecord[];
  active_exam: ExamPayload | null;
  last_evaluation: Record<string, any> | null;
  assessment_history: Record<string, any>[];
  updated_at?: string | null;
}

export interface ProgressionApiResponse {
  enabled: boolean;
  pipeline_id: string;
  session_key: string;
  stages: ProgressionStageSummary[];
  state: ProgressionStateData | null;
}

export function buildExamSubmissionMessage(exam: ExamPayload, answers: ExamAnswers): string {
  const summaryLines = exam.questions.map((q, idx) => {
    const a = answers[q.id];
    let formatted = '';
    if (Array.isArray(a)) formatted = a.join(', ');
    else if (a && typeof a === 'object') formatted = Object.entries(a).map(([k, v]) => `${k}→${v}`).join(', ');
    else if (typeof a === 'boolean') formatted = a ? 'True' : 'False';
    else formatted = String(a ?? '');
    return `${idx + 1}. ${formatted || '(unanswered)'}`;
  });
  return `Submitted exam answers:\n${summaryLines.join('\n')}\n\n${EXAM_SUBMISSION_PREFIX} ${JSON.stringify({
    exam_id: exam.exam_id,
    answers,
  })}`;
}

export function isQuestionAnswered(q: ExamQuestion, val: any): boolean {
  if (val === undefined || val === null) return false;
  switch (q.type) {
    case 'single_choice':
      return typeof val === 'string' && val.trim().length > 0;
    case 'multiple_choice':
      return Array.isArray(val) && val.length > 0;
    case 'true_false':
      return typeof val === 'boolean';
    case 'fill_blank':
      return Array.isArray(val) && val.some((x) => String(x || '').trim().length > 0);
    case 'matching':
      return typeof val === 'object' && Object.keys(val).length >= (q.left_items?.length || 1);
    case 'word_order':
      return Array.isArray(val) && val.length >= (q.tiles?.length || 1);
    case 'short_answer':
    default:
      return typeof val === 'string' && val.trim().length > 0;
  }
}
