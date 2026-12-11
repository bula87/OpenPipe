import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Globe } from 'lucide-react';
import { AVAILABLE_LOCALES, useI18n, type LocaleCode } from '../i18n';

interface LanguageSwitcherProps {
  compact?: boolean;
}

export const LanguageSwitcher: React.FC<LanguageSwitcherProps> = ({ compact = false }) => {
  const { locale, setLocale, t } = useI18n();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const current = AVAILABLE_LOCALES.find((opt) => opt.code === locale) ?? AVAILABLE_LOCALES[0];

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const handleSelect = (code: LocaleCode) => {
    setLocale(code);
    setOpen(false);
    triggerRef.current?.focus();
  };

  return (
    <div ref={containerRef} className={`relative ${compact ? 'inline-block' : 'w-full'}`}>
      {compact ? (
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen((prev) => !prev)}
          aria-label={t('common.language')}
          aria-haspopup="listbox"
          aria-expanded={open}
          title={t('common.language')}
          className={`inline-flex items-center gap-1 rounded-xl border bg-white px-2.5 py-1 text-[11px] font-bold text-[#1E1D1B] shadow-card transition-all cursor-pointer ${
            open
              ? 'border-[#F7945E] ring-2 ring-[#F7945E]/20'
              : 'border-[#EAE4DA] hover:border-[#F7945E]'
          }`}
        >
          <Globe className="w-3 h-3 text-[#E57A42] shrink-0" />
          <span>{current.shortLabel}</span>
          <ChevronDown
            className={`w-3 h-3 text-[#7A746B] transition-transform duration-150 ${open ? 'rotate-180' : ''}`}
          />
        </button>
      ) : (
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen((prev) => !prev)}
          aria-label={t('common.language')}
          aria-haspopup="listbox"
          aria-expanded={open}
          className={`w-full flex items-center justify-between gap-2 rounded-2xl border bg-white px-3 py-2 text-xs shadow-card transition-all cursor-pointer ${
            open
              ? 'border-[#F7945E] ring-2 ring-[#F7945E]/20'
              : 'border-[#EAE4DA] hover:border-[#F7945E]'
          }`}
        >
          <span className="flex items-center gap-2 min-w-0">
            <span className="w-6 h-6 rounded-lg bg-[#FFF4ED] border border-[#FCCCA9]/60 flex items-center justify-center shrink-0">
              <Globe className="w-3.5 h-3.5 text-[#E57A42]" />
            </span>
            <span className="font-semibold text-[#1E1D1B] truncate">{current.nativeName}</span>
          </span>
          <span className="flex items-center gap-1.5 shrink-0">
            <span className="text-[10px] font-bold tracking-wide text-[#E57A42] bg-[#FFF4ED] border border-[#FCCCA9]/70 px-1.5 py-0.5 rounded-md">
              {current.shortLabel}
            </span>
            <ChevronDown
              className={`w-3.5 h-3.5 text-[#7A746B] transition-transform duration-150 ${
                open ? 'rotate-180 text-[#E57A42]' : ''
              }`}
            />
          </span>
        </button>
      )}

      {open && (
        <div
          role="listbox"
          aria-label={t('common.language')}
          className={`absolute z-50 rounded-2xl border border-[#EAE4DA] bg-white p-1.5 shadow-xl ${
            compact
              ? 'top-full mt-1.5 right-0 w-44'
              : 'bottom-full mb-2 left-0 right-0'
          }`}
        >
          <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#9A9389]">
            {t('common.language')}
          </div>
          <div className="space-y-0.5 mt-0.5">
            {AVAILABLE_LOCALES.map((opt) => {
              const isSelected = opt.code === locale;
              return (
                <button
                  key={opt.code}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => handleSelect(opt.code)}
                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs transition-colors cursor-pointer ${
                    isSelected
                      ? 'bg-[#FFF4ED] text-[#1E1D1B] font-semibold'
                      : 'text-[#54514B] hover:bg-[#F7F5F0] hover:text-[#1E1D1B]'
                  }`}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <span
                      className={`text-[10px] font-bold px-1.5 py-0.5 rounded-md shrink-0 ${
                        isSelected
                          ? 'bg-[#F7945E]/25 text-[#D9682C]'
                          : 'bg-[#F2EFE8] text-[#7A746B]'
                      }`}
                    >
                      {opt.shortLabel}
                    </span>
                    <span className="truncate">{opt.nativeName}</span>
                  </span>
                  {isSelected && <Check className="w-3.5 h-3.5 text-[#E57A42] shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
