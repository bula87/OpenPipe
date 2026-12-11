import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, KeyRound, ShieldAlert, X } from 'lucide-react';
import { api } from '../api/client';
import { useI18n } from '../i18n';
import { useToastStore } from '../store/useToastStore';

interface ChangePasswordModalProps {
  open: boolean;
  onClose: () => void;
}

export const ChangePasswordModal: React.FC<ChangePasswordModalProps> = ({ open, onClose }) => {
  const { t } = useI18n();
  const pushToast = useToastStore((s) => s.push);

  const [managedByEnv, setManagedByEnv] = useState(false);
  const [checking, setChecking] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setCurrentPassword('');
    setNewPassword('');
    setConfirmPassword('');
    setShowCurrent(false);
    setShowNew(false);
    setError(null);
    if (!open) return;
    setChecking(true);

    api
      .get<{ managed_by_env?: boolean }>('/api/v1/auth/status')
      .then((res) => setManagedByEnv(Boolean(res.data?.managed_by_env)))
      .catch(() => setManagedByEnv(false))
      .finally(() => setChecking(false));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open, saving, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (newPassword.length < 10) {
      setError(t('auth.errMinLength'));
      return;
    }
    if (newPassword !== confirmPassword) {
      setError(t('auth.errMismatch'));
      return;
    }
    if (newPassword === currentPassword) {
      setError(t('auth.errSamePassword'));
      return;
    }

    setSaving(true);
    try {
      await api.post('/api/v1/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      pushToast(t('auth.passwordChangedToast'), 'success');
      onClose();
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : t('auth.errChangeFailed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/40 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={() => {
        if (!saving) onClose();
      }}
    >
      <div
        className="w-full max-w-md rounded-3xl bg-white border border-[#EAE4DA] shadow-2xl p-6 space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-[#FFF4ED] border border-[#FCCCA9]/70 flex items-center justify-center shrink-0">
              <KeyRound className="w-5 h-5 text-[#E57A42]" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#1E1D1B]">{t('auth.changePasswordTitle')}</h2>
              <p className="text-xs text-[#7A746B] mt-0.5">{t('auth.changePasswordSubtitle')}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            aria-label={t('common.close')}
            className="p-1.5 rounded-xl text-[#7A746B] hover:text-[#1E1D1B] hover:bg-[#F7F5F0] transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {checking ? (
          <div className="py-6 text-center text-xs text-[#7A746B]">{t('common.loading')}</div>
        ) : managedByEnv ? (
          <div className="space-y-4">
            <div className="rounded-2xl border border-amber-200 bg-amber-50/80 p-4 flex items-start gap-3 text-xs text-amber-900 leading-relaxed">
              <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold mb-1">{t('auth.envManagedTitle')}</p>
                <p>{t('auth.envManagedDesc')}</p>
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-xl border border-[#EAE4DA] bg-white hover:bg-[#F7F5F0] text-xs font-semibold text-[#1E1D1B]"
              >
                {t('common.close')}
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700 font-medium">
                {error}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-[#3C3A36]">
                {t('auth.currentPassword')}
              </label>
              <div className="relative">
                <input
                  type={showCurrent ? 'text' : 'password'}
                  required
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder={t('auth.enterCurrentPlaceholder')}
                  className="w-full rounded-xl border border-[#EAE4DA] bg-[#FAF8F5] px-3.5 py-2.5 pr-10 text-sm text-[#1E1D1B] focus:border-[#F7945E] focus:bg-white focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowCurrent((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-[#7A746B] hover:text-[#1E1D1B]"
                  tabIndex={-1}
                >
                  {showCurrent ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-[#3C3A36]">
                {t('auth.newAdminPassword')}
              </label>
              <div className="relative">
                <input
                  type={showNew ? 'text' : 'password'}
                  required
                  minLength={10}
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder={t('auth.minCharsPlaceholder')}
                  className="w-full rounded-xl border border-[#EAE4DA] bg-[#FAF8F5] px-3.5 py-2.5 pr-10 text-sm text-[#1E1D1B] focus:border-[#F7945E] focus:bg-white focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowNew((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-[#7A746B] hover:text-[#1E1D1B]"
                  tabIndex={-1}
                >
                  {showNew ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-[#3C3A36]">
                {t('auth.confirmPassword')}
              </label>
              <input
                type={showNew ? 'text' : 'password'}
                required
                minLength={10}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder={t('auth.reenterPasswordPlaceholder')}
                className="w-full rounded-xl border border-[#EAE4DA] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1E1D1B] focus:border-[#F7945E] focus:bg-white focus:outline-none"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onClose}
                disabled={saving}
                className="px-4 py-2 rounded-xl border border-[#EAE4DA] bg-white hover:bg-[#F7F5F0] text-xs font-semibold text-[#54514B]"
              >
                {t('common.cancel')}
              </button>
              <button
                type="submit"
                disabled={saving || !currentPassword || !newPassword || !confirmPassword}
                className="px-4 py-2 rounded-xl bg-[#21201E] hover:bg-[#32302D] disabled:opacity-50 text-[#F7945E] text-xs font-semibold shadow-card transition-colors"
              >
                {saving ? t('auth.savingPassword') : t('auth.changePasswordConfirm')}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
