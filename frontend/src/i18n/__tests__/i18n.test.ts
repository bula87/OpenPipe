import { describe, expect, it } from 'vitest';
import { AVAILABLE_LOCALES, LOCALE_BUNDLES, translate, useI18nStore } from '../index';
import { en, type TranslationKey } from '../locales/en';

describe('i18n', () => {
  it('defaults to English and exposes EN, PL, and ES locales', () => {
    expect(useI18nStore.getState().locale).toBe('en');
    expect(AVAILABLE_LOCALES.map((l) => l.code)).toEqual(['en', 'pl', 'es']);
  });

  it('has complete non-empty translations for every key in pl and es', () => {
    const enKeys = Object.keys(en) as TranslationKey[];
    for (const code of ['pl', 'es'] as const) {
      const dict = LOCALE_BUNDLES[code];
      for (const k of enKeys) {
        expect(dict[k], `Missing or empty key "${k}" in locale "${code}"`).toBeTruthy();
      }
    }
  });

  it('interpolates {{var}} placeholders across locales', () => {
    expect(translate('en', 'pipelines.nodesCount', { count: 16 })).toBe('16 nodes');
    expect(translate('pl', 'pipelines.nodesCount', { count: 16 })).toBe('16 węzłów');
    expect(translate('es', 'pipelines.nodesCount', { count: 16 })).toBe('16 nodos');
  });

  it('switches locale via store cleanly', () => {
    useI18nStore.getState().setLocale('pl');
    expect(useI18nStore.getState().locale).toBe('pl');
    useI18nStore.getState().setLocale('es');
    expect(useI18nStore.getState().locale).toBe('es');
    useI18nStore.getState().setLocale('en');
    expect(useI18nStore.getState().locale).toBe('en');
  });
});
