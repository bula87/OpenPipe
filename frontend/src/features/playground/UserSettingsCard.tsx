import React, { useState } from 'react';
import { Check, SlidersHorizontal, X } from 'lucide-react';

export interface UserSettingField {
  key: string;
  label: string;
  type: 'select' | 'text' | 'boolean';
  options?: string[];
  default?: any;
  required?: boolean;
}

export interface UserSettingsApiResponse {
  enabled: boolean;
  pipeline_id: string;
  session_key: string;
  fields: UserSettingField[];
  settings: Record<string, any>;
  onboarding_complete: boolean;
}

interface UserSettingsCardProps {
  data: UserSettingsApiResponse | null;
  saving?: boolean;
  onSave: (nextSettings: Record<string, any>) => Promise<void>;
}

export const UserSettingsCard: React.FC<UserSettingsCardProps> = ({ data, saving = false, onSave }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, any>>({});

  if (!data?.enabled || !data.fields || data.fields.length === 0) return null;

  const openEdit = () => {
    setDraft({ ...(data.settings || {}) });
    setEditing(true);
  };

  const commit = async (e: React.FormEvent) => {
    e.preventDefault();
    await onSave(draft);
    setEditing(false);
  };

  return (
    <div className="rounded-3xl border border-[#EAE4DA] bg-white p-4 shadow-card space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="w-7 h-7 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
            <SlidersHorizontal className="w-3.5 h-3.5" />
          </span>
          <span className="text-xs font-bold text-[#1E1D1B] truncate">Session Preferences</span>
        </div>
        {!editing ? (
          <button
            type="button"
            onClick={openEdit}
            className="px-2.5 py-1 rounded-full border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] text-[11px] font-semibold text-[#5C5852] hover:text-[#D4622A] transition-colors"
          >
            Edit
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setEditing(false)}
            className="p-1 rounded-full hover:bg-[#F2EFE8] text-[#6E6A63]"
            aria-label="Cancel editing settings"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {!editing ? (
        <div className="flex flex-wrap gap-1.5">
          {data.fields.map((f) => {
            const val = data.settings?.[f.key];
            const display =
              f.type === 'boolean'
                ? val
                  ? 'On'
                  : 'Off'
                : val !== undefined && val !== null && String(val).trim() !== ''
                ? String(val)
                : 'Not set';
            const isMissing = f.required && display === 'Not set';
            return (
              <span
                key={f.key}
                className={`px-2.5 py-1 rounded-full text-[11px] border ${
                  isMissing
                    ? 'bg-[#FFF4ED] border-[#FCCCA9] text-[#C85F28] font-semibold'
                    : 'bg-[#F7F5F0] border-[#EAE4DA] text-[#4F4B45]'
                }`}
              >
                <span className="text-[#7A746B]">{f.label}:</span>{' '}
                <strong className="font-semibold text-[#1E1D1B]">{display}</strong>
              </span>
            );
          })}
        </div>
      ) : (
        <form onSubmit={commit} className="space-y-2.5 pt-1">
          {data.fields.map((f) => (
            <div key={f.key}>
              {f.type === 'boolean' ? (
                <label className="flex items-center justify-between gap-2 text-xs text-[#3F3D39] cursor-pointer py-1">
                  <span>{f.label}</span>
                  <input
                    type="checkbox"
                    checked={Boolean(draft[f.key])}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.checked }))}
                    className="accent-[#F7945E] w-4 h-4"
                  />
                </label>
              ) : f.type === 'select' && f.options && f.options.length > 0 ? (
                <div className="space-y-1">
                  <label className="block text-[11px] font-medium text-[#6E6A63]">{f.label}</label>
                  <select
                    value={String(draft[f.key] || '')}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))}
                    className="w-full rounded-xl border border-[#EAE4DA] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3 py-1.5 text-xs text-[#1E1D1B]"
                  >
                    <option value="">(Ask in chat)</option>
                    {f.options.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="space-y-1">
                  <label className="block text-[11px] font-medium text-[#6E6A63]">{f.label}</label>
                  <input
                    type="text"
                    value={String(draft[f.key] || '')}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))}
                    placeholder={`Enter ${f.label.toLowerCase()}…`}
                    className="w-full rounded-xl border border-[#EAE4DA] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3 py-1.5 text-xs text-[#1E1D1B]"
                  />
                </div>
              )}
            </div>
          ))}
          <div className="flex justify-end gap-1.5 pt-1">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="px-3 py-1.5 rounded-full text-xs text-[#6E6A63] hover:bg-[#F2EFE8]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="px-3.5 py-1.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold flex items-center gap-1"
            >
              <Check className="w-3.5 h-3.5 text-[#F7945E]" /> Save
            </button>
          </div>
        </form>
      )}
    </div>
  );
};
