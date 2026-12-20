import React, { useMemo, useState } from 'react';
import {
  Check,
  Edit3,
  MessageSquare,
  MessageSquarePlus,
  Pin,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import type { ChatSessionSummary } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';
import { NewChatModal, type ExposedModel } from './NewChatModal';
import { formatRelativeTime, stripPreviewMarkdown } from './chatUtils';

interface SessionSelectionViewProps {
  sessions: ChatSessionSummary[];
  sessionsLoading: boolean;
  models: ExposedModel[];
  newChatModalOpen: boolean;
  creatingChat: boolean;
  onOpenNewChatModal: () => void;
  onCloseNewChatModal: () => void;
  onCreateChatForPipeline: (model: ExposedModel) => void;
  onSelectSession: (session: ChatSessionSummary) => void;
  onRenameSession: (id: string, title: string) => void;
  onTogglePin: (session: ChatSessionSummary) => void;
  onDeleteSession: (id: string) => void;
}

export const SessionSelectionView: React.FC<SessionSelectionViewProps> = ({
  sessions,
  sessionsLoading,
  models,
  newChatModalOpen,
  creatingChat,
  onOpenNewChatModal,
  onCloseNewChatModal,
  onCreateChatForPipeline,
  onSelectSession,
  onRenameSession,
  onTogglePin,
  onDeleteSession,
}) => {
  const { t } = useI18n();
  const [search, setSearch] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState('');

  const filteredSessions = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) =>
        (s.title || '').toLowerCase().includes(q) ||
        (s.model_slug || '').toLowerCase().includes(q) ||
        (s.last_message_preview || '').toLowerCase().includes(q),
    );
  }, [sessions, search]);

  return (
    <div className="h-full overflow-y-auto bg-[#F7F5F0] text-[#1E1D1B]">
      <NewChatModal
        open={newChatModalOpen}
        models={models}
        creating={creatingChat}
        onSelectPipeline={onCreateChatForPipeline}
        onClose={onCloseNewChatModal}
      />

      <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-5 sm:space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[#1E1D1B]">{t('chat.title')}</h1>
              <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-[#FFF4ED] border border-[#FCCCA9] text-[#C85F28]">
                {sessions.length}
              </span>
            </div>
            <p className="text-xs sm:text-sm text-[#6E6A63] mt-1">
              {t('chat.subtitle')}
            </p>
          </div>
          <button
            type="button"
            onClick={onOpenNewChatModal}
            className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#21201E] hover:bg-[#353330] text-white text-[13px] font-medium shadow-sm transition-colors w-full sm:w-auto"
          >
            <MessageSquarePlus className="w-3.5 h-3.5" /> {t('chat.newChat')}
          </button>
        </div>

        {sessions.length > 0 && (
          <div className="relative max-w-md">
            <Search className="w-4 h-4 text-[#8E8980] absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('chat.searchPlaceholder')}
              className="w-full rounded-full border border-[#EAE4DA] bg-white pl-10 pr-4 py-2.5 text-sm text-[#1E1D1B] placeholder:text-[#9A948A] shadow-card focus:border-[#F7945E] focus:outline-none"
            />
          </div>
        )}

        {sessionsLoading && sessions.length === 0 ? (
          <div className="py-16 text-center text-sm text-[#7A746B]">{t('chat.loadingSessions')}</div>
        ) : sessions.length === 0 ? (
          <div className="max-w-md mx-auto pt-8 text-center space-y-5">
            <div className="w-14 h-14 rounded-3xl bg-white border border-[#EAE4DA] shadow-soft mx-auto flex items-center justify-center text-[#F7945E]">
              <MessageSquarePlus className="w-7 h-7" />
            </div>
            <div className="space-y-1.5">
              <p className="text-base font-bold text-[#1E1D1B]">{t('chat.noChatsYet')}</p>
              <p className="text-xs text-[#6E6A63] leading-relaxed">
                {t('chat.noChatsDesc')}
              </p>
            </div>
            {models.length > 0 ? (
              <div className="space-y-2 text-left">
                {models.slice(0, 4).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    disabled={creatingChat}
                    onClick={() => onCreateChatForPipeline(m)}
                    className="w-full rounded-2xl border border-[#EAE4DA] bg-white hover:border-[#F7945E] p-3.5 flex items-center gap-3 shadow-card transition-all text-left"
                  >
                    <span className="w-9 h-9 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
                      <Sparkles className="w-4 h-4" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-bold font-mono text-[#1E1D1B] truncate">{m.id}</div>
                      {m.description && (
                        <div className="text-[11px] text-[#7A746B] line-clamp-1">{m.description}</div>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <button
                type="button"
                onClick={onOpenNewChatModal}
                className="px-5 py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold shadow-card"
              >
                {t('chat.choosePipeline')}
              </button>
            )}
          </div>
        ) : filteredSessions.length === 0 ? (
          <div className="py-12 text-center text-sm text-[#7A746B]">
            {t('chat.noMatch', { query: search })}
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
            {filteredSessions.map((s) => {
              const isEditing = editingId === s.id;
              const quizActive =
                s.has_active_quiz ??
                (s.progression_phase === 'test_in_progress' ||
                  s.progression_phase === 'welcome_test_in_progress' ||
                  s.progression_phase === 'step_test_in_progress' ||
                  s.progression_phase === 'step_check_in_progress');
              return (
                <div
                  key={s.id}
                  onClick={() => {
                    if (!isEditing) onSelectSession(s);
                  }}
                  className="group rounded-3xl border border-[#EAE4DA] bg-white hover:border-[#F7945E] p-4 shadow-card hover:shadow-soft cursor-pointer transition-all flex flex-col justify-between gap-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      {isEditing ? (
                        <div className="flex items-center gap-1 flex-1" onClick={(e) => e.stopPropagation()}>
                          <input
                            autoFocus
                            value={draftTitle}
                            onChange={(e) => setDraftTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                const trimmed = draftTitle.trim();
                                if (trimmed) onRenameSession(s.id, trimmed);
                                setEditingId(null);
                              }
                              if (e.key === 'Escape') setEditingId(null);
                            }}
                            className="flex-1 min-w-0 rounded-xl border border-[#F7945E] bg-[#FCFBF8] px-2.5 py-1 text-xs text-[#1E1D1B] focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              const trimmed = draftTitle.trim();
                              if (trimmed) onRenameSession(s.id, trimmed);
                              setEditingId(null);
                            }}
                            className="p-1.5 text-[#2E8B57]"
                          >
                            <Check className="w-4 h-4" />
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center gap-2 min-w-0 flex-1">
                          <span className="w-8 h-8 rounded-2xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
                            <MessageSquare className="w-4 h-4" />
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1">
                              {s.pinned && <Pin className="w-3 h-3 text-[#E57A42] shrink-0" />}
                              <span className="text-sm font-bold text-[#1E1D1B] truncate">
                                {s.title || 'New Chat'}
                              </span>
                            </div>
                            <span className="text-[11px] text-[#9A948A]">{formatRelativeTime(s.updated_at)}</span>
                          </div>
                        </div>
                      )}
                    </div>

                    {s.last_message_preview ? (
                      <p className="text-xs text-[#6E6A63] line-clamp-2 leading-relaxed">
                        {stripPreviewMarkdown(s.last_message_preview)}
                      </p>
                    ) : (
                      <p className="text-xs text-[#9A948A] italic">{t('chat.noMessagesYet')}</p>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-2.5 border-t border-[#F0EBE1]">
                    <div className="flex items-center flex-wrap gap-1.5 min-w-0">
                      {s.model_slug && (
                        <span className="text-[10px] font-mono font-semibold px-2.5 py-0.5 rounded-full bg-[#F7F5F0] border border-[#EAE4DA] text-[#5C5852] truncate max-w-[150px]">
                          {s.model_slug}
                        </span>
                      )}
                      {s.progression_stage && (
                        <span className="text-[10px] font-semibold px-2.5 py-0.5 rounded-full bg-[#FFF4ED] border border-[#FCCCA9] text-[#C85F28]">
                          {s.progression_stage}
                          {s.progression_readiness !== null && s.progression_readiness !== undefined
                            ? ` · ${s.progression_readiness}%`
                            : ''}
                        </span>
                      )}
                      {quizActive && (
                        <span className="text-[10px] font-semibold px-2.5 py-0.5 rounded-full bg-[#EAF6EF] border border-[#BFE3CE] text-[#236B42]">
                          {t('chat.quizReady')}
                        </span>
                      )}
                    </div>

                    {!isEditing && (
                      <div
                        className="flex items-center gap-1 shrink-0"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          title={s.pinned ? t('chat.unpin') : t('chat.pin')}
                          onClick={() => onTogglePin(s)}
                          className={`p-1.5 rounded-lg hover:bg-[#EAE4DA] transition-colors ${
                            s.pinned ? 'text-[#E57A42]' : 'text-[#6E6A63] hover:text-[#1E1D1B]'
                          }`}
                        >
                          <Pin className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          title={t('chat.rename')}
                          onClick={() => {
                            setEditingId(s.id);
                            setDraftTitle(s.title);
                          }}
                          className="p-1.5 rounded-lg hover:bg-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B] transition-colors"
                        >
                          <Edit3 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          title={t('chat.deleteChat')}
                          onClick={() => {
                            void (async () => {
                              const ok = await confirmDialog({
                                title: t('chat.deleteConfirmTitle', { title: s.title || t('chat.newChat') }),
                                message: t('chat.deleteConfirmBody'),
                                confirmLabel: t('chat.deleteConfirmBtn'),
                                variant: 'danger',
                              });
                              if (ok) onDeleteSession(s.id);
                            })();
                          }}
                          className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
