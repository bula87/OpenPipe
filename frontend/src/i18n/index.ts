import { create } from 'zustand';
import { en, type TranslationDict, type TranslationKey } from './locales/en';
import { pl } from './locales/pl';
import { es } from './locales/es';

export type LocaleCode = 'en' | 'pl' | 'es';

export interface LocaleOption {
  code: LocaleCode;
  name: string;
  nativeName: string;
  shortLabel: string;
}

export const AVAILABLE_LOCALES: LocaleOption[] = [
  { code: 'en', name: 'English', nativeName: 'English', shortLabel: 'EN' },
  { code: 'pl', name: 'Polish', nativeName: 'Polski', shortLabel: 'PL' },
  { code: 'es', name: 'Spanish', nativeName: 'Español', shortLabel: 'ES' },
];

export const LOCALE_BUNDLES: Record<LocaleCode, TranslationDict> = {
  en,
  pl,
  es,
};

const STORAGE_KEY = 'openpipe_locale';

function readInitialLocale(): LocaleCode {
  if (typeof window === 'undefined') return 'en';
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY) as LocaleCode | null;
    if (saved && saved in LOCALE_BUNDLES) {
      return saved;
    }
  } catch {
    // ignore storage access issues
  }
  return 'en';
}

export function translate(
  locale: LocaleCode,
  key: TranslationKey,
  vars?: Record<string, string | number>,
): string {
  const dict = LOCALE_BUNDLES[locale] ?? en;
  let template: string = dict[key] ?? en[key] ?? key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      template = template.replace(new RegExp(`\\{\\{\\s*${k}\\s*\\}\\}`, 'g'), String(v));
    }
  }
  return template;
}

interface I18nState {
  locale: LocaleCode;
  setLocale: (next: LocaleCode) => void;
}

export const useI18nStore = create<I18nState>((set) => ({
  locale: readInitialLocale(),
  setLocale: (next) => {
    const safe: LocaleCode = next in LOCALE_BUNDLES ? next : 'en';
    try {
      if (typeof window !== 'undefined') {
        window.localStorage.setItem(STORAGE_KEY, safe);
        document.documentElement.lang = safe;
      }
    } catch {
      // ignore storage quota errors
    }
    set({ locale: safe });
  },
}));

export function useI18n() {
  const locale = useI18nStore((s) => s.locale);
  const setLocale = useI18nStore((s) => s.setLocale);
  const t = (key: TranslationKey, vars?: Record<string, string | number>) =>
    translate(locale, key, vars);
  return { locale, setLocale, t };
}

export type { TranslationKey, TranslationDict };
