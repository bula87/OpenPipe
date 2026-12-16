import { describe, expect, it } from 'vitest';
import { parseOpenAISseLine } from '../chatUtils';
import { buildContextualQuickReplies, normalizeLlmQuickReplies } from '../quickReplies';

describe('quickReplies', () => {
  it('normalizes explicit LLM-marked quick replies and deduplicates/caps at 4', () => {
    expect(
      normalizeLlmQuickReplies([
        '  Tak, zaczynamy Część 2  ',
        'tak, zaczynamy część 2',
        'Mam pytanie o wymowę',
        'Powtórzmy czasowniki',
        'Pokaż więcej przykładów',
        'Piąta opcja poza limitem',
      ]),
    ).toEqual([
      { label: 'Tak, zaczynamy Część 2', fillText: 'Tak, zaczynamy Część 2' },
      { label: 'Mam pytanie o wymowę', fillText: 'Mam pytanie o wymowę' },
      { label: 'Powtórzmy czasowniki', fillText: 'Powtórzmy czasowniki' },
      { label: 'Pokaż więcej przykładów', fillText: 'Pokaż więcej przykładów' },
    ]);
  });

  it('returns NO chips when LLM did not mark quick replies and not in a hard progression gate', () => {
    const chips = buildContextualQuickReplies({
      llmQuickReplies: null,
      uiLocale: 'en',
      userSettings: {
        enabled: true,
        pipeline_id: 'p1',
        session_key: 's1',
        onboarding_complete: true,
        settings: { native_language: 'Polish' },
        fields: [],
      },
      progression: null,
    });
    expect(chips).toEqual([]);
  });

  it('prefers explicit LLM-marked quick replies over progression fallbacks', () => {
    const chips = buildContextualQuickReplies({
      llmQuickReplies: ['Tak, zaczynamy Część 2', 'Mam pytanie o tú vs usted'],
      uiLocale: 'en',
      userSettings: null,
      progression: {
        enabled: true,
        pipeline_id: 'p1',
        session_key: 's1',
        stages: [],
        state: {
          current_stage_id: 'A1',
          current_stage_label: 'A1',
          stage_index: 0,
          total_stages: 6,
          next_stage_id: 'A2',
          next_stage_label: 'A2',
          readiness_score: 0,
          completed_milestones: [],
          pending_milestones: [],
          phase: 'welcome_proposed',
          welcome_handled: false,
          turns_in_stage: 0,
          total_turns: 0,
          cooldown_remaining: 0,
          active_exam: null,
          last_evaluation: null,
          plan: null,
          unlocked_achievements: [],
          assessment_history: [],
        },
      },
    });
    expect(chips.map((c) => c.fillText)).toEqual([
      'Tak, zaczynamy Część 2',
      'Mam pytanie o tú vs usted',
    ]);
  });

  it('returns onboarding language chips first when user_settings has missing required native_language', () => {
    const chips = buildContextualQuickReplies({
      llmQuickReplies: ['Should be shadowed until onboarding finishes'],
      uiLocale: 'en',
      progression: null,
      userSettings: {
        enabled: true,
        pipeline_id: 'p1',
        session_key: 's1',
        onboarding_complete: false,
        settings: { native_language: '' },
        fields: [
          {
            key: 'native_language',
            label: 'Native Language',
            type: 'select',
            required: true,
            options: ['English', 'Polish', 'German'],
          },
        ],
      },
    });
    expect(chips.map((c) => c.label)).toEqual(['English', 'Polski', 'Deutsch']);
  });

  it('falls back to welcome_proposed progression gate when LLM omitted marker', () => {
    const chips = buildContextualQuickReplies({
      llmQuickReplies: null,
      uiLocale: 'en',
      userSettings: {
        enabled: true,
        pipeline_id: 'p1',
        session_key: 's1',
        onboarding_complete: true,
        settings: { native_language: 'Polish' },
        fields: [],
      },
      progression: {
        enabled: true,
        pipeline_id: 'p1',
        session_key: 's1',
        stages: [],
        state: {
          current_stage_id: 'A1',
          current_stage_label: 'A1',
          stage_index: 0,
          total_stages: 6,
          next_stage_id: 'A2',
          next_stage_label: 'A2',
          readiness_score: 0,
          completed_milestones: [],
          pending_milestones: [],
          phase: 'welcome_proposed',
          welcome_handled: false,
          turns_in_stage: 0,
          total_turns: 0,
          cooldown_remaining: 0,
          active_exam: null,
          last_evaluation: null,
          plan: null,
          unlocked_achievements: [],
          assessment_history: [],
        },
      },
    });
    expect(chips[0].label).toBe('Tak, zróbmy test');
    expect(chips[1].label).toBe('Pomiń — zacznij od A1');
  });

  it('parses openpipe_event quick_replies SSE frame', () => {
    const line =
      'data: {"openpipe_event":{"type":"quick_replies","items":["Tak, zaczynamy","Mam pytanie"]}}';
    expect(parseOpenAISseLine(line)).toEqual({
      quickReplies: ['Tak, zaczynamy', 'Mam pytanie'],
    });
  });
});
