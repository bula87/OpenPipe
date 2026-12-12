import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Copy, Play, Plus, Sparkles, Trash2, Workflow } from 'lucide-react';
import { api, type PipelineRow, type PipelineTemplate } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';

export const PipelinesPage: React.FC = () => {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [pipelines, setPipelines] = useState<PipelineRow[]>([]);
  const [templates, setTemplates] = useState<PipelineTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [selectedTpl, setSelectedTpl] = useState('spanish_teacher');
  const [newName, setNewName] = useState('');
  const [newSlug, setNewSlug] = useState('');

  const refresh = async () => {
    setLoading(true);
    try {
      const [pRes, tRes] = await Promise.all([
        api.get<PipelineRow[]>('/api/v1/pipelines'),
        api.get<PipelineTemplate[]>('/api/v1/pipelines/templates'),
      ]);
      setPipelines(pRes.data);
      setTemplates(tRes.data);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void refresh();
  }, []);

  const createFromTemplate = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await api.post<PipelineRow>('/api/v1/pipelines/from-template', {
      template_id: selectedTpl,
      name: newName.trim() || undefined,
      model_slug: newSlug.trim() || undefined,
    });
    setModalOpen(false);
    setNewName('');
    setNewSlug('');
    navigate(`/pipelines/${res.data.id}/dag`);
  };

  const toggleEnabled = async (p: PipelineRow) => {
    await api.put(`/api/v1/pipelines/${p.id}`, { is_enabled: !p.is_enabled });
    await refresh();
  };

  const duplicate = async (p: PipelineRow) => {
    await api.post(`/api/v1/pipelines/${p.id}/duplicate`, {});
    await refresh();
  };

  const remove = async (p: PipelineRow) => {
    const ok = await confirmDialog({
      title: `Delete "${p.name}"?`,
      message: 'This pipeline and its DAG configuration will be permanently deleted.',
      confirmLabel: 'Delete Pipeline',
      variant: 'danger',
    });
    if (!ok) return;
    await api.delete(`/api/v1/pipelines/${p.id}`);
    await refresh();
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-5 sm:space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">{t('pipelines.title')}</h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-1">{t('pipelines.subtitle')}</p>
        </div>
        <button
          onClick={() => setModalOpen(true)}
          className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[13px] font-medium text-white shadow-sm w-full sm:w-auto"
        >
          <Plus className="w-3.5 h-3.5" /> {t('pipelines.fromTemplate')}
        </button>
      </div>

      {loading ? (
        <div className="text-sm text-slate-400">{t('pipelines.loading')}</div>
      ) : pipelines.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-12 text-center space-y-4">
          <Workflow className="w-10 h-10 text-indigo-400 mx-auto" />
          <div>
            <h2 className="text-lg font-semibold">{t('pipelines.title')}</h2>
            <p className="text-sm text-slate-400 mt-1">{t('pipelines.empty')}</p>
          </div>
          <button
            onClick={() => setModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[13px] font-medium text-white"
          >
            <Sparkles className="w-3.5 h-3.5" /> {t('pipelines.fromTemplate')}
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {pipelines.map((p) => (
            <div
              key={p.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 flex flex-col justify-between gap-4 hover:border-slate-700 shadow-card transition-colors"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <button
                    onClick={() => navigate(`/pipelines/${p.id}/dag`)}
                    className="text-left font-semibold text-slate-100 hover:text-indigo-400 transition-colors"
                  >
                    {p.name}
                  </button>
                  <button
                    onClick={() => toggleEnabled(p)}
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border transition-colors ${
                      p.is_enabled
                        ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                        : 'bg-slate-800 text-slate-400 border-slate-700'
                    }`}
                  >
                    {p.is_enabled ? t('common.enabled') : t('common.disabled')}
                  </button>
                </div>
                {p.description && <p className="text-xs text-slate-400 line-clamp-2">{p.description}</p>}
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {p.exposed_models.map((slug) => (
                    <span
                      key={slug}
                      className="px-2 py-0.5 rounded bg-indigo-500/15 border border-indigo-500/30 text-[11px] font-mono text-indigo-300"
                    >
                      {slug}
                    </span>
                  ))}
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-[11px] text-slate-400">
                    {t('pipelines.nodesCount', { count: (p.dag_json?.nodes || []).length })}
                  </span>
                </div>
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-slate-800/80">
                <button
                  onClick={() => navigate(`/pipelines/${p.id}/dag`)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] active:scale-[0.98] text-xs font-semibold text-[#5C5852] hover:text-[#D4622A] transition-all"
                >
                  {t('pipelines.openEditor')}
                </button>
                <div className="flex items-center gap-1">
                  {p.is_enabled && p.exposed_models[0] && (
                    <button
                      title={t('pipelines.openChat')}
                      onClick={() => navigate(`/playground?model=${encodeURIComponent(p.exposed_models[0])}`)}
                      className="p-1.5 rounded-lg hover:bg-[#EAE4DA] text-emerald-600 transition-colors"
                    >
                      <Play className="w-3.5 h-3.5" />
                    </button>
                  )}
                  <button title={t('pipelines.duplicate')} onClick={() => duplicate(p)} className="p-1.5 rounded-lg hover:bg-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B] transition-colors">
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                  <button title={t('common.delete')} onClick={() => remove(p)} className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4">
          <form onSubmit={createFromTemplate} className="w-full max-w-xl max-h-[90dvh] overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5 sm:p-6 space-y-4 shadow-2xl">
            <h2 className="text-lg font-semibold">{t('pipelines.createModalTitle')}</h2>
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {templates.map((tpl) => (
                <label
                  key={tpl.id}
                  className={`block rounded-lg border p-3 cursor-pointer transition-colors ${
                    selectedTpl === tpl.id
                      ? 'border-indigo-500 bg-indigo-500/10'
                      : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="tpl"
                      checked={selectedTpl === tpl.id}
                      onChange={() => setSelectedTpl(tpl.id)}
                    />
                    <span className="text-sm font-medium text-slate-100">{tpl.name}</span>
                    <span className="ml-auto text-[11px] font-mono text-slate-400">{t('pipelines.nodesCount', { count: tpl.node_count })}</span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1 pl-5">{tpl.description}</p>
                </label>
              ))}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-300 mb-1">{t('pipelines.nameOptional')}</label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="My Spanish Teacher"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">{t('pipelines.slugOptional')}</label>
                <input
                  value={newSlug}
                  onChange={(e) => setNewSlug(e.target.value)}
                  placeholder="spanish-teacher"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm font-mono"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setModalOpen(false)} className="px-3.5 py-2 rounded-lg text-[13px] text-slate-300 hover:bg-slate-800">
                {t('common.cancel')}
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[13px] font-medium text-white">
                {t('pipelines.createAndOpen')}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
