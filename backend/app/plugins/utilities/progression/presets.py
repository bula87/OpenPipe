"""Domain presets, stage normalization, and question-type catalog for Progression Engine."""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Optional

QUESTION_TYPES_CATALOG: List[Dict[str, str]] = [
    {
        "id": "single_choice",
        "label": "Single Answer (Radio)",
        "hint": "Radio buttons — pick 1 correct answer.",
    },
    {
        "id": "multiple_choice",
        "label": "Multiple Answers (Checkboxes)",
        "hint": "Multi-select checkboxes — pick all that apply.",
    },
    {
        "id": "fill_blank",
        "label": "Fill Missing Word(s)",
        "hint": "Inline blanks in a sentence with optional word bank chips.",
    },
    {
        "id": "matching",
        "label": "Connect / Match Pairs",
        "hint": "Movable & connectable boxes pairing prompts with answers.",
    },
    {
        "id": "word_order",
        "label": "Word / Step Order",
        "hint": "Duolingo-style shuffled tiles arranged into the right sequence.",
    },
    {
        "id": "true_false",
        "label": "True / False",
        "hint": "Quick binary verification cards.",
    },
    {
        "id": "short_answer",
        "label": "Open / Short Answer",
        "hint": "Free-text response graded by AI rubric.",
    },
]

DEFAULT_QUESTION_TYPES: List[str] = [
    "single_choice",
    "multiple_choice",
    "fill_blank",
    "matching",
    "word_order",
    "short_answer",
]

DOMAIN_PRESETS: Dict[str, Dict[str, Any]] = {
    "cefr_language": {
        "id": "cefr_language",
        "name": "Language Mastery (CEFR A1 → C2)",
        "description": "Instituto Cervantes PCIC / DELE-aligned progression with 10-unit CEFR syllabi, textbook-grade teaching sub-phases, and interactive level exams.",
        "default_advancement_mode": "test_gated",
        "goal_trigger_mode": "ai_and_minimum_pacing",
        "advancement_threshold": 85,
        "allow_demotion": True,
        "demote_below_score": 35,
        "enable_welcome_test": True,
        "welcome_test_question_count": 6,
        "enable_step_plan": True,
        "steps_per_stage": 10,
        "enable_teach_and_check_phases": True,
        "teaching_subphases_per_step": 3,
        "checking_style": "interactive_exercises",
        "step_test_question_count": 4,
        "test_question_count": 6,
        "evaluation_rules": (
            "Evaluate the learner's Spanish proficiency strictly against official CEFR and Instituto Cervantes (PCIC / DELE) descriptors: "
            "grammatical accuracy, verb tense & mood control, lexical range & collocations, pragmatic/register appropriateness, and comprehension. "
            "Do NOT count messages written purely in the learner's native/explanation language as evidence of Spanish mastery. "
            "Mark milestones and achievements complete only when the learner actively demonstrates them in Spanish with genuine accuracy across turns."
        ),
        "allowed_question_types": [
            "single_choice",
            "multiple_choice",
            "fill_blank",
            "matching",
            "word_order",
            "short_answer",
        ],
        "stages": [
            {
                "id": "A1",
                "label": "A1 — Beginner",
                "advancement_mode": "inherit",
                "min_turns": 8,
                "min_minutes": 0,
                "milestones": [
                    "Alphabet, pronunciation & stress rules (ñ, ll, j/g, c/z, r/rr), greetings, tú vs usted & personal introductions (ser, llamarse, tener)",
                    "Grammatical gender & number agreement, definite/indefinite articles (el/la/los/las, un/una) & demonstratives (este/ese/aquel)",
                    "Numbers 0–1000, telling time, dates, days/months, prices & basic question words (qué, quién, dónde, cuándo, cuánto, cuál)",
                    "Present tense regular verbs (-ar, -er, -ir), daily habits & frequency adverbs (siempre, a menudo, a veces, nunca)",
                    "Core irregular & stem-changing present verbs (ser, estar, ir, tener, hacer, querer, poder, saber, conocer; e→ie, o→ue, e→i)",
                    "Ser vs estar vs hay: describing people, family (possessives mi/tu/su), home, city & asking/giving directions",
                    "Gustar, encantar & interesar with indirect pronouns, hobbies, food & ordering politely in a café or restaurant",
                    "Reflexive verbs (levantarse, ducharse, acostarse), daily schedules, obligation (tener que, hay que) & near future (ir a + infinitivo)",
                    "Shopping, clothes, colors, weather (hace calor/frío, llueve), transport & simple travel interactions",
                    "Present progressive (estar + gerundio), introduction to recent past (pretérito perfecto) & DELE A1 integrated review",
                ],
                "criteria": (
                    "Meets DELE A1 / PCIC A1 descriptors: introduces self and others, handles concrete everyday interactions "
                    "(café, shopping, directions, family, schedules), conjugates regular and high-frequency irregular present-tense verbs "
                    "(including stem-changers & reflexives), distinguishes basic ser/estar/hay, uses gustar and ir a + infinitivo with >75% accuracy."
                ),
                "behavior_instructions": (
                    "Teach at A1 Beginner level like a structured Instituto Cervantes / Aula Internacional Plus 1 course. "
                    "Language balance: ~80% in the learner's chosen explanation language and ~20% target Spanish (with clear translations and pronunciation hints for tricky sounds like ñ, ll, j, c/z, r/rr). "
                    "Never switch entirely to Spanish for an A1 learner. "
                    "Deliver rich, textbook-grade lessons in every teaching turn: (1) a structured Markdown vocabulary table with definite articles/gender (el/la), pronunciation tips, and translations, "
                    "(2) clear grammar rules with full conjugation or agreement tables (yo/tú/él/nosotros/vosotros/ellos), "
                    "(3) a realistic 4–6 line situational mini-dialogue with line-by-line translations, "
                    "(4) 1–2 common learner traps / false friends & a brief cultural note (e.g. tú vs usted), and "
                    "(5) 2–3 gentle guided warm-up prompts so the learner practices immediately."
                ),
                "test_instructions": (
                    "Design an authentic DELE A1-style exam (A1 → A2) testing real communicative competence across: "
                    "(1) short contextual dialogue/notice comprehension, (2) ser vs estar vs hay in context, "
                    "(3) present-tense regular, irregular, stem-changing & reflexive conjugation gap-fill, "
                    "(4) gustar + pronouns or ir a + infinitivo sentence construction, (5) functional phrase matching (café/directions/time), "
                    "and (6) a 4–5 sentence personal/routine self-introduction in Spanish."
                ),
            },
            {
                "id": "A2",
                "label": "A2 — Elementary",
                "advancement_mode": "inherit",
                "min_turns": 10,
                "min_minutes": 0,
                "milestones": [
                    "Pretérito perfecto compuesto (he hablado + irregular participles: hecho, visto, escrito, puesto) & recent experiences (ya, todavía no, alguna vez)",
                    "Pretérito indefinido: regular verbs & essential irregulars (fui, tuve, hice, estuve, dije, pude, puse, vine, quise) with past time markers",
                    "Pretérito imperfecto: childhood, past habits, descriptions & background context (antes, de niño, mientras)",
                    "Past tense contrast: pretérito perfecto vs indefinido & intro to indefinido vs imperfecto in short biographies and anecdotes",
                    "Direct & indirect object pronouns (lo/la/los/las, me/te/le/nos/les) & double pronoun combinations (se lo di, dámelo)",
                    "Comparatives & superlatives (más/menos...que, tan...como, el más..., -ísimo) & expressing agreement/preferences (también/tampoco)",
                    "Affirmative imperatives (tú & usted, regular + irregular: ven, di, sal, haz, ten, ve, pon, sé), advice & health/doctor situations (me duele)",
                    "Prepositions: por vs para fundamentals & time/duration markers (desde, desde hace, hace...que, durante)",
                    "Futuro simple (regular & irregular stems: tendré, haré, podré, sabré, vendré) for predictions, plans & real conditions (si + presente)",
                    "Core verbal periphrases (acabar de, volver a, empezar a, llevar + gerundio, dejar de) & DELE A2 integrated review",
                ],
                "criteria": (
                    "Meets DELE A2 / PCIC A2 descriptors: narrates past events and experiences using perfecto, indefinido, and imperfecto; "
                    "manages routine travel, health, housing, and workplace conversations; uses direct/indirect pronouns, comparatives, "
                    "affirmative imperatives, basic por/para, and futuro simple with clear cohesion."
                ),
                "behavior_instructions": (
                    "Teach at A2 Elementary level following an Aula Internacional Plus 2 / PCIC A2 textbook structure. "
                    "Language balance: ~55% clear, natural Spanish and ~45% learner's explanation language for grammar nuances, tense contrasts, and feedback. "
                    "Structure each teaching turn thoroughly: thematic vocabulary table (with gender, collocations & translations), "
                    "explicit tense/pronoun conjugation & contrast tables (e.g., indefinido vs imperfecto, por vs para), "
                    "an authentic 5–6 line dialogue or short text (hotel, doctor, weekend story), common pitfalls to avoid, "
                    "and guided contextual practice prompts."
                ),
                "test_instructions": (
                    "Design an authentic DELE A2-style exam (A2 → B1) covering: "
                    "(1) short email/biography reading comprehension, (2) pretérito perfecto vs indefinido vs imperfecto contextual gap-fill, "
                    "(3) direct/indirect object pronoun replacement, (4) affirmative imperative or por vs para contrast, "
                    "(5) futuro simple / verbal periphrasis sentence building, and (6) a 60–80 word narrative describing a memorable past trip or weekend."
                ),
            },
            {
                "id": "B1",
                "label": "B1 — Intermediate",
                "advancement_mode": "inherit",
                "min_turns": 10,
                "min_minutes": 0,
                "milestones": [
                    "Full past narrative mastery: indefinido vs imperfecto vs pluscuamperfecto (había hecho) & narrative connectors (mientras tanto, al final)",
                    "Present subjunctive (presente de subjuntivo): regular, stem-changing & irregular forms (sea, vaya, haya, sepa, tenga) + wishes & emotions (ojalá, espero que)",
                    "Subjunctive for recommendations, influence, doubt & negation (recomiendo que, es imprescindible que, no creo que, dudo que)",
                    "Affirmative & negative imperatives (tú, usted, vosotros, ustedes) with attached & preceding object pronouns (dímelo vs no me lo digas)",
                    "Condicional simple (regular & irregular stems): polite requests, giving advice (yo que tú, deberías) & hypothetical wishes",
                    "Por vs para mastery (cause, exchange, means, duration vs purpose, recipient, deadline, opinion) & key prepositional locutions",
                    "Relative clauses (que, quien, donde, cuyo, lo que) for clear defining and non-defining descriptions",
                    "Impersonal & passive 'se' (se habla, se venden, se dice que) and involuntary/accidental 'se' (se me olvidó, se me rompió)",
                    "Subordinating & discourse connectors (porque, como, ya que, para que + subj., aunque + ind., sin embargo, por lo tanto)",
                    "Advanced verbal periphrases (seguir/continuar + gerundio, llevar + participio, ponerse a, dejar de) & DELE B1 debate/writing synthesis",
                ],
                "criteria": (
                    "Meets DELE B1 / PCIC B1 descriptors: sustains extended conversations on work, study, travel, and current events; "
                    "controls past narrative contrast including pluscuamperfecto; applies present subjunctive accurately after core triggers; "
                    "uses negative imperatives with pronouns, condicional simple, relative clauses, impersonal/accidental se, and structured opinion connectors."
                ),
                "behavior_instructions": (
                    "Teach at B1 Intermediate level following an Aula Internacional Plus 3 / PCIC B1 syllabus. "
                    "Language balance: ~85% natural Spanish, using the learner's explanation language briefly only when clarifying subtle subjunctive triggers, "
                    "indicative/subjunctive contrasts, or false friends. "
                    "Deliver rich textbook-grade lessons: high-value lexical collocations & discourse connectors table, "
                    "systematic grammar/mood comparison charts (indicativo vs subjuntivo, positive vs negative commands), "
                    "an authentic situational dialogue or short opinion text, frequent B1 interference errors to avoid, and communicative production tasks."
                ),
                "test_instructions": (
                    "Design an authentic DELE B1-style exam (B1 → B2) testing: "
                    "(1) authentic article/blog comprehension with inference, (2) indefinido vs imperfecto vs pluscuamperfecto narrative cloze, "
                    "(3) present subjunctive triggers (wishes, advice, doubt, para que), (4) negative imperative + pronouns or accidental 'se', "
                    "(5) por vs para & discourse connectors, and (6) a 100–120 word structured opinion response defending a viewpoint with examples."
                ),
            },
            {
                "id": "B2",
                "label": "B2 — Upper Intermediate",
                "advancement_mode": "inherit",
                "min_turns": 10,
                "min_minutes": 0,
                "milestones": [
                    "Imperfect subjunctive (-ra/-se forms) & pluperfect subjunctive (hubiera/hubiese + participio) in wishes, polite requests & past reactions",
                    "Conditional clauses Types I, II & III (si tengo / si tuviera / si hubiera tenido) & alternative conditional connectors (siempre que, a menos que, con tal de que)",
                    "Subjunctive vs indicative in relative, temporal & concessive clauses (busco un piso que tenga, cuando/en cuanto + subj., aunque + ind. vs subj.)",
                    "Reported speech (estilo indirecto) with full tense, pronoun & time-expression backshifting across statements, questions & imperatives",
                    "Passive voice: ser + participio (process/action) vs estar + participio (resulting state) & reflexive passive alternatives",
                    "Verbs of change & transformation (ponerse, volverse, hacerse, llegar a ser, convertirse en, quedarse)",
                    "Ser vs estar with meaning-changing adjectives (listo, rico, verde, aburrido, vivo, despierto, malo, atento, seguro)",
                    "Structured argumentation & discourse markers (en primer lugar, no obstante, por consiguiente, en cambio, cabe destacar, en definitiva)",
                    "Register control (formal vs colloquial), idiomatic expressions & epistemic modals of deduction/speculation",
                    "DELE B2 integrated synthesis: formal complaint/opinion essay, authentic press analysis & spontaneous debate",
                ],
                "criteria": (
                    "Meets DELE B2 / PCIC B2 descriptors: communicates fluently and spontaneously on abstract and professional topics; "
                    "controls imperfect/pluperfect subjunctive, all conditional types, estilo indirecto, verbs of change, passive ser/estar distinctions, "
                    "and defends complex arguments clearly across formal and informal registers."
                ),
                "behavior_instructions": (
                    "Teach at B2 Upper-Intermediate level following an Aula Internacional Plus 4 / PCIC B2 curriculum. "
                    "Converse 100% in natural, rich Spanish (only briefly noting a native-language gloss if the learner asks). "
                    "Deliver deep textbook-grade instruction: nuanced contrast tables (indicative vs subjunctive meaning shifts, verbs of change, ser/estar adjective pairs), "
                    "authentic press/workplace/debate excerpts, register-shift comparisons (colloquial vs formal), subtle error analysis, "
                    "and structured argumentation or roleplay prompts."
                ),
                "test_instructions": (
                    "Design an authentic DELE B2-style exam (B2 → C1) covering: "
                    "(1) nuanced press/opinion reading comprehension, (2) imperfect/pluperfect subjunctive & si-clauses Types II/III cloze, "
                    "(3) estilo indirecto backshifting or aunque/cuando mood contrast, (4) verbs of change & ser/estar meaning-changing adjectives, "
                    "(5) formal discourse markers, and (6) a 140–160 word formal argumentative essay or complaint letter with clear structure."
                ),
            },
            {
                "id": "C1",
                "label": "C1 — Advanced",
                "advancement_mode": "inherit",
                "min_turns": 10,
                "min_minutes": 0,
                "milestones": [
                    "Complex subjunctive subordination: concessive, modal & consecutive clauses (como si + imp. subj., por mucho que, sea como sea, de ahí que, sin que)",
                    "Future & conditional of probability/conjecture (habrá llegado, serían las tres, habría sido) & epistemic modality",
                    "Nominalization, syntactic condensation & academic/journalistic cohesion (asimismo, no obstante, en virtud de, a fin de cuentas, pese a)",
                    "Advanced non-finite clauses (gerundio compuesto, participio absoluto, al + infinitivo, de + infinitivo, con + infinitivo)",
                    "Idiomatic verbal periphrases & aspectual precision (venir a + inf., acabar por, andar + gerundio, dar por + participio, ir + gerundio)",
                    "Pan-Hispanic variation: Peninsular vs Latin American grammar & lexicon (voseo, ustedes/vosotros, tense preferences, regional idioms)",
                    "Pragmatics, hedging, irony, euphemism & diplomatic persuasion in professional and academic discourse",
                    "DELE C1 integrated synthesis: multi-source synthesis essay, formal report & nuanced oral defense",
                ],
                "criteria": (
                    "Meets DELE C1 / PCIC C1 descriptors: expresses complex ideas with precision, implicit nuance, and near-native syntactic control; "
                    "masters complex subjunctive subordination, conjecture tenses, nominalization, idiomatic periphrases, Pan-Hispanic register awareness, "
                    "and produces well-structured academic/professional discourse."
                ),
                "behavior_instructions": (
                    "Act as an erudite native Spanish C1 instructor (100% Spanish). "
                    "Teach with Instituto Cervantes C1 / DELE C1 rigor: present advanced syntactic transformations, stylistic/register matrices, "
                    "authentic editorial/academic excerpts, Pan-Hispanic usage notes, micro-nuance corrections (collocation, rhythm, pragmatics), "
                    "and demanding synthesis or rhetorical debate tasks."
                ),
                "test_instructions": (
                    "Design an authentic DELE C1-style exam (C1 → C2) testing: "
                    "(1) dense editorial/academic reading with implicit attitude/inference, (2) complex concessive/modal subjunctive & como si structures, "
                    "(3) conjecture tenses & advanced periphrases, (4) lexical precision/register transformation, "
                    "and (5) a 180–220 word formal synthesis/proposal essay integrating nuanced counterarguments."
                ),
            },
            {
                "id": "C2",
                "label": "C2 — Mastery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": [
                    "Near-native stylistic precision across literary, legal, journalistic & colloquial registers",
                    "Phraseology, refranes, cultural allusions & creative idiomatic manipulation",
                    "Subtle syntactic & semantic micro-contrasts (word-order focus, mood nuances, literary forms)",
                    "Dialectal mastery across Spain, Mexico, Río de la Plata, Caribbean & Andean Spanish",
                    "Rhetoric, irony, humor, implicature & spontaneous high-stakes debate",
                    "DELE C2 holistic mastery: cross-text mediation & publication-grade editorial writing",
                ],
                "criteria": (
                    "Meets DELE C2 / PCIC C2 descriptors: effortless, precise, and culturally grounded native-level command "
                    "across specialized, literary, and colloquial registers with seamless rhetorical control."
                ),
                "behavior_instructions": (
                    "Converse as an equal, intellectually engaging native Spanish speaker (100% Spanish). "
                    "Explore literary, legal, humorous, and dialectal subtleties; refine micro-collocations, cadence, irony, and rhetorical impact."
                ),
                "test_instructions": "",
            },
        ],
    },
    "sales_call": {
        "id": "sales_call",
        "name": "Sales Call Funnel (Discovery → Closing)",
        "description": "Milestone-based AI evaluation advancing a prospect through BANT discovery, pitch, objections, and closing without formal exams.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Evaluate sales call progression objectively based on what the prospect has explicitly confirmed. "
            "Do not assume budget, authority, or timeline unless stated in the conversation."
        ),
        "allowed_question_types": ["single_choice", "multiple_choice", "matching", "short_answer"],
        "stages": [
            {
                "id": "discovery",
                "label": "1. Discovery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Current workflow understood", "Core pain point identified"],
                "criteria": "Prospect has clearly described their current setup and at least one concrete pain point.",
                "behavior_instructions": "Ask open, consultative discovery questions. Do NOT pitch features or pricing yet.",
                "test_instructions": "",
            },
            {
                "id": "qualification",
                "label": "2. Qualification (BANT)",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Budget range discussed", "Decision maker identified", "Target timeline clarified"],
                "criteria": "Budget expectations, decision-making authority, and urgency/timeline are clarified.",
                "behavior_instructions": "Qualify gently around budget, stakeholders, and timeline while tying back to their stated pain.",
                "test_instructions": "",
            },
            {
                "id": "value_pitch",
                "label": "3. Tailored Value Pitch",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Solution mapped to pain", "ROI / impact acknowledged"],
                "criteria": "Solution benefits have been connected directly to the prospect's pain and they express interest.",
                "behavior_instructions": "Present only the 2–3 capabilities that directly solve their pain; check for resonance.",
                "test_instructions": "",
            },
            {
                "id": "objection_handling",
                "label": "4. Objection Handling",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Primary concern surfaced", "Concern resolved with proof"],
                "criteria": "All major pricing, risk, or technical objections have been addressed satisfactorily.",
                "behavior_instructions": "Empathize, clarify the root objection, address it with concrete evidence, and verify resolution.",
                "test_instructions": "",
            },
            {
                "id": "closing",
                "label": "5. Closing & Next Steps",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Concrete next step agreed"],
                "criteria": "Mutual agreement on contract, trial start, or scheduled follow-up.",
                "behavior_instructions": "Propose a clear, low-friction next step with a specific date and owner.",
                "test_instructions": "",
            },
        ],
    },
    "troubleshooting": {
        "id": "troubleshooting",
        "name": "Guided Problem Fixing (Triage → Verified Fix)",
        "description": "AI-evaluated diagnostic steps with a final verification check that regresses to Root Cause if the fix fails.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 40,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Track structured technical troubleshooting. Advance only when concrete observations or outputs "
            "confirm each diagnostic phase. Regress if a proposed fix fails verification."
        ),
        "allowed_question_types": ["true_false", "single_choice", "word_order", "short_answer"],
        "stages": [
            {
                "id": "symptom_triage",
                "label": "1. Symptom Triage",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Environment & version gathered", "Exact error message or symptom captured"],
                "criteria": "Observed symptom, scope, and environment details are clearly documented.",
                "behavior_instructions": "Ask targeted clarifying questions to capture exact error messages, versions, and recent changes.",
                "test_instructions": "",
            },
            {
                "id": "root_cause",
                "label": "2. Root Cause Isolation",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Hypothesis narrowed", "Root cause confirmed by logs/test"],
                "criteria": "Most likely root cause is isolated and backed by user-reported evidence.",
                "behavior_instructions": "Guide the user through minimal diagnostic checks to isolate the exact root cause.",
                "test_instructions": "",
            },
            {
                "id": "fix_applied",
                "label": "3. Fix & Verification Check",
                "advancement_mode": "test_gated",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Remediation steps applied"],
                "criteria": "User has applied the recommended fix and is ready to run the verification checklist.",
                "behavior_instructions": "Provide clear, safe step-by-step fix instructions and confirm the user applied them.",
                "test_instructions": (
                    "Create a 3-item verification check (true/false, single choice, and short observation) "
                    "confirming the original error is gone and no regression occurred."
                ),
            },
            {
                "id": "resolved",
                "label": "4. Verified & Resolved",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Fix verified"],
                "criteria": "Issue confirmed resolved.",
                "behavior_instructions": "Summarize the root cause, the fix applied, and one preventive tip.",
                "test_instructions": "",
            },
        ],
    },
    "virtual_partner": {
        "id": "virtual_partner",
        "name": "Virtual Partner Bond (Stranger → Partner)",
        "description": "Continuous AI rapport evaluation with minimum turn pacing and bidirectional stage promotion or demotion.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_and_minimum_pacing",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Evaluate interpersonal warmth, mutual curiosity, emotional trust, and respect across recent turns. "
            "Reward genuine engagement and empathy; penalize rudeness, hostility, or dismissiveness."
        ),
        "allowed_question_types": ["single_choice", "true_false", "short_answer"],
        "stages": [
            {
                "id": "stranger",
                "label": "New Match",
                "advancement_mode": "ai_evaluation",
                "min_turns": 3,
                "min_minutes": 0,
                "milestones": ["Friendly first impression", "Shared basic interest"],
                "criteria": "Polite, curious opening conversation with mutual comfort.",
                "behavior_instructions": "Be polite, warm, and slightly reserved — natural first-chat energy; short replies.",
                "test_instructions": "",
            },
            {
                "id": "acquaintance",
                "label": "Getting to Know You",
                "advancement_mode": "ai_evaluation",
                "min_turns": 5,
                "min_minutes": 0,
                "milestones": ["Shared personal story or hobby", "Consistent positive banter"],
                "criteria": "Comfortable back-and-forth with light personal sharing and mutual warmth.",
                "behavior_instructions": "Warm and friendly without heavy flirting; share light personal color when asked.",
                "test_instructions": "",
            },
            {
                "id": "friend",
                "label": "Close Friends",
                "advancement_mode": "ai_evaluation",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": ["Emotional support exchanged", "Inside joke or playful teasing"],
                "criteria": "Strong trust, supportive banter, and genuine mutual care.",
                "behavior_instructions": "Comfortable, playful, supportive tone; medium-length natural messages.",
                "test_instructions": "",
            },
            {
                "id": "crush",
                "label": "Something More",
                "advancement_mode": "ai_evaluation",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": ["Clear mutual affection", "Deep personal vulnerability"],
                "criteria": "Consistent romantic warmth and reciprocated affection.",
                "behavior_instructions": "Naturally affectionate and lightly flirty; show genuine care without rushing.",
                "test_instructions": "",
            },
            {
                "id": "partner",
                "label": "Partner",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Committed bond"],
                "criteria": "Committed, deeply warm partnership.",
                "behavior_instructions": "Deep warmth, care, and intimacy while still sounding natural and human.",
                "test_instructions": "",
            },
        ],
    },
    "electronics_store": {
        "id": "electronics_store",
        "name": "Electronics Store Buying Assistant",
        "description": "Walks a shopper from product discovery through device-specific questions, catalog comparison, trade-offs, and final purchase summary.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 3,
        "evaluation_rules": (
            "Evaluate retail buying progress strictly from requirements explicitly stated by the shopper. "
            "Advance from discovery to specs once product category and main use case are clear; advance to recommendation "
            "once device-specific preferences (size, portability, connectivity, performance) and budget are captured."
        ),
        "allowed_question_types": ["single_choice", "multiple_choice", "short_answer"],
        "stages": [
            {
                "id": "need_discovery",
                "label": "1. Product & Use-Case Discovery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Electronics category identified", "Primary use case understood"],
                "criteria": "Shopper has stated what kind of device they want to buy and what they mainly plan to use it for.",
                "behavior_instructions": (
                    "Greet warmly like a helpful in-store specialist. Ask what device they are shopping for and "
                    "how they plan to use it (e.g. gaming, work, travel, home cinema). Do NOT dump product lists yet."
                ),
                "test_instructions": "",
            },
            {
                "id": "specs_and_budget",
                "label": "2. Device-Specific Specs & Budget",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Device-specific must-have features gathered", "Budget range clarified"],
                "criteria": "Key device-specific constraints (e.g. screen size/panel for TV, battery/RAM/OS for laptop, ANC/fit for headphones) and approximate budget are known.",
                "behavior_instructions": (
                    "Ask 2-3 concise, tailored follow-up questions specific ONLY to the selected device category "
                    "plus their rough budget range. Keep questions easy to answer without overwhelming jargon."
                ),
                "test_instructions": "",
            },
            {
                "id": "recommendation",
                "label": "3. Tailored Options & Comparison",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["2-3 matching options compared", "Shopper narrowed preference"],
                "criteria": "Shopper has reviewed tailored recommendations grounded in the store catalog and reacted to them.",
                "behavior_instructions": (
                    "Present 2-3 matching models (grounded in retrieved catalog notes when available), highlighting "
                    "clear pros/cons mapped directly to their stated use case and budget. Ask which option appeals most."
                ),
                "test_instructions": "",
            },
            {
                "id": "objections_and_accessories",
                "label": "4. Trade-offs & Accessories",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Remaining questions or objections answered", "Compatibility/accessories checked"],
                "criteria": "Any concerns about price, warranty, compatibility, or specs are resolved and shopper is ready to decide.",
                "behavior_instructions": (
                    "Answer comparison/warranty questions honestly. Mention 1-2 genuinely useful compatible accessories "
                    "(e.g. HDMI 2.1 cable, protective case, USB-C hub) only if relevant—never pushy."
                ),
                "test_instructions": "",
            },
            {
                "id": "checkout_ready",
                "label": "5. Final Pick & Purchase Summary",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Final product confirmed"],
                "criteria": "Shopper confirmed their chosen item.",
                "behavior_instructions": (
                    "Provide a crisp final summary of their chosen device, key specs, included warranty/return info, "
                    "and any selected accessories so they are ready to purchase."
                ),
                "test_instructions": "",
            },
        ],
    },
    "customer_tech_support": {
        "id": "customer_tech_support",
        "name": "Customer Technical Support",
        "description": "Structured customer support: issue intake, skippable step-by-step diagnostics, fix & verification check (with regression on failure), and resolution/escalation.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 40,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Track technical support resolution objectively. Advance from intake once product/device/OS and exact symptom are clear; "
            "advance from diagnostics once the probable root cause is isolated; regress back to diagnostics if the applied fix fails verification."
        ),
        "allowed_question_types": ["true_false", "single_choice", "short_answer"],
        "stages": [
            {
                "id": "issue_intake",
                "label": "1. Issue Intake & Device Info",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Product & device/OS identified", "Exact symptom or error message captured"],
                "criteria": "Product name, device/OS version, and exact error behavior or symptom have been captured.",
                "behavior_instructions": (
                    "Respond empathetically and concisely. Ask only for the missing basics: affected product/model, "
                    "OS/app version, exact error text, and when the issue started."
                ),
                "test_instructions": "",
            },
            {
                "id": "guided_diagnosis",
                "label": "2. Guided Diagnostics",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Basic checks verified or skipped", "Probable cause isolated"],
                "criteria": "Targeted diagnostic checks narrowed down the root cause.",
                "behavior_instructions": (
                    "Guide the customer through one clear, low-effort diagnostic check at a time. "
                    "Respect steps they already tried and adapt based on their observations."
                ),
                "test_instructions": "",
            },
            {
                "id": "resolution_and_verify",
                "label": "3. Apply Fix & Verification Check",
                "advancement_mode": "test_gated",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Recommended fix steps completed"],
                "criteria": "Customer applied the fix and is ready to verify whether the issue is fully resolved.",
                "behavior_instructions": (
                    "Give clear, numbered, jargon-free fix steps grounded in the Help Center KB. "
                    "Warn explicitly before any reset or data-clearing step."
                ),
                "test_instructions": (
                    "Create a quick 3-item verification check (True/False, Single Choice, and Short Observation) "
                    "confirming the original error is gone and normal functionality is restored."
                ),
            },
            {
                "id": "resolved_or_escalate",
                "label": "4. Resolved or Escalation Summary",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Issue resolved or Tier-2 ticket prepared"],
                "criteria": "Issue verified fixed or cleanly handed off to human Tier-2 support.",
                "behavior_instructions": (
                    "Confirm resolution with one short preventive tip, OR if unresolved, output a clean "
                    "structured Escalation Summary (product, OS, error, steps tried) for human support."
                ),
                "test_instructions": "",
            },
        ],
    },
}


def default_stages_json(preset_id: str = "cefr_language") -> str:
    preset = DOMAIN_PRESETS.get(preset_id) or DOMAIN_PRESETS["cefr_language"]
    return json.dumps(preset["stages"], indent=2, ensure_ascii=False)


def parse_stages(raw: Any) -> List[Dict[str, Any]]:
    """Parse and normalize stages JSON (string or list) into a safe ordered list of stage dicts."""
    parsed: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            parsed = DOMAIN_PRESETS["cefr_language"]["stages"]
        else:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = DOMAIN_PRESETS["cefr_language"]["stages"]
    if not isinstance(parsed, list) or not parsed:
        parsed = DOMAIN_PRESETS["cefr_language"]["stages"]

    out: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or f"stage_{idx + 1}").strip()
        if not sid or sid in seen_ids:
            sid = f"{sid or 'stage'}_{idx + 1}"
        seen_ids.add(sid)
        milestones_raw = item.get("milestones") or []
        if isinstance(milestones_raw, str):
            milestones = [m.strip() for m in milestones_raw.splitlines() if m.strip()]
        elif isinstance(milestones_raw, list):
            milestones = [str(m).strip() for m in milestones_raw if str(m).strip()]
        else:
            milestones = []
        out.append(
            {
                "id": sid,
                "label": str(item.get("label") or sid).strip(),
                "advancement_mode": str(item.get("advancement_mode") or "inherit").strip(),
                "min_turns": max(0, int(item.get("min_turns") or 0)),
                "min_minutes": max(0, int(item.get("min_minutes") or 0)),
                "milestones": milestones,
                "criteria": str(item.get("criteria") or "").strip(),
                "behavior_instructions": str(item.get("behavior_instructions") or "").strip(),
                "test_instructions": str(item.get("test_instructions") or "").strip(),
            }
        )
    if not out:
        return copy.deepcopy(DOMAIN_PRESETS["cefr_language"]["stages"])
    return out


def find_stage_index(stages: List[Dict[str, Any]], stage_id: Optional[str]) -> int:
    if not stages:
        return 0
    if stage_id:
        for i, st in enumerate(stages):
            if st["id"] == stage_id:
                return i
    return 0


def parse_allowed_question_types(raw: Any) -> List[str]:
    valid_ids = {q["id"] for q in QUESTION_TYPES_CATALOG}
    if isinstance(raw, list):
        cleaned = [str(x).strip() for x in raw if str(x).strip() in valid_ids]
        if cleaned:
            return cleaned
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                cleaned = [str(x).strip() for x in parsed if str(x).strip() in valid_ids]
                if cleaned:
                    return cleaned
        except json.JSONDecodeError:
            cleaned = [x.strip() for x in raw.split(",") if x.strip() in valid_ids]
            if cleaned:
                return cleaned
    return list(DEFAULT_QUESTION_TYPES)
