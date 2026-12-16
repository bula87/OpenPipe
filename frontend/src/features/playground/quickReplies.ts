import type { ProgressionApiResponse } from '../../components/exam/types';
import type { UserSettingsApiResponse } from './UserSettingsCard';
import type { LocaleCode } from '../../i18n';

export interface QuickReplyChip {
  label: string;
  fillText: string;
}

const NATIVE_LANGUAGE_DISPLAY: Record<string, string> = {
  polish: 'Polski',
  english: 'English',
  german: 'Deutsch',
  spanish: 'Español',
  french: 'Français',
  ukrainian: 'Українська',
  italian: 'Italiano',
  portuguese: 'Português',
};

function truncateLabel(text: string, maxLen = 44): string {
  const clean = text.trim();
  if (clean.length <= maxLen) return clean;
  return `${clean.slice(0, maxLen - 1).trimEnd()}…`;
}

function resolveReplyLang(
  userSettings: UserSettingsApiResponse | null,
  uiLocale: LocaleCode,
): LocaleCode {
  const raw = String(userSettings?.settings?.native_language || '').trim().toLowerCase();
  if (raw === 'polish' || raw === 'polski' || raw === 'pl') return 'pl';
  if (raw === 'spanish' || raw === 'español' || raw === 'espanol' || raw === 'es') return 'es';
  if (raw === 'english' || raw === 'en') return 'en';
  return uiLocale;
}

/**
 * Normalize explicit LLM-marked closing-question quick replies (`[[replies: ...]]`).
 */
export function normalizeLlmQuickReplies(rawItems?: string[] | null): QuickReplyChip[] {
  if (!Array.isArray(rawItems) || rawItems.length === 0) return [];
  const chips: QuickReplyChip[] = [];
  const seen = new Set<string>();
  for (const raw of rawItems) {
    const clean = String(raw || '').replace(/\s+/g, ' ').trim();
    if (!clean || clean.length > 90) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    chips.push({ label: truncateLabel(clean), fillText: clean });
    if (chips.length >= 4) break;
  }
  return chips;
}

/**
 * Build contextual tappable quick-reply chips for the latest assistant turn.
 * Priority:
 * 1) User Settings onboarding missing required select options (e.g. native language)
 * 2) Explicit LLM-marked end-of-message question proposals (`[[replies: ...]]`)
 * 3) Deterministic progression decision gates (welcome test, exam proposal, post-revisit) as fallback
 */
export function buildContextualQuickReplies(params: {
  llmQuickReplies?: string[] | null;
  userSettings: UserSettingsApiResponse | null;
  progression: ProgressionApiResponse | null;
  uiLocale: LocaleCode;
}): QuickReplyChip[] {
  const { llmQuickReplies, userSettings, progression, uiLocale } = params;

  // 1. User Settings Onboarding (e.g. pick native language)
  if (userSettings?.enabled && !userSettings.onboarding_complete) {
    const missingSelect = (userSettings.fields || []).find((f) => {
      if (!f.required || f.type !== 'select' || !f.options?.length) return false;
      const cur = userSettings.settings?.[f.key];
      return cur === undefined || cur === null || String(cur).trim() === '';
    });
    if (missingSelect && missingSelect.options?.length) {
      return missingSelect.options.slice(0, 8).map((opt) => {
        const display =
          missingSelect.key === 'native_language'
            ? NATIVE_LANGUAGE_DISPLAY[opt.toLowerCase()] || opt
            : opt;
        return { label: display, fillText: display };
      });
    }
  }

  // 2. Explicit LLM-marked closing-question reply proposals
  const explicitChips = normalizeLlmQuickReplies(llmQuickReplies);
  if (explicitChips.length > 0) {
    return explicitChips;
  }

  // 3. Deterministic progression decision-gate fallback (when LLM omitted [[replies: ...]])
  const st = progression?.enabled ? progression.state : null;
  if (!st) return [];

  const lang = resolveReplyLang(userSettings, uiLocale);

  if (st.phase === 'welcome_proposed') {
    const stageLabel = st.current_stage_id || 'A1';
    if (lang === 'pl') {
      return [
        { label: 'Tak, zróbmy test', fillText: 'Tak, chcę zrobić test poziomujący' },
        { label: `Pomiń — zacznij od ${stageLabel}`, fillText: `Nie, zacznijmy od razu od ${stageLabel}` },
      ];
    }
    if (lang === 'es') {
      return [
        { label: 'Sí, hacer el test', fillText: 'Sí, quiero hacer la prueba de nivel' },
        { label: `Omitir — empezar en ${stageLabel}`, fillText: `No, empecemos directamente en ${stageLabel}` },
      ];
    }
    return [
      { label: 'Yes, take the test', fillText: 'Yes, let’s take the placement test' },
      { label: `Skip — start at ${stageLabel}`, fillText: `No, skip the test and start at ${stageLabel}` },
    ];
  }

  if (st.phase === 'test_ready' || st.phase === 'test_proposed') {
    if (lang === 'pl') {
      return [
        { label: 'Tak, zacznij egzamin', fillText: 'Tak, jestem gotowy na egzamin' },
        { label: 'Jeszcze poćwiczę', fillText: 'Nie, poćwiczmy jeszcze trochę najpierw' },
      ];
    }
    if (lang === 'es') {
      return [
        { label: 'Sí, empezar examen', fillText: 'Sí, estoy listo para el examen' },
        { label: 'Practicar más', fillText: 'Todavía no, prefiero practicar un poco más' },
      ];
    }
    return [
      { label: 'Yes, start exam', fillText: 'Yes, I am ready for the exam' },
      { label: 'Practice more first', fillText: 'Not yet, let’s practice more first' },
    ];
  }

  const plan = st.plan;
  if (plan?.awaiting_post_revisit_choice) {
    const frontier = plan.resume_frontier_step_index;
    if (lang === 'pl') {
      return [
        ...(frontier ? [{ label: `Wróć do kroku ${frontier}`, fillText: `Wróć do kroku ${frontier}` }] : []),
        { label: 'Kontynuuj po kolei', fillText: 'Kontynuuj kolejne kroki po kolei' },
      ];
    }
    if (lang === 'es') {
      return [
        ...(frontier ? [{ label: `Volver al paso ${frontier}`, fillText: `Volver al paso ${frontier}` }] : []),
        { label: 'Continuar en orden', fillText: 'Continuar con los siguientes pasos en orden' },
      ];
    }
    return [
      ...(frontier ? [{ label: `Jump back to Step ${frontier}`, fillText: `Jump back to step ${frontier}` }] : []),
      { label: 'Continue in order', fillText: 'Continue with the following steps in order' },
    ];
  }

  return [];
}
