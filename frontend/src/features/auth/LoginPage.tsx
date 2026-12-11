import React, { useState } from 'react';
import { Lock, ShieldCheck, ArrowRight, AlertCircle } from 'lucide-react';
import { api, AuthStatus } from '../../api/client';

interface LoginPageProps {
  configured: boolean;
  onAuthenticated: (status: AuthStatus) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ configured, onAuthenticated }) => {
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [setupCode, setSetupCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!configured) {
      if (password.length < 10) {
        setError('Admin password must be at least 10 characters.');
        return;
      }
      if (password !== confirmPassword) {
        setError('Passwords do not match.');
        return;
      }
    }

    setSubmitting(true);
    try {
      const endpoint = configured ? '/api/v1/auth/login' : '/api/v1/auth/setup';
      const { data } = await api.post<AuthStatus>(
        endpoint,
        configured ? { password } : { password, setup_code: setupCode.trim() },
      );
      setPassword('');
      setConfirmPassword('');
      setSetupCode('');
      onAuthenticated(data);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Authentication failed. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-[100dvh] w-screen bg-[#F7F5F0] text-[#1E1D1B] flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white border border-[#EAE4DA] rounded-3xl shadow-soft p-7 sm:p-8 space-y-6">
        <div className="flex flex-col items-center text-center space-y-3">
          <div className="w-12 h-12 rounded-2xl bg-[#21201E] flex items-center justify-center text-base font-bold text-[#F7945E] shadow-card">
            OP
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-[#1E1D1B]">
              {configured ? 'OpenPipe Studio' : 'Set Up Admin Password'}
            </h1>
            <p className="text-xs text-[#6E6A63] mt-1 leading-relaxed">
              {configured
                ? 'Sign in with your administrator password to manage pipelines, providers, and API keys.'
                : 'Create an administrator password to lock down Studio management APIs before exposing OpenPipe.'}
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="admin-password" className="block text-xs font-semibold text-[#3C3A36]">
              {configured ? 'Admin Password' : 'New Admin Password'}
            </label>
            <div className="relative">
              <Lock className="w-4 h-4 text-[#9A948A] absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                id="admin-password"
                type="password"
                autoComplete={configured ? 'current-password' : 'new-password'}
                required
                autoFocus
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={configured ? 'Enter admin password' : 'Minimum 10 characters'}
                className="w-full pl-10 pr-3.5 py-2.5 rounded-2xl border border-[#E2DBD0] bg-[#FAF8F4] text-sm text-[#1E1D1B] placeholder:text-[#A49E94] focus:outline-none focus:border-[#F7945E] focus:bg-white transition-colors"
              />
            </div>
          </div>

          {!configured && (
            <div className="space-y-1.5">
              <label htmlFor="setup-code" className="block text-xs font-semibold text-[#3C3A36]">
                Setup Code
              </label>
              <input
                id="setup-code"
                type="text"
                autoComplete="off"
                required
                value={setupCode}
                onChange={(e) => setSetupCode(e.target.value)}
                placeholder="From server logs"
                className="w-full px-3.5 py-2.5 rounded-2xl border border-[#E2DBD0] bg-[#FAF8F4] text-sm font-mono text-[#1E1D1B] placeholder:text-[#A49E94] focus:outline-none focus:border-[#F7945E] focus:bg-white transition-colors"
              />
              <p className="text-[11px] text-[#8E887E]">
                Run <code className="text-[#E57A42]">docker compose logs backend | grep "SETUP CODE"</code> to get it. This
                proves you control the server.
              </p>
            </div>
          )}

          {!configured && (
            <div className="space-y-1.5">
              <label htmlFor="confirm-password" className="block text-xs font-semibold text-[#3C3A36]">
                Confirm Password
              </label>
              <div className="relative">
                <ShieldCheck className="w-4 h-4 text-[#9A948A] absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter password"
                  className="w-full pl-10 pr-3.5 py-2.5 rounded-2xl border border-[#E2DBD0] bg-[#FAF8F4] text-sm text-[#1E1D1B] placeholder:text-[#A49E94] focus:outline-none focus:border-[#F7945E] focus:bg-white transition-colors"
                />
              </div>
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 rounded-2xl bg-[#FEF2F2] border border-[#FECACA] px-3.5 py-2.5 text-xs text-[#B91C1C]">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 px-4 rounded-2xl bg-[#21201E] hover:bg-[#32302C] disabled:opacity-60 text-white text-sm font-semibold flex items-center justify-center gap-2 transition-colors shadow-card"
          >
            <span>
              {submitting
                ? configured
                  ? 'Signing in...'
                  : 'Saving password...'
                : configured
                  ? 'Sign In'
                  : 'Create Admin Password'}
            </span>
            <ArrowRight className="w-4 h-4 text-[#F7945E]" />
          </button>
        </form>

        <div className="pt-2 border-t border-[#F0EAE0] text-center">
          <p className="text-[11px] text-[#8E887E]">
            External clients authenticate separately via <code className="text-[#E57A42]">/v1/*</code> API keys.
          </p>
        </div>
      </div>
    </div>
  );
};
