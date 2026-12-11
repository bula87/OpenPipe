import React, { useEffect, useMemo, useState } from 'react';
import { Check, Copy, Gauge, KeyRound, Pencil, Plus, ShieldCheck, Trash2, X } from 'lucide-react';
import { api, type ApiKeyRow, type PipelineRow } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';

interface PipelineModelOption {
  slug: string;
  pipelineName: string;
  enabled: boolean;
}

function parseOptionalLimit(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  if (!Number.isFinite(n) || n < 0) return null;
  return Math.floor(n);
}

function formatKeyRateBadge(
  k: ApiKeyRow,
  globalMin: number,
  globalDay: number,
): { label: string; isCustom: boolean } {
  const hasMin = k.rate_limit_per_min !== null && k.rate_limit_per_min !== undefined;
  const hasDay = k.rate_limit_per_day !== null && k.rate_limit_per_day !== undefined;
  if (!hasMin && !hasDay) {
    const parts: string[] = [];
    parts.push(globalMin > 0 ? `${globalMin}/min` : '∞/min');
    if (globalDay > 0) parts.push(`${globalDay}/day`);
    return { label: `Default (${parts.join(' · ')})`, isCustom: false };
  }
  const effMin = hasMin ? k.rate_limit_per_min! : globalMin;
  const effDay = hasDay ? k.rate_limit_per_day! : globalDay;
  const parts: string[] = [];
  parts.push(effMin > 0 ? `${effMin}/min` : '∞/min');
  if (effDay > 0) parts.push(`${effDay}/day`);
  else if (hasDay && effDay === 0) parts.push('∞/day');
  return { label: parts.join(' · '), isCustom: true };
}

const PipelineAccessPicker: React.FC<{
  options: PipelineModelOption[];
  selected: string[];
  onChange: (next: string[]) => void;
}> = ({ options, selected, onChange }) => {
  const allAccess = selected.length === 0;

  const toggleSlug = (slug: string) => {
    if (selected.includes(slug)) {
      onChange(selected.filter((s) => s !== slug));
    } else {
      onChange([...selected, slug]);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="text-xs font-medium text-[#54514B]">Allowed Pipelines</span>
        <span className="text-[11px] text-[#7A746B]">
          {allAccess ? 'Full access to all enabled pipelines' : `${selected.length} pipeline${selected.length === 1 ? '' : 's'} selected`}
        </span>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => onChange([])}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border transition-all ${
            allAccess
              ? 'bg-[#21201E] text-white border-[#21201E] shadow-sm'
              : 'bg-[#F7F5F0] text-[#5C5852] border-[#E5DFD5] hover:border-[#F7945E]'
          }`}
        >
          {allAccess && <Check className="w-3.5 h-3.5 text-[#F7945E]" />}
          All pipelines
        </button>

        {options.map((opt) => {
          const active = selected.includes(opt.slug);
          return (
            <button
              key={opt.slug}
              type="button"
              onClick={() => toggleSlug(opt.slug)}
              title={`${opt.pipelineName}${opt.enabled ? '' : ' (disabled)'}`}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-mono font-medium border transition-all ${
                active
                  ? 'bg-[#FFF4ED] text-[#C85F28] border-[#F7945E] shadow-sm font-semibold'
                  : 'bg-white text-[#4F4B45] border-[#EAE4DA] hover:border-[#F7945E]'
              }`}
            >
              {active && <Check className="w-3.5 h-3.5 text-[#E57A42]" />}
              <span>{opt.slug}</span>
              {!opt.enabled && (
                <span className="text-[10px] font-sans text-[#9A948A]">(off)</span>
              )}
            </button>
          );
        })}
      </div>

      {options.length === 0 && (
        <p className="text-[11px] text-[#8E8980]">
          No pipelines with an OpenAI API Input node found yet — key will allow all pipelines once created.
        </p>
      )}
    </div>
  );
};

export const ApiKeysPage: React.FC = () => {
  const [keys, setKeys] = useState<ApiKeyRow[]>([]);
  const [pipelines, setPipelines] = useState<PipelineRow[]>([]);
  const [allowOpen, setAllowOpen] = useState(false);

  // Global default rate limits
  const [globalChatMin, setGlobalChatMin] = useState('60');
  const [globalChatDay, setGlobalChatDay] = useState('0');
  const [globalModelsMin, setGlobalModelsMin] = useState('120');
  const [savingGlobalLimits, setSavingGlobalLimits] = useState(false);
  const [savedGlobalLimits, setSavedGlobalLimits] = useState(false);

  // Create Key form
  const [name, setName] = useState('');
  const [newAllowed, setNewAllowed] = useState<string[]>([]);
  const [newRateMin, setNewRateMin] = useState('');
  const [newRateDay, setNewRateDay] = useState('');
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  // Edit existing key modal (allowed pipelines + per-key rate limits)
  const [editingKey, setEditingKey] = useState<ApiKeyRow | null>(null);
  const [editAllowed, setEditAllowed] = useState<string[]>([]);
  const [editRateMin, setEditRateMin] = useState('');
  const [editRateDay, setEditRateDay] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);

  const modelOptions = useMemo<PipelineModelOption[]>(() => {
    const seen = new Set<string>();
    const list: PipelineModelOption[] = [];
    for (const p of pipelines) {
      for (const slug of p.exposed_models || []) {
        const clean = slug.trim();
        if (!clean || seen.has(clean)) continue;
        seen.add(clean);
        list.push({ slug: clean, pipelineName: p.name, enabled: p.is_enabled });
      }
    }
    return list;
  }, [pipelines]);

  const refresh = async () => {
    const [kRes, sRes, pRes] = await Promise.all([
      api.get<ApiKeyRow[]>('/api/v1/api-keys'),
      api.get('/api/v1/settings/gateway'),
      api.get<PipelineRow[]>('/api/v1/pipelines'),
    ]);
    setKeys(kRes.data);
    setAllowOpen(Boolean(sRes.data.allow_open_api_without_keys));
    setGlobalChatMin(String(sRes.data.rate_limit_chat_per_min ?? 60));
    setGlobalChatDay(String(sRes.data.rate_limit_chat_per_day ?? 0));
    setGlobalModelsMin(String(sRes.data.rate_limit_models_per_min ?? 120));
    setPipelines(pRes.data || []);
  };

  useEffect(() => {
    void refresh();
  }, []);

  const createKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const res = await api.post<ApiKeyRow>('/api/v1/api-keys', {
      name: name.trim(),
      allowed_models: newAllowed,
      rate_limit_per_min: parseOptionalLimit(newRateMin),
      rate_limit_per_day: parseOptionalLimit(newRateDay),
    });
    setCreatedKey(res.data.key_plaintext || null);
    setCopied(false);
    setName('');
    setNewAllowed([]);
    setNewRateMin('');
    setNewRateDay('');
    await refresh();
  };

  const toggleOpenAccess = async (checked: boolean) => {
    setAllowOpen(checked);
    await api.patch('/api/v1/settings/gateway', { allow_open_api_without_keys: checked });
  };

  const saveGlobalLimits = async (e: React.FormEvent) => {
    e.preventDefault();
    if (savingGlobalLimits) return;
    setSavingGlobalLimits(true);
    try {
      const res = await api.patch('/api/v1/settings/gateway', {
        rate_limit_chat_per_min: Math.max(0, Math.floor(Number(globalChatMin) || 0)),
        rate_limit_chat_per_day: Math.max(0, Math.floor(Number(globalChatDay) || 0)),
        rate_limit_models_per_min: Math.max(0, Math.floor(Number(globalModelsMin) || 0)),
      });
      setGlobalChatMin(String(res.data.rate_limit_chat_per_min ?? 60));
      setGlobalChatDay(String(res.data.rate_limit_chat_per_day ?? 0));
      setGlobalModelsMin(String(res.data.rate_limit_models_per_min ?? 120));
      setSavedGlobalLimits(true);
      setTimeout(() => setSavedGlobalLimits(false), 2000);
    } finally {
      setSavingGlobalLimits(false);
    }
  };

  const openEditKey = (k: ApiKeyRow) => {
    setEditingKey(k);
    setEditAllowed(Array.isArray(k.allowed_models) ? [...k.allowed_models] : []);
    setEditRateMin(k.rate_limit_per_min !== null && k.rate_limit_per_min !== undefined ? String(k.rate_limit_per_min) : '');
    setEditRateDay(k.rate_limit_per_day !== null && k.rate_limit_per_day !== undefined ? String(k.rate_limit_per_day) : '');
  };

  const saveEditKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingKey || savingEdit) return;
    setSavingEdit(true);
    try {
      await api.patch(`/api/v1/api-keys/${editingKey.id}`, {
        allowed_models: editAllowed,
        rate_limit_per_min: parseOptionalLimit(editRateMin),
        rate_limit_per_day: parseOptionalLimit(editRateDay),
      });
      setEditingKey(null);
      await refresh();
    } finally {
      setSavingEdit(false);
    }
  };

  const remove = async (id: string) => {
    const ok = await confirmDialog({
      title: 'Revoke API Key?',
      message: 'This API key will immediately stop working for any connected OpenAI clients.',
      confirmLabel: 'Revoke & Delete',
      variant: 'danger',
    });
    if (!ok) return;
    await api.delete(`/api/v1/api-keys/${id}`);
    await refresh();
  };

  const numGlobalMin = Math.max(0, Math.floor(Number(globalChatMin) || 0));
  const numGlobalDay = Math.max(0, Math.floor(Number(globalChatDay) || 0));

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-4xl mx-auto space-y-5 sm:space-y-6">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[#1E1D1B]">API Keys &amp; Gateway Access</h1>
        <p className="text-xs sm:text-sm text-[#6E6A63] mt-1">
          Protect <code className="px-1.5 py-0.5 rounded bg-[#FFF4ED] text-[#C85F28] font-mono text-xs">/v1/models</code> and{' '}
          <code className="px-1.5 py-0.5 rounded bg-[#FFF4ED] text-[#C85F28] font-mono text-xs">/v1/chat/completions</code> with Bearer tokens, pipeline scopes, and rate limits.
        </p>
      </div>

      {/* Global Default Rate Limits */}
      <form
        onSubmit={saveGlobalLimits}
        className="rounded-3xl border border-[#EAE4DA] bg-white p-4 sm:p-5 shadow-card space-y-4"
      >
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="flex items-start gap-2.5">
            <span className="w-8 h-8 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0 mt-0.5">
              <Gauge className="w-4 h-4" />
            </span>
            <div>
              <h2 className="text-sm font-bold text-[#1E1D1B]">Global Default Rate Limits</h2>
              <p className="text-xs text-[#6E6A63] mt-0.5">
                Applied per API key unless overridden below. Set to <code className="font-mono">0</code> for unlimited.
              </p>
            </div>
          </div>

          <button
            type="submit"
            disabled={savingGlobalLimits}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#21201E] hover:bg-[#353330] disabled:opacity-50 text-xs font-semibold text-white shadow-sm transition-colors"
          >
            {savedGlobalLimits ? (
              <>
                <Check className="w-3.5 h-3.5 text-[#4CA976]" /> Saved
              </>
            ) : savingGlobalLimits ? (
              'Saving…'
            ) : (
              'Save Limits'
            )}
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="space-y-1">
            <span className="block text-xs font-medium text-[#54514B]">Chat requests / min</span>
            <input
              type="number"
              min={0}
              max={100000}
              value={globalChatMin}
              onChange={(e) => setGlobalChatMin(e.target.value)}
              className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
            />
          </label>
          <label className="space-y-1">
            <span className="block text-xs font-medium text-[#54514B]">Chat requests / day</span>
            <input
              type="number"
              min={0}
              max={10000000}
              value={globalChatDay}
              onChange={(e) => setGlobalChatDay(e.target.value)}
              className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
            />
          </label>
          <label className="space-y-1">
            <span className="block text-xs font-medium text-[#54514B]">Models list / min</span>
            <input
              type="number"
              min={0}
              max={100000}
              value={globalModelsMin}
              onChange={(e) => setGlobalModelsMin(e.target.value)}
              className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
            />
          </label>
        </div>
      </form>

      <label className="flex items-center gap-3 p-4 rounded-3xl border border-[#EAE4DA] bg-white shadow-card cursor-pointer">
        <input
          type="checkbox"
          checked={allowOpen}
          onChange={(e) => toggleOpenAccess(e.target.checked)}
          className="accent-[#F7945E] w-4 h-4 shrink-0"
        />
        <div>
          <div className="text-sm font-semibold text-[#1E1D1B]">Allow open local access when zero active API keys exist</div>
          <div className="text-xs text-[#6E6A63]">
            Keep disabled for internet deployments. Once any API key exists, Bearer authentication is always enforced on <code className="font-mono">/v1/*</code>.
          </div>
        </div>
      </label>

      {/* Create Key Form */}
      <form
        onSubmit={createKey}
        className="rounded-3xl border border-[#EAE4DA] bg-white p-4 sm:p-5 shadow-card space-y-4"
      >
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Key name (e.g. Open WebUI, Cursor, Personal Script)"
            className="flex-1 rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2.5 text-sm text-[#1E1D1B]"
          />
          <button
            type="submit"
            className="flex items-center justify-center gap-2 px-5 py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-sm font-semibold text-white shadow-sm w-full sm:w-auto shrink-0 transition-colors"
          >
            <Plus className="w-4 h-4 text-[#F7945E]" /> Create Key
          </button>
        </div>

        <PipelineAccessPicker
          options={modelOptions}
          selected={newAllowed}
          onChange={setNewAllowed}
        />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[#F2ECE2]">
          <label className="space-y-1">
            <span className="block text-xs font-medium text-[#54514B]">
              Per-Key Limit: Chat / min <span className="text-[#8E8980] font-normal">(optional)</span>
            </span>
            <input
              type="number"
              min={0}
              max={100000}
              value={newRateMin}
              onChange={(e) => setNewRateMin(e.target.value)}
              placeholder={`Default (${numGlobalMin > 0 ? numGlobalMin : 'unlimited'})`}
              className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B] placeholder:font-sans placeholder:text-[#A09A90]"
            />
          </label>
          <label className="space-y-1">
            <span className="block text-xs font-medium text-[#54514B]">
              Per-Key Limit: Chat / day <span className="text-[#8E8980] font-normal">(optional)</span>
            </span>
            <input
              type="number"
              min={0}
              max={10000000}
              value={newRateDay}
              onChange={(e) => setNewRateDay(e.target.value)}
              placeholder={`Default (${numGlobalDay > 0 ? numGlobalDay : 'unlimited'})`}
              className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B] placeholder:font-sans placeholder:text-[#A09A90]"
            />
          </label>
        </div>
      </form>

      {createdKey && (
        <div className="p-4 rounded-3xl border border-[#BFE3CE] bg-[#EAF6EF] space-y-2 shadow-card">
          <div className="text-xs font-bold text-[#1F5E3A]">
            Copy your new API key now — it will not be shown again:
          </div>
          <div className="flex items-center gap-2">
            <code className="flex-1 p-2.5 rounded-2xl bg-white border border-[#BFE3CE] font-mono text-xs text-[#1E1D1B] break-all">
              {createdKey}
            </code>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(createdKey);
                setCopied(true);
                setTimeout(() => setCopied(false), 2000);
              }}
              className="px-3.5 py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-xs font-semibold text-white flex items-center gap-1.5 shrink-0"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-[#4CA976]" /> : <Copy className="w-3.5 h-3.5 text-[#F7945E]" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
        </div>
      )}

      {/* Existing Keys List */}
      <div className="space-y-3">
        {keys.length === 0 && (
          <div className="rounded-3xl border border-[#EAE4DA] bg-white p-6 text-center text-sm text-[#7A746B]">
            No API keys created yet.
          </div>
        )}
        {keys.map((k) => {
          const allowed = k.allowed_models || [];
          const rateBadge = formatKeyRateBadge(k, numGlobalMin, numGlobalDay);
          return (
            <div
              key={k.id}
              className="rounded-3xl border border-[#EAE4DA] bg-white p-4 sm:p-5 shadow-card flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div className="flex items-start gap-3 min-w-0">
                <span className="w-9 h-9 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0 mt-0.5">
                  <KeyRound className="w-4 h-4" />
                </span>
                <div className="min-w-0 space-y-1.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-bold text-[#1E1D1B] truncate">{k.name}</span>
                    <span className="text-[11px] font-mono text-[#8E8980]">{k.key_prefix}••••••••</span>
                  </div>
                  <div className="flex items-center flex-wrap gap-1.5">
                    {allowed.length === 0 ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[#EAF6EF] border border-[#BFE3CE] text-[#1F5E3A] text-[11px] font-semibold">
                        <ShieldCheck className="w-3 h-3" /> All pipelines
                      </span>
                    ) : (
                      allowed.map((slug) => (
                        <span
                          key={slug}
                          className="px-2.5 py-0.5 rounded-full bg-[#FFF4ED] border border-[#FCCCA9] text-[#C85F28] text-[11px] font-mono font-semibold"
                        >
                          {slug}
                        </span>
                      ))
                    )}

                    <span
                      className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                        rateBadge.isCustom
                          ? 'bg-[#F3F0FF] border-[#D9CEFF] text-[#5B3FD6] font-semibold'
                          : 'bg-[#FAF8F4] border-[#E5DFD5] text-[#6E6A63]'
                      }`}
                    >
                      <Gauge className="w-3 h-3" />
                      {rateBadge.label}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
                <button
                  type="button"
                  onClick={() => openEditKey(k)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] text-xs font-semibold text-[#5C5852] hover:text-[#D4622A] transition-colors"
                >
                  <Pencil className="w-3 h-3" /> Edit Access &amp; Limits
                </button>
                <button
                  type="button"
                  onClick={() => void remove(k.id)}
                  title="Revoke & delete API key"
                  className="p-2 rounded-full hover:bg-rose-50 text-[#9B958C] hover:text-rose-600 transition-colors"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* Edit Key Access & Rate Limits Modal */}
      {editingKey && (
        <div
          className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4"
          onClick={() => setEditingKey(null)}
        >
          <form
            onSubmit={saveEditKey}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-3xl border border-[#EAE4DA] bg-white p-5 sm:p-6 space-y-4 shadow-[0_24px_60px_rgba(30,29,27,0.18)]"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h2 className="text-base font-bold text-[#1E1D1B] truncate">Edit Key Access &amp; Rate Limits</h2>
                <p className="text-xs text-[#6E6A63] mt-0.5 truncate">
                  {editingKey.name} · <span className="font-mono">{editingKey.key_prefix}••••••••</span>
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditingKey(null)}
                className="p-1.5 rounded-full hover:bg-[#F2EFE8] text-[#6E6A63] shrink-0"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <PipelineAccessPicker
              options={modelOptions}
              selected={editAllowed}
              onChange={setEditAllowed}
            />

            <div className="space-y-2 pt-3 border-t border-[#F0EBE1]">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#54514B]">Per-Key Rate Limit Overrides</span>
                <span className="text-[11px] text-[#8E8980]">Blank = global default · 0 = unlimited</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="block text-[11px] font-medium text-[#6E6A63]">Chat requests / min</span>
                  <input
                    type="number"
                    min={0}
                    max={100000}
                    value={editRateMin}
                    onChange={(e) => setEditRateMin(e.target.value)}
                    placeholder={`Default (${numGlobalMin > 0 ? numGlobalMin : 'unlimited'})`}
                    className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B] placeholder:font-sans placeholder:text-[#A09A90]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[11px] font-medium text-[#6E6A63]">Chat requests / day</span>
                  <input
                    type="number"
                    min={0}
                    max={10000000}
                    value={editRateDay}
                    onChange={(e) => setEditRateDay(e.target.value)}
                    placeholder={`Default (${numGlobalDay > 0 ? numGlobalDay : 'unlimited'})`}
                    className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B] placeholder:font-sans placeholder:text-[#A09A90]"
                  />
                </label>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t border-[#F0EBE1]">
              <button
                type="button"
                onClick={() => setEditingKey(null)}
                className="px-4 py-2 rounded-full text-sm font-medium text-[#6E6A63] hover:bg-[#F2EFE8] transition-colors"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingEdit}
                className="px-5 py-2 rounded-full bg-[#21201E] hover:bg-[#353330] disabled:opacity-50 text-sm font-semibold text-white shadow-sm transition-colors"
              >
                {savingEdit ? 'Saving…' : 'Save Changes'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
