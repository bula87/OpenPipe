import { describe, expect, it } from 'vitest';
import { buildContextualQuickReplies, extractMarkdownQuickReplies } from '../quickReplies';

describe('quickReplies', () => {
  it('extracts Polish bold numbered options from Sofia welcome placement offer', () => {
    const msg = [
      'Czy chcesz zrobić szybki Test Umiejscowieniowy (6 pytań)?',
      '',
      'Masz dwie opcje:',
      '1. **Tak, chcę zrobić test** — odpowiesz na 6 pytań, a ja dopasuję lekcje.',
      '2. **Nie, zacznijmy od razu od A1 — Początkujący** — pominiesz test.',
      '',
      'Daj znać, którą opcję wybierasz! 🇪🇸',
    ].join('\n');

    expect(extractMarkdownQuickReplies(msg)).toEqual([
      { label: 'Tak, chcę zrobić test', fillText: 'Tak, chcę zrobić test' },
      { label: 'Nie, zacznijmy od razu od A1 — Początkujący', fillText: 'Nie, zacznijmy od razu od A1 — Początkujący' },
    ]);
  });

  it('extracts inline bold "X albo Y" / "X or Y" choices', () => {
    const msg = 'Daj znać, co wolisz: **test poziomujący** czy **start od A1**? 😊';
    expect(extractMarkdownQuickReplies(msg)).toEqual([
      { label: 'test poziomujący', fillText: 'test poziomujący' },
      { label: 'start od A1', fillText: 'start od A1' },
    ]);
  });

  it('extracts generic Text RPG numbered choices', () => {
    const msg = [
      'A lantern flickers down the damp stone corridor. What do you do?',
      '1. Open the iron door quietly',
      '2. Inspect the alchemist desk',
      '3. Call out into the darkness',
    ].join('\n');

    expect(extractMarkdownQuickReplies(msg)).toEqual([
      { label: 'Open the iron door quietly', fillText: 'Open the iron door quietly' },
      { label: 'Inspect the alchemist desk', fillText: 'Inspect the alchemist desk' },
      { label: 'Call out into the darkness', fillText: 'Call out into the darkness' },
    ]);
  });

  it('does NOT misread a 10-step syllabus roadmap as quick-reply choices', () => {
    const msg = [
      'Oto Twój plan 10 kroków:',
      '1. Alfabet i wymowa',
      '2. Rodzaj gramatyczny',
      '3. Liczby 0-1000',
      '4. Czasowniki regularne',
      '5. Czasowniki nieregularne',
      '6. Ser vs estar',
    ].join('\n');
    expect(extractMarkdownQuickReplies(msg)).toEqual([]);
  });

  it('returns onboarding language chips when user_settings has missing required native_language', () => {
    const chips = buildContextualQuickReplies({
      latestAssistantContent: 'W jakim języku wolisz wyjaśnienia?',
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

  it('uses session native_language (Polish) for teaching sub-phase chips even when UI locale is English', () => {
    const chips = buildContextualQuickReplies({
      latestAssistantContent: 'To koniec Części 1. Masz jakieś pytania?',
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
          phase: 'active',
          welcome_handled: true,
          turns_in_stage: 1,
          total_turns: 1,
          cooldown_remaining: 0,
          active_exam: null,
          last_evaluation: null,
          plan: {
            plan_id: 'pl1',
            from_stage_id: 'A1',
            from_stage_label: 'A1',
            to_stage_id: 'A2',
            to_stage_label: 'A2',
            overview: 'A1 plan',
            enable_teach_and_check: true,
            active_step_index: 1,
            is_revisiting: false,
            sequential_redo_mode: false,
            awaiting_post_revisit_choice: false,
            last_revisited_step_index: null,
            resume_frontier_step_index: null,
            steps: [
              {
                index: 1,
                id: 'step_1',
                title: 'Alphabet',
                guidance: '',
                criteria: '',
                step_mode: 'teaching',
                active_subphase_index: 1,
                sub_phases: [
                  { index: 1, title: 'Part 1', completed: false },
                  { index: 2, title: 'Part 2', completed: false },
                  { index: 3, title: 'Part 3', completed: false },
                ],
                status: 'in_progress',
                ever_completed: false,
                mastery_score: 0,
                revisit_progress: 0,
                revisit_count: 0,
              },
            ],
          },
          unlocked_achievements: [],
          assessment_history: [],
        },
      },
    });
    expect(chips[0].label).toBe('Część 2 →');
    expect(chips[1].label).toBe('Zacznij ćwiczenia');
  });
});
