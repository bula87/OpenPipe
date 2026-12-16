import type { ProgressionApiResponse } from '../../components/exam/types';
import type { UserSettingsApiResponse } from './UserSettingsCard';
import type { LocaleCode } from '../../i18n';

export interface QuickReplyChip {
  label: string;
  fillText: string;
}

const INLINE_LANG_TAG_RE = /<\/?(?:lang(?::[a-z]{2})?|(?:en|pl|es|de|fr|it|pt|ru|ja|ko|zh))>/gi;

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

const CHOICE_CUE_RE =
  /(\?|\b(?:opcje|opcj[ęe]|wybierz|wolisz|napisz|odpowiedz|decyduj|co robisz|choose|option|options|pick|select|reply|prefer|would you like|what do you do|elige|opci[oó]n|opciones|prefieres|escribe)\b)/i;

const INLINE_OR_PROMPT_RE =
  /(?:napisz(?:\s+po\s+prostu)?|wybierz|co\s+wolisz|odpowiedz|reply(?:\s+with)?|type|say|choose|pick|escribe|elige)[^.\n]{0,40}[:?]\s*(.+)$/i;

function stripMdInline(raw: string): string {
  return (raw || '')
    .replace(INLINE_LANG_TAG_RE, '')
    .replace(/(\*\*|__|~~|`)/g, '')
    .replace(/\*([^*\n]+)\*/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
}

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
 * Extract concise clickable choices from an AI message's trailing Markdown
 * (e.g., numbered/lettered choice lists like "1. **Tak, chcę zrobić test** — ..."
 * or explicit "Napisz: **test** albo **start**" prompts).
 */
export function extractMarkdownQuickReplies(content: string): QuickReplyChip[] {
  const text = (content || '').replace(/\r\n/g, '\n').trim();
  if (!text) return [];

  // Strip fenced code blocks so code snippets are never misread as choices
  const withoutCode = text.replace(/```[\s\S]*?```/g, '');
  const allLines = withoutCode.split('\n');
  const tailLines = allLines.slice(-24);
  const tailJoined = tailLines.join('\n');

  // Guard: only extract list choices when the tail actually asks the user to pick/reply
  if (!CHOICE_CUE_RE.test(tailJoined)) {
    return [];
  }

  // 1) Look for a contiguous trailing numbered/lettered/bulleted option list (2–4 items)
  //    Examples:
  //    1. **Tak, chcę zrobić test** — odpowiesz na 6 pytań...
  //    2. **Nie, zacznijmy od razu od A1** — pominiesz test...
  //    A) Open the iron door
  //    B) Inspect the desk
  const itemPattern = /^\s*(?:(\d+)[.)]|([A-Da-d])[.)]|([-*•]))\s+(.+)$/;
  let bestGroup: { kind: string; rawItems: string[] } | null = null;
  let curKind = '';
  let curItems: string[] = [];

  const flushGroup = () => {
    if (curItems.length >= 2 && curItems.length <= 4) {
      bestGroup = { kind: curKind, rawItems: [...curItems] };
    }
    curKind = '';
    curItems = [];
  };

  for (const rawLine of tailLines) {
    const line = rawLine.trim();
    if (!line) {
      // Allow a single blank line between numbered choices only if next line continues
      continue;
    }
    // Skip table lines and headings
    if (line.startsWith('|') || /^#{1,4}\s+/.test(line)) {
      flushGroup();
      continue;
    }
    const m = itemPattern.exec(line);
    if (m) {
      const kind = m[1] ? 'num' : m[2] ? 'alpha' : 'bullet';
      const body = m[4].trim();
      // For unordered bullets, require bold lead-in + dash/colon ("- **Tak** — ...") so normal feature lists aren't treated as choices
      if (kind === 'bullet' && !/^\*\*[^*]{1,60}\*\*(?:\s*[—–:\-]|\s*$)/.test(body)) {
        flushGroup();
        continue;
      }
      if (curKind && curKind !== kind) {
        flushGroup();
      }
      curKind = kind;
      curItems.push(body);
    } else {
      // If a continuation line belongs to the previous list item (not a new sentence/prompt), keep group open only briefly
      if (curItems.length >= 2) {
        flushGroup();
      } else {
        curKind = '';
        curItems = [];
      }
    }
  }
  flushGroup();

  const chips: QuickReplyChip[] = [];
  const seen = new Set<string>();
  const addChip = (rawFill: string) => {
    const clean = stripMdInline(rawFill).replace(/^[„"«']|[”"»'.!?]+$/g, '').trim();
    if (!clean || clean.length < 1 || clean.length > 90) return;
    const key = clean.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    chips.push({ label: truncateLabel(clean), fillText: clean });
  };

  const matchedGroup = bestGroup as { kind: string; rawItems: string[] } | null;
  if (matchedGroup) {
    for (const item of matchedGroup.rawItems) {
      // Prefer explicit leading **Bold Option** before a description separator (— / – / : / - )
      const boldLead = /^\*\*([^*]{1,80})\*\*(?:\s*[—–:\-]\s*.*)?$/.exec(item);
      if (boldLead) {
        addChip(boldLead[1]);
        continue;
      }
      // Or short text before " — " / " – " explanation
      const dashSplit = /^([^—–]{2,70}?)\s+[—–]\s+.+$/.exec(item);
      if (dashSplit) {
        addChip(dashSplit[1]);
        continue;
      }
      // Otherwise use the concise item itself if short enough to be an actual reply choice
      const plain = stripMdInline(item);
      if (plain.length <= 75) {
        addChip(plain);
      }
    }
    if (chips.length >= 2) {
      return chips;
    }
    chips.length = 0;
    seen.clear();
  }

  // 2) Explicit inline choice prompt on the last few non-empty lines:
  //    e.g. "Napisz po prostu: **test** albo **start**" or "Daj znać, co wolisz: **test poziomujący** czy **start od A1**?"
  const lastNonEmpty = tailLines.map((l) => l.trim()).filter(Boolean).slice(-4);
  for (let i = lastNonEmpty.length - 1; i >= 0; i -= 1) {
    const ln = lastNonEmpty[i];
    const m = INLINE_OR_PROMPT_RE.exec(ln);
    if (!m) continue;
    const tail = m[1];
    // Extract **bold** or `code` tokens separated by or/albo/czy/o/,
    const boldTokens = [...tail.matchAll(/\*\*([^*]{1,50})\*\*|`([^`]{1,50})`/g)].map(
      (x) => (x[1] || x[2] || '').trim(),
    );
    if (boldTokens.length >= 2 && boldTokens.length <= 4) {
      boldTokens.forEach(addChip);
      if (chips.length >= 2) return chips;
    }
  }

  return [];
}

/**
 * Build contextual tappable quick-reply chips for the latest assistant turn.
 * Priority:
 * 1) User Settings onboarding missing select options (e.g. native language)
 * 2) Choices extracted directly from the AI's latest message (in the AI's own wording/language)
 * 3) Deterministic progression-state actions (welcome test, teaching next part/exercises, exam proposal, post-revisit)
 */
export function buildContextualQuickReplies(params: {
  latestAssistantContent: string;
  userSettings: UserSettingsApiResponse | null;
  progression: ProgressionApiResponse | null;
  uiLocale: LocaleCode;
}): QuickReplyChip[] {
  const { latestAssistantContent, userSettings, progression, uiLocale } = params;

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

  // 2. Direct AI-presented choices in the latest assistant message (matches exact wording & language)
  const mdChips = extractMarkdownQuickReplies(latestAssistantContent);
  if (mdChips.length >= 2) {
    return mdChips.slice(0, 4);
  }

  // 3. Progression-state deterministic quick-reply actions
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

  // Teaching sub-phase progression shortcuts
  if (st.phase === 'active' && plan?.enable_teach_and_check) {
    const activeStep = (plan.steps || []).find((s) => s.index === plan.active_step_index);
    if (activeStep && activeStep.step_mode === 'teaching') {
      const subs = activeStep.sub_phases || [];
      const curIdx = activeStep.active_subphase_index || 1;
      const hasMoreParts = curIdx < subs.length;
      if (lang === 'pl') {
        return hasMoreParts
          ? [
              { label: `Część ${curIdx + 1} →`, fillText: 'Rozumiem, przejdźmy do następnej części' },
              { label: 'Zacznij ćwiczenia', fillText: 'Jestem gotowy na ćwiczenia' },
            ]
          : [{ label: 'Zacznij ćwiczenia →', fillText: 'Rozumiem, zacznijmy ćwiczenia' }];
      }
      if (lang === 'es') {
        return hasMoreParts
          ? [
              { label: `Parte ${curIdx + 1} →`, fillText: 'Entendido, pasemos a la siguiente parte' },
              { label: 'Empezar ejercicios', fillText: 'Estoy listo para los ejercicios' },
            ]
          : [{ label: 'Empezar ejercicios →', fillText: 'Entendido, empecemos los ejercicios' }];
      }
      return hasMoreParts
        ? [
            { label: `Part ${curIdx + 1} →`, fillText: 'Got it, let’s move to the next part' },
            { label: 'Start exercises', fillText: 'Start the exercises' },
          ]
        : [{ label: 'Start exercises →', fillText: 'Got it, let’s start the exercises' }];
    }
  }

  return [];
}
