import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  Cpu,
  Layers,
  ListFilter,
  Loader2,
  Mic,
  Pencil,
  Plus,
  Search,
  Trash2,
  Volume2,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import { api, type ProviderRow } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { useToastStore } from '../../store/useToastStore';
import { useI18n } from '../../i18n';

type ProviderCapability = 'llm' | 'embedding' | 'stt' | 'tts';

const SUBTYPE_BY_TYPE: Record<ProviderCapability, string> = {
  llm: 'openai_provider',
  embedding: 'openai_embeddings_provider',
  stt: 'openai_stt_provider',
  tts: 'openai_tts_provider',
};

const QUICK_PRESETS: { label: string; base_url: string; model: string; type: ProviderCapability }[] = [
  { label: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini', type: 'llm' },
  { label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1', model: 'openai/gpt-4o-mini', type: 'llm' },
  { label: 'Ollama (Local)', base_url: 'http://localhost:11434/v1', model: 'llama3.1:8b', type: 'llm' },
  { label: 'DeepInfra', base_url: 'https://api.deepinfra.com/v1/openai', model: 'meta-llama/Llama-3.3-70B-Instruct', type: 'llm' },
  { label: 'OpenAI Embeddings', base_url: 'https://api.openai.com/v1', model: 'text-embedding-3-small', type: 'embedding' },
  { label: 'Ollama Embeddings', base_url: 'http://localhost:11434/v1', model: 'nomic-embed-text', type: 'embedding' },
  { label: 'AIVoice STT', base_url: 'http://localhost:5174/v1', model: 'whisper/large-v3-turbo', type: 'stt' },
  { label: 'AIVoice TTS', base_url: 'http://localhost:5174/v1', model: 'piper/pl_PL-gosia-medium', type: 'tts' },
  { label: 'OpenAI Whisper STT', base_url: 'https://api.openai.com/v1', model: 'whisper-1', type: 'stt' },
  { label: 'OpenAI TTS', base_url: 'https://api.openai.com/v1', model: 'tts-1', type: 'tts' },
];

interface FetchModelsResp {
  ok: boolean;
  models: string[];
  message: string;
}

interface ModelSelectorFieldProps {
  model: string;
  onChangeModel: (value: string) => void;
  canFetch: boolean;
  disabledHint?: string;
  onFetchModels: () => Promise<FetchModelsResp>;
  resetKey: string;
}

const ModelSelectorField: React.FC<ModelSelectorFieldProps> = ({
  model,
  onChangeModel,
  canFetch,
  disabledHint,
  onFetchModels,
  resetKey,
}) => {
  const [fetching, setFetching] = useState(false);
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [notice, setNotice] = useState<{ tone: 'success' | 'empty' | 'error'; text: string } | null>(null);

  useEffect(() => {
    setAvailableModels([]);
    setPickerOpen(false);
    setSearch('');
    setNotice(null);
  }, [resetKey]);

  const filteredModels = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return availableModels;
    return availableModels.filter((m) => m.toLowerCase().includes(q));
  }, [availableModels, search]);

  const handleFetch = async () => {
    if (!canFetch || fetching) return;
    setFetching(true);
    setNotice(null);
    setSearch('');
    try {
      const data = await onFetchModels();
      const list = Array.isArray(data?.models) ? data.models : [];
      setAvailableModels(list);
      if (list.length > 0) {
        setPickerOpen(true);
        setNotice({
          tone: 'success',
          text: data.message || `Found ${list.length} available models`,
        });
      } else if (data?.ok) {
        setPickerOpen(false);
        setNotice({
          tone: 'empty',
          text: data.message || 'No models returned. You can enter a model name manually.',
        });
      } else {
        setPickerOpen(false);
        setNotice({
          tone: 'error',
          text: data?.message || 'Could not load models. You can enter a model name manually.',
        });
      }
    } catch {
      setAvailableModels([]);
      setPickerOpen(false);
      setNotice({
        tone: 'error',
        text: 'Failed to reach backend while fetching models. You can still type a model name manually.',
      });
    } finally {
      setFetching(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <label className="block text-xs font-medium text-[#54514B]">Model Name</label>
        {!canFetch && disabledHint && <span className="text-[11px] text-[#9B958C]">{disabledHint}</span>}
      </div>

      <div className="flex flex-col sm:flex-row gap-2">
        <input
          required
          value={model}
          onChange={(e) => onChangeModel(e.target.value)}
          placeholder="e.g. gpt-4o-mini"
          className="flex-1 rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
        />
        <button
          type="button"
          disabled={!canFetch || fetching}
          onClick={() => {
            if (availableModels.length > 0 && !pickerOpen) {
              setPickerOpen(true);
            } else {
              void handleFetch();
            }
          }}
          title={
            canFetch
              ? 'Query provider /models endpoint and pick from available models'
              : disabledHint || 'Enter provider details to enable model selection'
          }
          className={`inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition-all shrink-0 ${
            canFetch && !fetching
              ? 'border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] active:scale-[0.98] text-[#5C5852] hover:text-[#D4622A] cursor-pointer'
              : 'bg-[#F2EFE8] text-[#A8A298] border border-[#E8E2D7] cursor-not-allowed'
          }`}
        >
          {fetching ? (
            <>
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              Loading…
            </>
          ) : (
            <>
              <ListFilter className="w-3.5 h-3.5" />
              Select Model
              {availableModels.length > 0 && (
                <ChevronDown className={`w-3.5 h-3.5 transition-transform ${pickerOpen ? 'rotate-180' : ''}`} />
              )}
            </>
          )}
        </button>
      </div>

      {notice && (
        <div
          className={`flex items-start gap-2 rounded-2xl px-3 py-2 text-xs ${
            notice.tone === 'success'
              ? 'bg-[#FFF4ED] text-[#B8521E] border border-[#FADAC5]'
              : notice.tone === 'empty'
              ? 'bg-[#F7F5F0] text-[#6E6A63] border border-[#E5DFD5]'
              : 'bg-rose-50 text-rose-700 border border-rose-200'
          }`}
        >
          {notice.tone === 'success' ? (
            <CheckCircle2 className="w-3.5 h-3.5 mt-0.5 shrink-0 text-[#E57A42]" />
          ) : (
            <AlertCircle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
          )}
          <span className="leading-relaxed">{notice.text}</span>
        </div>
      )}

      {pickerOpen && availableModels.length > 0 && (
        <div className="rounded-2xl border border-[#EAE4DA] bg-[#FAF8F4] p-2.5 space-y-2 shadow-inner">
          <div className="flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-[#8A857C] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={`Search ${availableModels.length} models…`}
                className="w-full rounded-xl border border-[#E5DFD5] bg-white pl-8 pr-3 py-1.5 text-xs text-[#1E1D1B] focus:border-[#F7945E] focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => void handleFetch()}
              disabled={fetching}
              className="px-2.5 py-1.5 rounded-xl bg-white border border-[#E5DFD5] hover:border-[#F7945E] text-[11px] font-medium text-[#54514B] hover:text-[#D4622A]"
              title="Refresh models list"
            >
              Refresh
            </button>
            <button
              type="button"
              onClick={() => setPickerOpen(false)}
              className="p-1.5 rounded-xl hover:bg-[#EFEAE0] text-[#6E6A63]"
              title="Close model list"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="max-h-48 overflow-y-auto space-y-1 pr-0.5">
            {filteredModels.length === 0 ? (
              <div className="py-4 text-center text-xs text-[#8A857C]">
                No models match "{search}". You can still type any model manually above.
              </div>
            ) : (
              filteredModels.map((m) => {
                const selected = m === model.trim();
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() => {
                      onChangeModel(m);
                      setPickerOpen(false);
                    }}
                    className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-left text-xs font-mono transition-colors ${
                      selected
                        ? 'bg-[#FFF4ED] text-[#C85A22] border border-[#F7C5A5] font-semibold'
                        : 'bg-white hover:bg-[#F2EFE8] text-[#1E1D1B] border border-transparent'
                    }`}
                  >
                    <span className="truncate">{m}</span>
                    {selected && <Check className="w-3.5 h-3.5 text-[#E57A42] shrink-0" />}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export const ProvidersPage: React.FC = () => {
  const { t } = useI18n();
  const pushToast = useToastStore((s) => s.push);
  const [providers, setProviders] = useState<ProviderRow[]>([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState('');
  const [pluginType, setPluginType] = useState<ProviderCapability>('llm');
  const [baseUrl, setBaseUrl] = useState('https://api.openai.com/v1');
  const [model, setModel] = useState('gpt-4o-mini');
  const [apiKey, setApiKey] = useState('');
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; message: string }>>({});

  // Unified Edit / Clone modal state (Clone is only persisted on submit — Cancel creates nothing)
  const [providerModal, setProviderModal] = useState<{ mode: 'edit' | 'clone'; provider: ProviderRow } | null>(null);
  const [editName, setEditName] = useState('');
  const [editPluginType, setEditPluginType] = useState<ProviderCapability>('llm');
  const [editModel, setEditModel] = useState('');
  const [savingModel, setSavingModel] = useState(false);

  const normalizeCapability = (raw?: string): ProviderCapability => {
    if (raw === 'embedding' || raw === 'stt' || raw === 'tts') return raw;
    return 'llm';
  };

  const canFetchCreateModels = baseUrl.trim().length > 0;

  const refresh = async () => {
    const res = await api.get<ProviderRow[]>('/api/v1/providers');
    setProviders(res.data);
  };

  useEffect(() => {
    void refresh();
  }, []);

  const createProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.post('/api/v1/providers', {
      name,
      plugin_type: pluginType,
      plugin_subtype: SUBTYPE_BY_TYPE[pluginType] || 'openai_provider',
      config: { base_url: baseUrl.trim(), model: model.trim(), api_key: apiKey },
    });
    setModalOpen(false);
    setName('');
    setApiKey('');
    await refresh();
  };

  const openChangeModel = (p: ProviderRow) => {
    setProviderModal({ mode: 'edit', provider: p });
    setEditName(p.name || '');
    setEditPluginType(normalizeCapability(p.plugin_type));
    setEditModel(String(p.config?.model || ''));
  };

  const openCloneProvider = (p: ProviderRow) => {
    setProviderModal({ mode: 'clone', provider: p });
    setEditName(`${p.name || 'Provider'} (Copy)`);
    setEditPluginType(normalizeCapability(p.plugin_type));
    setEditModel(String(p.config?.model || ''));
  };

  const saveProviderModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!providerModal || !editName.trim() || !editModel.trim() || savingModel) return;
    setSavingModel(true);
    try {
      const payload = {
        name: editName.trim(),
        plugin_type: editPluginType,
        plugin_subtype: SUBTYPE_BY_TYPE[editPluginType] || 'openai_provider',
        config: { model: editModel.trim() },
      };
      if (providerModal.mode === 'clone') {
        await api.post(`/api/v1/providers/${providerModal.provider.id}/duplicate`, payload);
      } else {
        await api.put(`/api/v1/providers/${providerModal.provider.id}`, payload);
        setTestResults((prev) => {
          const next = { ...prev };
          delete next[providerModal.provider.id];
          return next;
        });
      }
      setProviderModal(null);
      await refresh();
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      pushToast(
        typeof detail === 'string'
          ? detail
          : providerModal.mode === 'clone'
            ? 'Could not clone provider.'
            : 'Could not update provider.',
        'error',
      );
    } finally {
      setSavingModel(false);
    }
  };

  const testProvider = async (id: string) => {
    setTestResults((r) => ({ ...r, [id]: { ok: true, message: 'Testing…' } }));
    const res = await api.post(`/api/v1/providers/${id}/test`);
    setTestResults((r) => ({ ...r, [id]: { ok: res.data.ok, message: res.data.message } }));
  };

  const remove = async (id: string) => {
    const ok = await confirmDialog({
      title: 'Delete Provider?',
      message: 'Are you sure you want to remove this upstream provider? Pipeline nodes using it will need another provider assigned.',
      confirmLabel: 'Delete Provider',
      variant: 'danger',
    });
    if (!ok) return;
    await api.delete(`/api/v1/providers/${id}`);
    await refresh();
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-5 sm:space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[#1E1D1B]">{t('providers.title')}</h1>
          <p className="text-xs sm:text-sm text-[#6E6A63] mt-1">{t('providers.subtitle')}</p>
        </div>
        <button
          onClick={() => setModalOpen(true)}
          className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#21201E] hover:bg-[#353330] text-[13px] font-medium text-white shadow-sm transition-colors w-full sm:w-auto"
        >
          <Plus className="w-3.5 h-3.5" /> {t('providers.addProvider')}
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {providers.map((p) => {
          const tr = testResults[p.id];
          return (
            <div
              key={p.id}
              className="rounded-2xl border border-[#EAE4DA] bg-white p-5 space-y-3 shadow-card"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-9 h-9 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
                    {p.plugin_type === 'stt' ? (
                      <Mic className="w-4 h-4" />
                    ) : p.plugin_type === 'tts' ? (
                      <Volume2 className="w-4 h-4" />
                    ) : p.plugin_type === 'embedding' ? (
                      <Layers className="w-4 h-4" />
                    ) : (
                      <Cpu className="w-4 h-4" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="font-semibold text-sm text-[#1E1D1B] truncate">{p.name}</div>
                    <div className="text-[11px] font-mono text-[#6E6A63] truncate">{p.config?.model}</div>
                  </div>
                </div>
                <span className="px-2.5 py-0.5 rounded-full bg-[#F2EFE8] text-[10px] font-semibold uppercase tracking-wider text-[#6E6A63] shrink-0">
                  {p.plugin_type}
                </span>
              </div>
              <div className="text-xs font-mono text-[#8A857C] truncate">{p.config?.base_url}</div>
              {tr && (
                <div className={`flex items-center gap-1.5 text-xs ${tr.ok ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {tr.ok ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0" /> : <XCircle className="w-3.5 h-3.5 shrink-0" />}
                  <span className="truncate">{tr.message}</span>
                </div>
              )}
              <div className="flex items-center justify-between gap-2 pt-2.5 border-t border-[#F0EBE1]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    onClick={() => testProvider(p.id)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] active:scale-[0.98] text-xs font-semibold text-[#5C5852] hover:text-[#D4622A] transition-all"
                  >
                    <Zap className="w-3 h-3" /> {t('providers.testConnection')}
                  </button>
                  <button
                    onClick={() => openChangeModel(p)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] active:scale-[0.98] text-xs font-semibold text-[#5C5852] hover:text-[#D4622A] transition-all"
                  >
                    <Pencil className="w-3 h-3" /> {t('providers.changeModel')}
                  </button>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => openCloneProvider(p)}
                    className="p-1.5 rounded-lg hover:bg-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B] transition-colors shrink-0"
                    title={t('providers.duplicate')}
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => remove(p.id)}
                    className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors shrink-0"
                    title={t('common.delete')}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Add Provider Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4">
          <form
            onSubmit={createProvider}
            className="w-full max-w-lg max-h-[90dvh] overflow-y-auto rounded-2xl border border-[#EAE4DA] bg-white p-5 sm:p-6 space-y-4 shadow-[0_24px_60px_rgba(30,29,27,0.18)]"
          >
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-bold text-[#1E1D1B]">{t('providers.addModalTitle')}</h2>
                <p className="text-xs text-[#6E6A63] mt-0.5">{t('providers.addModalSubtitle')}</p>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="p-1.5 rounded-full hover:bg-[#F2EFE8] text-[#6E6A63]"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {QUICK_PRESETS.map((pr) => (
                <button
                  key={pr.label}
                  type="button"
                  onClick={() => {
                    setName(pr.label);
                    setPluginType(pr.type);
                    setBaseUrl(pr.base_url);
                    setModel(pr.model);
                  }}
                  className="px-3 py-1 rounded-full bg-[#F7F5F0] hover:bg-[#FFF4ED] hover:border-[#F7945E] hover:text-[#D4622A] border border-[#E5DFD5] text-xs font-medium text-[#3F3D39] transition-colors"
                >
                  {pr.label}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#54514B] mb-1">Display Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="OpenAI Primary"
                  className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm text-[#1E1D1B]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#54514B] mb-1">Capability</label>
                <select
                  value={pluginType}
                  onChange={(e) => setPluginType(e.target.value as ProviderCapability)}
                  className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm text-[#1E1D1B]"
                >
                  <option value="llm">{t('providers.typeLlm')}</option>
                  <option value="embedding">{t('providers.typeEmbedding')}</option>
                  <option value="stt">{t('providers.typeStt')}</option>
                  <option value="tts">{t('providers.typeTts')}</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#54514B] mb-1">Base URL</label>
              <input
                required
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://api.openai.com/v1"
                className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-[#54514B] mb-1">API Key</label>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="sk-..."
                className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm font-mono text-[#1E1D1B]"
              />
            </div>

            <ModelSelectorField
              model={model}
              onChangeModel={setModel}
              canFetch={canFetchCreateModels}
              disabledHint="Add Base URL to browse models"
              resetKey={`create:${baseUrl}:${apiKey}`}
              onFetchModels={async () => {
                const res = await api.post<FetchModelsResp>('/api/v1/providers/fetch-models', {
                  base_url: baseUrl.trim(),
                  api_key: apiKey.trim(),
                });
                return res.data;
              }}
            />

            <div className="flex justify-end gap-2 pt-3 border-t border-[#F0EBE1]">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-3.5 py-2 rounded-lg text-[13px] font-medium text-[#6E6A63] hover:bg-[#F2EFE8] transition-colors"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-lg bg-[#21201E] hover:bg-[#353330] text-[13px] font-medium text-white shadow-sm transition-colors"
              >
                Save Provider
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit / Clone Provider Modal (everything editable except Base URL & API Key) */}
      {providerModal && (
        <div className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4">
          <form
            onSubmit={saveProviderModal}
            className="w-full max-w-lg max-h-[90dvh] overflow-y-auto rounded-2xl border border-[#EAE4DA] bg-white p-5 sm:p-6 space-y-4 shadow-[0_24px_60px_rgba(30,29,27,0.18)]"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-bold text-[#1E1D1B] truncate">
                    {providerModal.mode === 'clone' ? t('providers.cloneModalTitle') : t('providers.editModalTitle')}
                  </h2>
                  <span className="px-2 py-0.5 rounded-full bg-[#F2EFE8] text-[10px] font-semibold uppercase tracking-wider text-[#6E6A63]">
                    {editPluginType}
                  </span>
                </div>
                <p className="text-xs text-[#6E6A63] mt-0.5 truncate">
                  <span className="font-mono">{providerModal.provider.config?.base_url}</span>
                </p>
              </div>
              <button
                type="button"
                onClick={() => setProviderModal(null)}
                className="p-1.5 rounded-full hover:bg-[#F2EFE8] text-[#6E6A63] shrink-0"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#54514B]">{t('providers.providerName')}</label>
                <input
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  placeholder="e.g. OpenAI GPT-4o"
                  className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm text-[#1E1D1B]"
                />
              </div>
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#54514B]">{t('providers.capability')}</label>
                <select
                  value={editPluginType}
                  onChange={(e) => setEditPluginType(e.target.value as ProviderCapability)}
                  className="w-full rounded-2xl border border-[#E5DFD5] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none px-3.5 py-2 text-sm text-[#1E1D1B]"
                >
                  <option value="llm">{t('providers.typeLlm')}</option>
                  <option value="embedding">{t('providers.typeEmbedding')}</option>
                  <option value="stt">{t('providers.typeStt')}</option>
                  <option value="tts">{t('providers.typeTts')}</option>
                </select>
              </div>
            </div>

            <ModelSelectorField
              model={editModel}
              onChangeModel={setEditModel}
              canFetch={true}
              resetKey={`${providerModal.mode}:${providerModal.provider.id}`}
              onFetchModels={async () => {
                const res = await api.post<FetchModelsResp>(`/api/v1/providers/${providerModal.provider.id}/fetch-models`);
                return res.data;
              }}
            />

            <div className="flex justify-end gap-2 pt-3 border-t border-[#F0EBE1]">
              <button
                type="button"
                onClick={() => setProviderModal(null)}
                className="px-3.5 py-2 rounded-lg text-[13px] font-medium text-[#6E6A63] hover:bg-[#F2EFE8] transition-colors"
              >
                {t('common.cancel')}
              </button>
              <button
                type="submit"
                disabled={!editName.trim() || !editModel.trim() || savingModel}
                className="px-4 py-2 rounded-lg bg-[#21201E] hover:bg-[#353330] disabled:opacity-50 text-[13px] font-medium text-white shadow-sm transition-colors"
              >
                {savingModel
                  ? t('common.saving')
                  : providerModal.mode === 'clone'
                    ? t('providers.cloneConfirm')
                    : t('providers.saveChanges')}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
