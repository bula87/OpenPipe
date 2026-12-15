import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, MessageSquarePlus, Mic, Search, Sparkles, Volume2, Workflow, X } from 'lucide-react';
import { useI18n } from '../../i18n';

export interface ExposedModel {
  id: string;
  description?: string;
  pipeline_id?: string;
  has_stt?: boolean;
  has_tts?: boolean;
}

interface NewChatModalProps {
  open: boolean;
  models: ExposedModel[];
  creating?: boolean;
  onSelectPipeline: (model: ExposedModel) => void;
  onClose: () => void;
}

export const NewChatModal: React.FC<NewChatModalProps> = ({
  open,
  models,
  creating = false,
  onSelectPipeline,
  onClose,
}) => {
  const { t } = useI18n();
  const [search, setSearch] = useState('');

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return models;
    return models.filter(
      (m) =>
        m.id.toLowerCase().includes(q) ||
        (m.description || '').toLowerCase().includes(q),
    );
  }, [models, search]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-lg max-h-[88dvh] overflow-hidden rounded-3xl border border-[#EAE4DA] bg-white shadow-[0_24px_60px_rgba(30,29,27,0.18)] flex flex-col"
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-[#EAE4DA] flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-9 h-9 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
              <MessageSquarePlus className="w-4 h-4" />
            </span>
            <div className="min-w-0">
              <h2 className="text-base font-bold text-[#1E1D1B] truncate">{t('chat.newChatModalTitle')}</h2>
              <p className="text-xs text-[#6E6A63] truncate">{t('chat.newChatModalSubtitle')}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('common.close')}
            className="p-2 rounded-full hover:bg-[#F2EFE8] text-[#6E6A63] hover:text-[#1E1D1B] shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Search (when > 4 pipelines) */}
        {models.length > 4 && (
          <div className="px-5 pt-3.5 shrink-0">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#8E8980] absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                autoFocus
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t('chat.filterPipelines')}
                className="w-full rounded-full border border-[#EAE4DA] bg-[#FAF8F4] focus:bg-white focus:border-[#F7945E] focus:outline-none pl-9 pr-3.5 py-2 text-xs text-[#1E1D1B]"
              />
            </div>
          </div>
        )}

        {/* Pipeline List */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-2.5">
          {models.length === 0 ? (
            <div className="rounded-2xl border border-[#EAE4DA] bg-[#FAF8F4] p-6 text-center space-y-3">
              <div className="w-10 h-10 rounded-2xl bg-white border border-[#EAE4DA] mx-auto flex items-center justify-center text-[#E57A42]">
                <Workflow className="w-5 h-5" />
              </div>
              <div className="space-y-1">
                <p className="text-sm font-bold text-[#1E1D1B]">{t('chat.noPipelinesTitle')}</p>
                <p className="text-xs text-[#6E6A63] max-w-xs mx-auto leading-relaxed">
                  {t('chat.noPipelinesAvailable')}
                </p>
              </div>
              <Link
                to="/pipelines"
                onClick={onClose}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#21201E] hover:bg-[#33312E] text-white text-xs font-semibold"
              >
                {t('chat.goToPipelines')} <ArrowRight className="w-3.5 h-3.5 text-[#F7945E]" />
              </Link>
            </div>
          ) : filtered.length === 0 ? (
            <div className="py-8 text-center text-xs text-[#7A746B]">
              {t('chat.noPipelinesMatch', { query: search })}
            </div>
          ) : (
            filtered.map((m) => (
              <button
                key={m.id}
                type="button"
                disabled={creating}
                onClick={() => onSelectPipeline(m)}
                className="w-full text-left group rounded-2xl border border-[#EAE4DA] bg-[#FCFBF8] hover:bg-[#FFFBF8] hover:border-[#F7945E] p-3.5 sm:p-4 flex items-start justify-between gap-3 transition-all shadow-card disabled:opacity-50"
              >
                <div className="flex items-start gap-3 min-w-0">
                  <span className="w-9 h-9 rounded-2xl bg-[#FFF4ED] group-hover:bg-[#F7945E] text-[#E57A42] group-hover:text-white flex items-center justify-center shrink-0 transition-colors mt-0.5">
                    <Sparkles className="w-4 h-4" />
                  </span>
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-sm font-bold text-[#1E1D1B] font-mono truncate">{m.id}</span>
                      {m.has_stt && (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-[#EFF7F9] border border-[#CDE6EC] px-1.5 py-0.5 text-[10px] font-semibold text-[#1B6B7A]">
                          <Mic className="w-2.5 h-2.5" /> STT
                        </span>
                      )}
                      {m.has_tts && (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-[#FFF4ED] border border-[#FCD9C2] px-1.5 py-0.5 text-[10px] font-semibold text-[#C85F28]">
                          <Volume2 className="w-2.5 h-2.5" /> TTS
                        </span>
                      )}
                    </div>
                    {m.description && (
                      <p className="text-xs text-[#6E6A63] leading-relaxed line-clamp-2">{m.description}</p>
                    )}
                  </div>
                </div>
                <span className="w-7 h-7 rounded-full bg-white border border-[#EAE4DA] group-hover:border-[#F7945E] group-hover:bg-[#F7945E] text-[#8E8980] group-hover:text-white flex items-center justify-center shrink-0 mt-1 transition-colors">
                  <ArrowRight className="w-3.5 h-3.5" />
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
