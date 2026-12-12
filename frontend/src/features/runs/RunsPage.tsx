import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, RefreshCw } from 'lucide-react';
import { api, type RunTrace } from '../../api/client';
import { useI18n } from '../../i18n';

export const RunsPage: React.FC = () => {
  const { t } = useI18n();
  const [runs, setRuns] = useState<any[]>([]);
  const [selected, setSelected] = useState<RunTrace | null>(null);

  const refresh = async () => {
    const res = await api.get('/api/v1/runs');
    setRuns(res.data);
  };

  useEffect(() => {
    void refresh();
  }, []);

  const inspect = async (runId: string) => {
    const res = await api.get<RunTrace>(`/api/v1/runs/${runId}`);
    setSelected(res.data);
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-5 sm:space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">{t('runs.title')}</h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-1">{t('runs.subtitle')}</p>
        </div>
        <button
          onClick={refresh}
          className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#21201E] hover:bg-[#353330] text-[13px] font-medium text-white shadow-sm transition-colors w-full sm:w-auto"
        >
          <RefreshCw className="w-3.5 h-3.5" /> {t('runs.refresh')}
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-2">
          {runs.length === 0 && <div className="text-sm text-slate-500">{t('runs.empty')}</div>}
          {runs.map((r) => (
            <div
              key={r.run_id}
              onClick={() => inspect(r.run_id)}
              className={`p-3.5 rounded-2xl border shadow-card cursor-pointer flex items-center justify-between gap-3 ${
                selected?.run_id === r.run_id
                  ? 'border-indigo-500 bg-indigo-500/10'
                  : 'border-slate-800 bg-slate-900/60 hover:border-slate-700'
              }`}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-indigo-300">{r.model_slug}</span>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded ${r.status === 'ok' ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'}`}>
                    {r.status}
                  </span>
                  {r.failover_used && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 flex items-center gap-1">
                      <AlertTriangle className="w-3 h-3" /> failover
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-slate-500 mt-0.5 truncate">
                  {t('runs.sessionPrefix')}: {r.session_id} · {r.pipeline_name}
                </div>
              </div>
              <div className="text-right font-mono text-xs text-slate-300 shrink-0">
                <div>{r.total_ms} ms</div>
                <div className="text-[10px] text-slate-500">{r.total_tokens} tok</div>
              </div>
            </div>
          ))}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-3 h-fit shadow-card">
          <div className="flex items-center gap-2 border-b border-slate-800 pb-2">
            <Activity className="w-4 h-4 text-indigo-400" />
            <span className="text-sm font-semibold">{t('runs.traceDetails')}</span>
          </div>
          {!selected ? (
            <p className="text-xs text-slate-500">{t('runs.selectPrompt')}</p>
          ) : (
            <div className="space-y-2">
              {selected.steps.map((s, i) => (
                <div key={i} className="p-2 rounded bg-slate-950 border border-slate-800 text-xs">
                  <div className="flex justify-between">
                    <span className="font-medium text-slate-200">{s.node_name}</span>
                    <span className="font-mono text-slate-400">{s.duration_ms} ms</span>
                  </div>
                  {s.summary && <div className="text-[11px] font-mono text-indigo-300 mt-0.5">{s.summary}</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
