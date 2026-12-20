import React, { useState } from 'react';
import {
  Check,
  Edit3,
  MessageSquare,
  Pin,
  Plus,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import type { ChatSessionSummary } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';

interface SessionSidebarProps {
  sessions: ChatSessionSummary[];
  activeSessionId: string | null;
  loading?: boolean;
  onSelect: (session: ChatSessionSummary) => void;
  onCreateNew: () => void;
  onRename: (sessionId: string, title: string) => void;
  onTogglePin: (session: ChatSessionSummary) => void;
  onDelete: (sessionId: string) => void;
  onCloseMobile?: () => void;
}

function isQuizActivePhase(phase?: string | null): boolean {
  return (
    phase === 'test_in_progress' ||
    phase === 'welcome_test_in_progress' ||
    phase === 'step_test_in_progress' ||
    phase === 'step_check_in_progress'
  );
}

function stripMarkdownPreview(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/#{1,6}\s+/g, '')
    .replace(/(\*\*|__|~~|`)/g, '')
    .replace(/\*([^*\n]+)\*/g, '$1')
    .replace(/\*/g, '')
    .replace(/\|/g, ' ')
    .replace(/^\s*[-+>]+\s+/gm, '')
    .replace(/---+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function formatShortTime(iso?: string | null): string {
  if (!iso) return '';
  try {
    const normalized = /([zZ]|[+-]\d{2}:\d{2})$/.test(iso) ? iso : `${iso}Z`;
    const d = new Date(normalized);
    const diffMs = Math.max(0, Date.now() - d.getTime());
    const mins = Math.floor(diffMs / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h`;
    const days = Math.floor(hrs / 24);
    if (days < 7) return `${days}d`;
    return d.toLocaleDateString();
  } catch {
    return '';
  }
}

export const SessionSidebar: React.FC<SessionSidebarProps> = ({
  sessions,
  activeSessionId,
  loading = false,
  onSelect,
  onCreateNew,
  onRename,
  onTogglePin,
  onDelete,
  onCloseMobile,
}) => {
  const { t } = useI18n();
  const [search, setSearch] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState('');

  const filtered = search.trim()
    ? sessions.filter((s) => {
        const q = search.trim().toLowerCase();
        return (
          s.title.toLowerCase().includes(q) ||
          s.model_slug.toLowerCase().includes(q) ||
          s.last_message_preview.toLowerCase().includes(q)
        );
      })
    : sessions;

  const commitRename = (sid: string) => {
    const trimmed = draftTitle.trim();
    if (trimmed) onRename(sid, trimmed);
    setEditingId(null);
  };

  return (
    <div className="flex flex-col h-full bg-[#F2EFE8] text-[#1E1D1B]">
      {/* Header */}
      <div className="p-3.5 border-b border-[#EAE4DA] space-y-2.5 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <MessageSquare className="w-4 h-4 text-[#E57A42]" />
            <span className="text-xs font-bold tracking-tight text-[#1E1D1B]">
              {t('chat.savedChats')}
            </span>
            <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-[#F7945E]/20 text-[#C85F28]">
              {sessions.length}
            </span>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onCreateNew}
              className="px-3 py-1.5 rounded-lg bg-[#21201E] hover:bg-[#353330] text-white text-xs font-medium flex items-center gap-1 shadow-sm transition-colors"
            >
              <Plus className="w-3.5 h-3.5" /> {t('chat.newShort')}
            </button>
            {onCloseMobile && (
              <button
                type="button"
                onClick={onCloseMobile}
                className="p-1.5 rounded-full bg-white border border-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B] lg:hidden"
                aria-label="Close sessions"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {/* Dribbble-style pure white rounded search pill */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#8E8980] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('chat.searchSavedPlaceholder')}
            className="w-full rounded-full border border-[#EAE4DA] bg-white pl-8 pr-3 py-2 text-xs text-[#1E1D1B] placeholder:text-[#9A948A] shadow-card focus:border-[#F7945E] focus:outline-none"
          />
        </div>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
        {loading && sessions.length === 0 && (
          <div className="text-center text-xs text-[#8E8980] py-8">{t('chat.loadingSessions')}</div>
        )}
        {!loading && filtered.length === 0 && (
          <div className="text-center text-xs text-[#7A746B] py-8 px-3">
            {t('chat.noSavedChatsSidebar')}
          </div>
        )}

        {filtered.map((s) => {
          const isActive = s.id === activeSessionId;
          const quizLive = s.has_active_quiz ?? isQuizActivePhase(s.progression_phase);
          const isEditing = editingId === s.id;

          return (
            <div
              key={s.id}
              onClick={() => {
                if (!isEditing) onSelect(s);
              }}
              className={`group rounded-2xl border p-3 cursor-pointer transition-all space-y-1.5 ${
                isActive
                  ? 'border-[#F7945E] bg-white shadow-soft'
                  : 'border-[#EAE4DA] bg-white/75 hover:bg-white hover:border-[#DCD4C8]'
              }`}
            >
              <div className="flex items-start justify-between gap-1.5">
                {isEditing ? (
                  <div className="flex items-center gap-1 flex-1" onClick={(e) => e.stopPropagation()}>
                    <input
                      autoFocus
                      value={draftTitle}
                      onChange={(e) => setDraftTitle(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') commitRename(s.id);
                        if (e.key === 'Escape') setEditingId(null);
                      }}
                      className="flex-1 min-w-0 rounded-lg border border-[#F7945E] bg-[#FCFBF8] px-2 py-0.5 text-xs text-[#1E1D1B] focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => commitRename(s.id)}
                      className="p-1 text-[#2E8B57]"
                    >
                      <Check className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1">
                      {s.pinned && <Pin className="w-3 h-3 text-[#E57A42] shrink-0" />}
                      <span className="text-xs font-semibold truncate text-[#1E1D1B]">
                        {s.title || 'New Chat'}
                      </span>
                    </div>
                  </div>
                )}

                {!isEditing && (
                  <div
                    className="flex items-center gap-0.5 shrink-0"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <button
                      type="button"
                      title={s.pinned ? 'Unpin' : 'Pin'}
                      onClick={() => onTogglePin(s)}
                      className={`p-1.5 rounded-lg hover:bg-[#EAE4DA] transition-colors ${s.pinned ? 'text-[#E57A42]' : 'text-[#6E6A63] hover:text-[#1E1D1B]'}`}
                    >
                      <Pin className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Rename"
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
                      title="Delete chat"
                      onClick={() => {
                        void (async () => {
                          const ok = await confirmDialog({
                            title: `Delete "${s.title || 'New Chat'}"?`,
                            message: 'This chat session and all of its saved progress and quizzes will be permanently deleted.',
                            confirmLabel: 'Delete Chat',
                            variant: 'danger',
                          });
                          if (ok) onDelete(s.id);
                        })();
                      }}
                      className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                )}
              </div>

              <div className="flex items-center flex-wrap gap-1">
                {s.model_slug && (
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-[#F7F5F0] border border-[#EAE4DA] text-[#5C5852] truncate max-w-[125px]">
                    {s.model_slug}
                  </span>
                )}
                {s.progression_stage && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#FFF4ED] border border-[#FCCCA9] text-[#C85F28]">
                    {s.progression_stage}
                    {s.progression_readiness !== null && s.progression_readiness !== undefined
                      ? ` · ${s.progression_readiness}%`
                      : ''}
                  </span>
                )}
                {quizLive && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#EAF6EF] border border-[#BFE3CE] text-[#236B42]">
                    Quiz
                  </span>
                )}
                <span className="text-[10px] text-[#9A948A] ml-auto">{formatShortTime(s.updated_at)}</span>
              </div>

              {s.last_message_preview && (
                <div className="text-[11px] text-[#7A746B] line-clamp-1">
                  {stripMarkdownPreview(s.last_message_preview)}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
