import React, { useEffect } from 'react';
import { AlertTriangle, Info, Trash2, X } from 'lucide-react';
import { useDialogStore } from '../store/useDialogStore';

export const AppDialogHost: React.FC = () => {
  const active = useDialogStore((s) => s.active);
  const close = useDialogStore((s) => s.close);

  useEffect(() => {
    if (!active) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        close(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [active, close]);

  if (!active) return null;

  const isDanger = active.variant === 'danger';
  const isWarning = active.variant === 'warning';

  const Icon = isDanger ? Trash2 : isWarning ? AlertTriangle : Info;
  const badgeCls = isDanger
    ? 'bg-rose-50 text-rose-600 border border-rose-200/80'
    : 'bg-[#FFF4ED] text-[#E57A42] border border-[#FCCCA9]/80';

  const confirmBtnCls = isDanger
    ? 'bg-[#D64545] hover:bg-[#BE3636] text-white'
    : 'bg-[#21201E] hover:bg-[#353330] text-white';

  return (
    <div
      className="fixed inset-0 z-[100] bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-4"
      onClick={() => close(false)}
      role="dialog"
      aria-modal="true"
      aria-labelledby="openpipe-dialog-title"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-3xl border border-[#EAE4DA] bg-white p-5 sm:p-6 shadow-[0_24px_60px_rgba(30,29,27,0.2)] space-y-4"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3 min-w-0">
            <span className={`w-10 h-10 rounded-2xl flex items-center justify-center shrink-0 ${badgeCls}`}>
              <Icon className="w-4 h-4" />
            </span>
            <div className="min-w-0 pt-0.5">
              <h2 id="openpipe-dialog-title" className="text-base font-bold text-[#1E1D1B] leading-snug">
                {active.title}
              </h2>
              <p className="text-xs sm:text-sm text-[#6E6A63] mt-1 leading-relaxed break-words">
                {active.message}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => close(false)}
            aria-label="Close dialog"
            className="p-1.5 rounded-full hover:bg-[#F2EFE8] text-[#7A746B] hover:text-[#1E1D1B] shrink-0 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex items-center justify-end gap-2 pt-3 border-t border-[#F0EBE1]">
          {active.mode === 'confirm' && (
            <button
              type="button"
              autoFocus
              onClick={() => close(false)}
              className="px-4 py-2 min-h-[40px] rounded-full border border-[#EAE4DA] bg-[#FAF8F4] hover:bg-[#F2EFE8] text-xs sm:text-sm font-semibold text-[#5C5852] transition-colors"
            >
              {active.cancelLabel}
            </button>
          )}
          <button
            type="button"
            autoFocus={active.mode === 'alert'}
            onClick={() => close(true)}
            className={`px-5 py-2 min-h-[40px] rounded-full text-xs sm:text-sm font-semibold shadow-sm transition-colors ${confirmBtnCls}`}
          >
            {active.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
};
