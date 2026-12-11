import React from 'react';
import { Globe } from 'lucide-react';
import { AVAILABLE_LOCALES, useI18n, type LocaleCode } from '../i18n';

interface LanguageSwitcherProps {
  compact?: boolean;
}

export const LanguageSwitcher: React.FC<LanguageSwitcherProps> = ({ compact = false }) => {
  const { locale, setLocale, t } = useI18n();

  if (compact) {
    return (
      <label className="relative inline-flex items-center" title={t('common.language')}>
        <span className="sr-only">{t('common.language')}</span>
        <select
          aria-label={t('common.language')}
          value={locale}
          onChange={(e) => setLocale(e.target.value as LocaleCode)}
          className="appearance-none cursor-pointer rounded-xl border border-[#EAE4DA] bg-white hover:border-[#F7945E] px-2 py-1 text-[11px] font-bold text-[#3C3A36] focus:outline-none focus:border-[#F7945E] shadow-card"
        >
          {AVAILABLE_LOCALES.map((opt) => (
            <option key={opt.code} value={opt.code}>
              {opt.shortLabel}
            </option>
          ))}
        </select>
      </label>
    );
  }

  return (
    <label className="flex items-center gap-1.5 rounded-xl border border-[#EAE4DA] bg-white hover:border-[#F7945E] px-2.5 py-1.5 text-xs text-[#54514B] transition-colors cursor-pointer">
      <Globe className="w-3.5 h-3.5 text-[#E57A42] shrink-0" />
      <span className="sr-only">{t('common.language')}</span>
      <select
        aria-label={t('common.language')}
        value={locale}
        onChange={(e) => setLocale(e.target.value as LocaleCode)}
        className="bg-transparent text-xs font-medium text-[#1E1D1B] focus:outline-none cursor-pointer flex-1 min-w-0"
      >
        {AVAILABLE_LOCALES.map((opt) => (
          <option key={opt.code} value={opt.code}>
            {opt.nativeName} ({opt.shortLabel})
          </option>
        ))}
      </select>
    </label>
  );
};
