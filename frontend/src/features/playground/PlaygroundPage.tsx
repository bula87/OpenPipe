import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ClipboardCheck,
  CornerDownRight,
  Loader2,
  Maximize2,
  MessageSquare,
  MessageSquarePlus,
  Mic,
  PanelLeft,
  Paperclip,
  Send,
  Sparkles,
  Square,
  Trash2,
  TrendingUp,
  Volume1,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import {
  api,
  type ChatSessionDetail,
  type ChatSessionSummary,
  type RunTrace,
} from '../../api/client';
import { ExamRunner } from '../../components/exam/ExamRunner';
import { ExamResultCard } from '../../components/exam/ExamResultCard';
import { MarkdownContent, buildPhraseKey } from '../../components/MarkdownContent';
import {
  EXAM_SUBMISSION_PREFIX,
  buildExamCancelMessage,
  extractSubmittedExamId,
  getActiveExams,
  type ExamPayload,
  type ExamResult,
  type ProgressionApiResponse,
} from '../../components/exam/types';
import { AudioBubblePlayer } from './AudioBubblePlayer';
import { NewChatModal, type ExposedModel } from './NewChatModal';
import { ProgressionPanel } from './ProgressionPanel';
import { SessionSidebar } from './SessionSidebar';
import { SessionSelectionView } from './SessionSelectionView';
import { UserSettingsCard, type UserSettingsApiResponse } from './UserSettingsCard';
import { confirmDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';
import {
  type ChatAudioPayload,
  type ChatMsg,
  audioPayloadToBlobUrl,
  formatMessageTimestamp,
  parseOpenAISseLine,
} from './chatUtils';
import { buildContextualQuickReplies } from './quickReplies';

export { parseOpenAISseLine };

type AudioResponseMode = 'manual' | 'no_autoplay' | 'autoplay';
const AUTOPLAY_SESSION_STORAGE_KEY = 'openpipe_audio_autoplay_by_session';

function loadSessionAutoPlayMode(sessionId: string | null): AudioResponseMode {
  if (!sessionId) return 'manual';
  try {
    const raw = localStorage.getItem(AUTOPLAY_SESSION_STORAGE_KEY);
    if (raw) {
      const map = JSON.parse(raw);
      const v = map && typeof map === 'object' ? map[sessionId] : undefined;
      if (v === 'manual' || v === 'no_autoplay' || v === 'autoplay') return v;
      // Migrate legacy saved modes cleanly
      if (v === 'off') return 'manual';
      if (v === 'voice') return 'no_autoplay';
      if (v === 'always') return 'autoplay';
    }
  } catch {
    // ignore storage errors
  }
  return 'manual';
}

function saveSessionAutoPlayMode(sessionId: string, mode: AudioResponseMode): void {
  try {
    const raw = localStorage.getItem(AUTOPLAY_SESSION_STORAGE_KEY);
    const map = raw ? JSON.parse(raw) : {};
    const next = map && typeof map === 'object' ? { ...map, [sessionId]: mode } : { [sessionId]: mode };
    localStorage.setItem(AUTOPLAY_SESSION_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage errors
  }
}

function formatRecordingTimer(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

export const PlaygroundPage: React.FC = () => {
  const { t, locale } = useI18n();
  const [params, setParams] = useSearchParams();
  const [models, setModels] = useState<ExposedModel[]>([]);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(params.get('session') || null);

  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [serverGenerating, setServerGenerating] = useState(false);
  const [serverGeneratingContent, setServerGeneratingContent] = useState('');
  const [sendingLabel, setSendingLabel] = useState('Thinking…');
  const [liveStage, setLiveStage] = useState<string | null>(null);
  const [autoPlayMode, setAutoPlayMode] = useState<AudioResponseMode>(() =>
    loadSessionAutoPlayMode(params.get('session') || null),
  );
  const [revealedTsKey, setRevealedTsKey] = useState<string | null>(null);
  const [speakingMsgId, setSpeakingMsgId] = useState<string | null>(null);
  const [activePhraseKey, setActivePhraseKey] = useState<string | null>(null);
  const [activePhraseState, setActivePhraseState] = useState<'loading' | 'playing' | null>(null);
  const [recordingSeconds, setRecordingSeconds] = useState(0);

  const [trace, setTrace] = useState<RunTrace | null>(null);
  const [sessionState, setSessionState] = useState<Record<string, any> | null>(null);
  const [progression, setProgression] = useState<ProgressionApiResponse | null>(null);
  const [userSettings, setUserSettings] = useState<UserSettingsApiResponse | null>(null);
  const [savingUserSettings, setSavingUserSettings] = useState(false);

  // New Chat pipeline picker modal
  const [newChatModalOpen, setNewChatModalOpen] = useState(false);
  const [creatingChat, setCreatingChat] = useState(false);

  // Responsive UI state
  const [mobileTab, setMobileTab] = useState<'chat' | 'progress' | 'trace'>('chat');
  const [desktopRightTab, setDesktopRightTab] = useState<'progress' | 'trace'>('progress');
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [examFullscreenId, setExamFullscreenId] = useState<string | null>(null);
  const [dismissedExamIds, setDismissedExamIds] = useState<string[]>([]);

  const endRef = useRef<HTMLDivElement | null>(null);
  const rightPaneRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const lastSyncedSignatureRef = useRef<string>('');
  const tsTimerRef = useRef<number | null>(null);
  const recordingCancelledRef = useRef(false);
  const audioFileInputRef = useRef<HTMLInputElement | null>(null);
  const phraseAudioCacheRef = useRef<Map<string, ChatAudioPayload>>(new Map());
  const phraseAudioElRef = useRef<HTMLAudioElement | null>(null);
  const phraseBlobRevokeRef = useRef<(() => void) | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const recordedChunksRef = useRef<Blob[]>([]);
  const [recording, setRecording] = useState(false);

  const canRecordAudio =
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined';

  const activeSession = sessions.find((s) => s.id === activeSessionId) || null;
  const activeModelSlug = activeSession?.model_slug || '';
  const activeModelMeta =
    models.find((m) => m.id === activeModelSlug) ||
    models.find((m) => activeSession?.pipeline_id && m.pipeline_id === activeSession.pipeline_id) ||
    null;
  const activePipelineId = activeSession?.pipeline_id || activeModelMeta?.pipeline_id || undefined;
  const activeModelHasStt = activeModelMeta ? Boolean(activeModelMeta.has_stt) : false;
  const activeModelHasTts = Boolean(activeModelMeta?.has_tts);

  // Active interactive exams (stage/welcome/step check + stackable practice quizzes).
  // Submitted or cancelled exams are hidden optimistically by exam_id until the backend confirms.
  const activeExams = getActiveExams(progression).filter((exam) => !dismissedExamIds.includes(exam.exam_id));
  const effectiveProgression: ProgressionApiResponse | null =
    progression && dismissedExamIds.length > 0
      ? {
          ...progression,
          state: progression.state
            ? {
                ...progression.state,
                active_exams: activeExams,
                active_exam: activeExams[0] ?? null,
              }
            : null,
        }
      : progression;
  const quizLive = activeExams.length > 0;
  const fullscreenExam = examFullscreenId
    ? activeExams.find((exam) => exam.exam_id === examFullscreenId) ?? null
    : null;
  const inlineExams = activeExams.filter((exam) => exam.exam_id !== fullscreenExam?.exam_id);
  const activeExamIdsKey = activeExams.map((exam) => exam.exam_id).join('|');

  useEffect(() => {
    if (examFullscreenId && !activeExamIdsKey.split('|').includes(examFullscreenId)) {
      setExamFullscreenId(null);
    }
  }, [activeExamIdsKey, examFullscreenId]);

  useEffect(() => {
    setAutoPlayMode(loadSessionAutoPlayMode(activeSessionId));
  }, [activeSessionId]);

  const selectAudioMode = (next: AudioResponseMode) => {
    setAutoPlayMode(next);
    if (activeSessionId) {
      saveSessionAutoPlayMode(activeSessionId, next);
    }
  };

  const revealMessageTimestamp = useCallback((key: string) => {
    if (tsTimerRef.current) {
      window.clearTimeout(tsTimerRef.current);
      tsTimerRef.current = null;
    }
    setRevealedTsKey((prev) => {
      if (prev === key) return null;
      tsTimerRef.current = window.setTimeout(() => {
        setRevealedTsKey((cur) => (cur === key ? null : cur));
      }, 3500);
      return key;
    });
  }, []);

  useEffect(() => {
    return () => {
      if (tsTimerRef.current) window.clearTimeout(tsTimerRef.current);
    };
  }, []);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    if (!input) {
      el.style.height = '';
      el.style.overflowY = 'hidden';
      return;
    }
    el.style.height = 'auto';
    const nextHeight = Math.min(el.scrollHeight, 128);
    el.style.height = `${nextHeight}px`;
    el.style.overflowY = el.scrollHeight > 128 ? 'auto' : 'hidden';
  }, [input]);

  useEffect(() => {
    if (!recording) {
      setRecordingSeconds(0);
      return;
    }
    setRecordingSeconds(0);
    const id = window.setInterval(() => {
      setRecordingSeconds((s) => s + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [recording]);

  const syncUrlSession = useCallback(
    (sid: string | null) => {
      if (sid) {
        setParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.set('session', sid);
            next.delete('model');
            return next;
          },
          { replace: true },
        );
      } else {
        setParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.delete('session');
            next.delete('model');
            return next;
          },
          { replace: true },
        );
      }
    },
    [setParams],
  );

  const loadModels = useCallback(async () => {
    try {
      const res = await fetch('/api/v1/chat-sessions/models');
      if (!res.ok) return [] as ExposedModel[];
      const body = await res.json();
      const list: ExposedModel[] = body.data || [];
      setModels(list);
      return list;
    } catch {
      return [] as ExposedModel[];
    }
  }, []);

  const loadSessionsList = useCallback(async () => {
    try {
      const res = await api.get<ChatSessionSummary[]>('/api/v1/chat-sessions');
      const list = res.data || [];
      setSessions(list);
      return list;
    } catch {
      return [] as ChatSessionSummary[];
    } finally {
      setSessionsLoading(false);
    }
  }, []);

  const fetchRuntimeInspector = useCallback(
    async (pipelineId: string | undefined, sid: string | null, runId?: string) => {
      if (!sid) return null;
      try {
        if (runId) {
          const tRes = await api.get<RunTrace>(`/api/v1/runs/${runId}`);
          setTrace(tRes.data);
          pipelineId = tRes.data.pipeline_id || pipelineId;
        }
        if (pipelineId) {
          const [sRes, pRes, usRes] = await Promise.all([
            api.get<{ state: Record<string, any> }>('/api/v1/session-state', {
              params: { pipeline_id: pipelineId, session_key: sid },
            }),
            api.get<ProgressionApiResponse>('/api/v1/progression', {
              params: { pipeline_id: pipelineId, session_key: sid },
            }),
            api.get<UserSettingsApiResponse>('/api/v1/user-settings', {
              params: { pipeline_id: pipelineId, session_key: sid },
            }),
          ]);
          setSessionState(sRes.data.state || {});
          const nextProg = pRes.data;
          setProgression(nextProg);
          // Drop optimistic hides only once the backend confirms the exam is gone.
          const stillActiveIds = new Set(getActiveExams(nextProg).map((e) => e.exam_id));
          setDismissedExamIds((prev) => prev.filter((id) => stillActiveIds.has(id)));
          setUserSettings(usRes.data);
          return nextProg;
        }
      } catch {
        // ignore transient network errors
      }
      return null;
    },
    [],
  );

  const openSession = useCallback(
    async (sid: string, modelList?: ExposedModel[], silent = false) => {
      try {
        const res = await api.get<ChatSessionDetail>(`/api/v1/chat-sessions/${sid}`);
        const detail = res.data;
        const msgList = detail.messages || [];
        const genContent = detail.generating_content || '';
        const sig = `${detail.id}:${msgList.length}:${detail.updated_at || ''}:${detail.progression_stage || ''}:${detail.progression_readiness ?? ''}:${detail.progression_phase || ''}:${detail.is_generating ? 1 : 0}:${genContent.length}`;

        if (silent && sig === lastSyncedSignatureRef.current) {
          return;
        }
        lastSyncedSignatureRef.current = sig;

        setServerGenerating(Boolean(detail.is_generating));
        setServerGeneratingContent(detail.is_generating ? genContent : '');
        setActiveSessionId(detail.id);
        syncUrlSession(detail.id);
        const mapped: ChatMsg[] = msgList.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          annotatedContent: (m.metadata_json?.annotated_content as string | undefined) || null,
          quickReplies: Array.isArray(m.metadata_json?.quick_replies)
            ? (m.metadata_json?.quick_replies as string[])
            : null,
          runId: m.run_id || undefined,
          createdAt: m.created_at || null,
          examResult: (m.metadata_json?.exam_result as ExamResult | undefined) || null,
          audio: (m.metadata_json?.audio as ChatAudioPayload | undefined) || null,
          transcript: (m.metadata_json?.transcript as string | undefined) || null,
          sttLanguage: (m.metadata_json?.stt_language as string | undefined) || null,
        }));
        if (silent) {
          setMessages((prev) =>
            mapped.map((nextMsg, i) => {
              const oldMsg = prev[i];
              if (!oldMsg || oldMsg.role !== nextMsg.role) return nextMsg;
              // Preserve existing audio object reference (and >2MB in-memory audio) so playing <audio> never resets
              const preservedAudio =
                oldMsg.audio?.data && (!nextMsg.audio?.data || oldMsg.audio.data === nextMsg.audio.data)
                  ? oldMsg.audio
                  : nextMsg.audio;
              return {
                ...nextMsg,
                audio: preservedAudio,
                autoPlayAudio: oldMsg.autoPlayAudio,
              };
            }),
          );
        } else {
          setMessages(mapped);
        }
        const lastRun = [...msgList].reverse().find((m) => m.run_id)?.run_id || undefined;
        const mlist = modelList || models;
        const pid = detail.pipeline_id || mlist.find((m) => m.id === detail.model_slug)?.pipeline_id;
        if (!silent) {
          setTrace(null);
          setDesktopRightTab('progress');
          setExamFullscreenId(null);
          setDismissedExamIds([]);
        }
        await fetchRuntimeInspector(pid, detail.id, lastRun);
      } catch {
        if (!silent) {
          setActiveSessionId(null);
          syncUrlSession(null);
        }
      }
    },
    [fetchRuntimeInspector, models, syncUrlSession],
  );

  const createNewChatForPipeline = useCallback(
    async (model: ExposedModel) => {
      if (creatingChat) return null;
      setCreatingChat(true);
      try {
        const res = await api.post<ChatSessionSummary>('/api/v1/chat-sessions', {
          model_slug: model.id,
          pipeline_id: model.pipeline_id || null,
          title: 'New Chat',
        });
        const created = res.data;
        lastSyncedSignatureRef.current = `${created.id}:0:${created.updated_at || ''}:::`;
        setSessions((prev) => [created, ...prev]);
        setActiveSessionId(created.id);
        syncUrlSession(created.id);
        setMessages([]);
        setTrace(null);
        setSessionState(null);
        setProgression(null);
        setExamFullscreenId(null);
        setDismissedExamIds([]);
        setNewChatModalOpen(false);
        setMobileDrawerOpen(false);
        setMobileTab('chat');
        if (model.pipeline_id) {
          await fetchRuntimeInspector(model.pipeline_id, created.id);
        }
        return created;
      } finally {
        setCreatingChat(false);
      }
    },
    [creatingChat, fetchRuntimeInspector, syncUrlSession],
  );

  // Initial boot: load models + saved sessions; open session ONLY if ?session= or ?model= is explicitly provided
  useEffect(() => {
    let mounted = true;
    (async () => {
      const [mlist, slist] = await Promise.all([loadModels(), loadSessionsList()]);
      if (!mounted) return;

      const requestedModel = params.get('model');
      if (requestedModel) {
        const matched = mlist.find((m) => m.id === requestedModel) || { id: requestedModel };
        await createNewChatForPipeline(matched);
        return;
      }

      const requestedSession = params.get('session');
      if (requestedSession && slist.some((s) => s.id === requestedSession)) {
        await openSession(requestedSession, mlist);
      } else {
        setActiveSessionId(null);
      }
    })();
    return () => {
      mounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Return to Session Selection Page only when URL actually transitions from ?session=<id> back to /playground
  const urlSessionParam = params.get('session');
  const prevUrlSessionRef = useRef<string | null>(urlSessionParam);
  useEffect(() => {
    const prev = prevUrlSessionRef.current;
    prevUrlSessionRef.current = urlSessionParam;
    if (prev && !urlSessionParam) {
      setActiveSessionId(null);
      setServerGenerating(false);
      setServerGeneratingContent('');
      setMessages([]);
      setTrace(null);
      setSessionState(null);
      setProgression(null);
      setExamFullscreenId(null);
      setDismissedExamIds([]);
    }
  }, [urlSessionParam]);

  // Always-on cross-device sync: focus, visibilitychange, and gentle 8s background poll when idle
  useEffect(() => {
    const syncNow = () => {
      if (document.visibilityState !== 'visible' || sending || quizLive || newChatModalOpen) return;
      void loadSessionsList();
      if (activeSessionId) {
        void openSession(activeSessionId, undefined, true);
      }
    };
    window.addEventListener('focus', syncNow);
    document.addEventListener('visibilitychange', syncNow);
    const interval = window.setInterval(syncNow, serverGenerating ? 1500 : 8000);
    return () => {
      window.removeEventListener('focus', syncNow);
      document.removeEventListener('visibilitychange', syncNow);
      window.clearInterval(interval);
    };
  }, [activeSessionId, loadSessionsList, newChatModalOpen, openSession, quizLive, sending, serverGenerating]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, quizLive]);

  // Reset right-pane scroll position when switching between Progress and Trace tabs
  useEffect(() => {
    if (rightPaneRef.current) {
      rightPaneRef.current.scrollTop = 0;
    }
  }, [mobileTab, desktopRightTab]);

  const handleOpenNewChatModal = () => {
    setMobileDrawerOpen(false);
    void loadModels();
    setNewChatModalOpen(true);
  };

  const handleSelectSession = (s: ChatSessionSummary) => {
    setMobileDrawerOpen(false);
    setMobileTab('chat');
    void openSession(s.id);
  };

  const handleRenameSession = async (sid: string, title: string) => {
    const res = await api.patch<ChatSessionSummary>(`/api/v1/chat-sessions/${sid}`, { title });
    setSessions((prev) => prev.map((s) => (s.id === sid ? { ...s, title: res.data.title } : s)));
  };

  const handleTogglePin = async (s: ChatSessionSummary) => {
    await api.patch(`/api/v1/chat-sessions/${s.id}`, { pinned: !s.pinned });
    await loadSessionsList();
  };

  const handleDeleteSession = async (sid: string) => {
    await api.delete(`/api/v1/chat-sessions/${sid}`);
    const next = await loadSessionsList();
    if (activeSessionId === sid) {
      if (next.length > 0) {
        await openSession(next[0].id);
      } else {
        setActiveSessionId(null);
        syncUrlSession(null);
        setMessages([]);
        setTrace(null);
        setSessionState(null);
        setProgression(null);
        setExamFullscreenId(null);
        setDismissedExamIds([]);
      }
    }
  };

  const handleClearSession = async () => {
    if (!activeSessionId) return;
    const ok = await confirmDialog({
      title: 'Clear Chat & Reset Progress?',
      message: 'All messages, memory, preferences, and progression for this chat session will be cleared.',
      confirmLabel: 'Clear & Reset',
      variant: 'danger',
    });
    if (!ok) return;
    setMessages([]);
    setTrace(null);
    setSessionState(null);
    setProgression(null);
    setExamFullscreenId(null);
    setDismissedExamIds([]);
    await api.post(`/api/v1/chat-sessions/${activeSessionId}/clear`);
    lastSyncedSignatureRef.current = '';
    await loadSessionsList();
    if (activePipelineId) await fetchRuntimeInspector(activePipelineId, activeSessionId);
  };

  const stageToLabel = useCallback(
    (stage?: string | null): string => {
      switch (stage) {
        case 'transcribing':
          return t('chat.stageTranscribing');
        case 'preparing':
          return t('chat.stagePreparing');
        case 'planning':
          return t('chat.stagePlanning');
        case 'generating_exam':
          return t('chat.stageGeneratingExam');
        case 'grading':
          return t('chat.stageGrading');
        case 'thinking':
          return t('chat.stageThinking');
        case 'synthesizing':
          return t('chat.stageSynthesizing');
        default:
          return t('chat.stageThinking');
      }
    },
    [t],
  );

  const dispatchTurn = async (
    userText: string,
    displayUserText?: string,
    inputAudio?: { data: string; format: string },
    optimisticExamIds?: string[],
  ) => {
    if ((!userText.trim() && !inputAudio) || !activeSessionId || !activeModelSlug || sending || serverGenerating) return;

    const sid = activeSessionId;
    const pid = activePipelineId;
    const restoreOptimisticExams = () => {
      if (!optimisticExamIds || optimisticExamIds.length === 0) return;
      setDismissedExamIds((prev) => prev.filter((id) => !optimisticExamIds.includes(id)));
      if (pid) void fetchRuntimeInspector(pid, sid);
    };
    const nowIso = new Date().toISOString();
    const cleanUserDisplay = displayUserText || userText || '🎤 Voice message';
    const userMsgObj: ChatMsg = {
      role: 'user',
      content: cleanUserDisplay,
      createdAt: nowIso,
      audio: inputAudio ? { data: inputAudio.data, format: inputAudio.format } : null,
    };
    const visibleHistory: ChatMsg[] = [...messages, userMsgObj];
    const shouldAutoPlayReply = autoPlayMode === 'autoplay';
    const requestedModalities =
      autoPlayMode === 'manual' ? ['text'] : ['text', 'audio'];
    const latestContent: any = inputAudio
      ? [
          ...(userText.trim() ? [{ type: 'text', text: userText.trim() }] : []),
          { type: 'input_audio', input_audio: inputAudio },
        ]
      : userText;
    const apiHistory = [
      ...messages.map((m) => ({ role: m.role, content: m.transcript || m.content })),
      { role: 'user', content: latestContent },
    ];
    setMessages([...visibleHistory, { role: 'assistant', content: '', createdAt: nowIso }]);
    setLiveStage(inputAudio ? 'transcribing' : 'thinking');
    setSendingLabel(
      inputAudio
        ? t('chat.stageTranscribing')
        : userText.includes(EXAM_SUBMISSION_PREFIX)
        ? 'Grading your answers & updating your plan…'
        : /\b(welcome placement test|exercises|quiz|practice|drill|test me|take the exam)\b/i.test(userText)
        ? 'Preparing your interactive quiz…'
        : t('chat.stageThinking'),
    );
    setSending(true);
    setMobileTab('chat');

    let finalAssistantText = '';
    let finalAssistantAudio: ChatAudioPayload | null = null;
    let finalAnnotatedContent: string | null = null;
    let finalQuickReplies: string[] | null = null;
    let runId = '';
    let currentHistory = visibleHistory;

    try {
      const resp = await fetch('/api/v1/chat-sessions/completions', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Session-Id': sid,
          'X-OpenPipe-Trace': '1',
          'X-OpenPipe-Client': 'web_ui',
        },
        body: JSON.stringify({
          model: activeModelSlug,
          user: sid,
          stream: true,
          modalities: requestedModalities,
          messages: apiHistory,
          openpipe_display_user_content: cleanUserDisplay,
        }),
      });

      runId = resp.headers.get('X-OpenPipe-Run-Id') || '';

      if (!resp.ok) {
        const errJson = await resp.json().catch(() => ({ error: { message: `HTTP ${resp.status}` } }));
        const errText = errJson?.error?.message || `HTTP ${resp.status}`;
        finalAssistantText = `[Error]: ${errText}`;
        setMessages([
          ...currentHistory,
          { role: 'assistant', content: finalAssistantText, runId, createdAt: new Date().toISOString() },
        ]);
        restoreOptimisticExams();
        return;
      }

      if (resp.body) {
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let acc = '';
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';
          for (const line of lines) {
            const parsed = parseOpenAISseLine(line);
            if (parsed.stage) {
              setLiveStage(parsed.stage);
              setSendingLabel(stageToLabel(parsed.stage));
            }
            if (parsed.userTranscript) {
              const updatedUser: ChatMsg = {
                ...currentHistory[currentHistory.length - 1],
                transcript: parsed.userTranscript.text,
                sttLanguage: parsed.userTranscript.language || null,
              };
              currentHistory = [...currentHistory.slice(0, -1), updatedUser];
              setMessages([
                ...currentHistory,
                {
                  role: 'assistant',
                  content: acc,
                  annotatedContent: finalAnnotatedContent,
                  quickReplies: finalQuickReplies,
                  runId,
                  createdAt: new Date().toISOString(),
                  audio: finalAssistantAudio,
                  autoPlayAudio: Boolean(finalAssistantAudio && shouldAutoPlayReply),
                },
              ]);
            }
            if (parsed.delta) {
              acc += parsed.delta;
            }
            if (parsed.annotatedContent) {
              finalAnnotatedContent = parsed.annotatedContent;
            }
            if (parsed.quickReplies) {
              finalQuickReplies = parsed.quickReplies;
            }
            if (parsed.audio) {
              finalAssistantAudio = parsed.audio;
              setLiveStage(null);
            }
            if (parsed.delta || parsed.audio || parsed.annotatedContent || parsed.quickReplies) {
              setMessages([
                ...currentHistory,
                {
                  role: 'assistant',
                  content: acc,
                  annotatedContent: finalAnnotatedContent,
                  quickReplies: finalQuickReplies,
                  runId,
                  createdAt: new Date().toISOString(),
                  audio: finalAssistantAudio,
                  autoPlayAudio: Boolean(finalAssistantAudio && shouldAutoPlayReply),
                },
              ]);
            }
          }
        }
        finalAssistantText = acc;
      } else {
        const data = await resp.json();
        finalAssistantText = data?.choices?.[0]?.message?.content || '';
        finalAssistantAudio = (data?.choices?.[0]?.message?.audio as ChatAudioPayload | undefined) || null;
        setMessages([
          ...currentHistory,
          {
            role: 'assistant',
            content: finalAssistantText,
            runId,
            createdAt: new Date().toISOString(),
            audio: finalAssistantAudio,
            autoPlayAudio: Boolean(finalAssistantAudio && shouldAutoPlayReply),
          },
        ]);
      }

      // Fetch updated trace & progression state immediately
      const updatedProg = await fetchRuntimeInspector(pid, sid, runId || undefined);
      const lastEval = updatedProg?.state?.last_evaluation;
      const submittedExamId = extractSubmittedExamId(userText);
      const lastEvalExamId = typeof lastEval?.exam_id === 'string' ? lastEval.exam_id.trim() : '';
      const evalMatchesSubmission =
        !submittedExamId || !lastEvalExamId || submittedExamId === lastEvalExamId;
      const gradedExamResult: ExamResult | null =
        userText.includes(EXAM_SUBMISSION_PREFIX) &&
        lastEval &&
        evalMatchesSubmission &&
        (lastEval.type === 'exam' ||
          lastEval.type === 'welcome_placement' ||
          lastEval.type === 'step_test' ||
          lastEval.type === 'step_check' ||
          lastEval.type === 'practice_quiz')
          ? (lastEval as ExamResult)
          : null;

      if (gradedExamResult) {
        setMessages([
          ...currentHistory,
          {
            role: 'assistant',
            content: finalAssistantText,
            annotatedContent: finalAnnotatedContent,
            quickReplies: finalQuickReplies,
            runId,
            createdAt: new Date().toISOString(),
            examResult: gradedExamResult,
            audio: finalAssistantAudio,
          },
        ]);
      }

      // Both user and assistant messages are persisted server-side in /api/v1/chat-sessions/completions
      // (even if the user closes the browser mid-stream). Refresh session list & background updaters.
      await loadSessionsList();

      // Background post-LLM updaters (working memory, session state, progression) settle ~1s later
      if (runId) {
        setTimeout(() => {
          void fetchRuntimeInspector(pid, sid, runId);
          void loadSessionsList();
          void openSession(sid, undefined, true);
        }, 1200);
      }
    } catch (err: any) {
      setMessages([
        ...currentHistory,
        { role: 'assistant', content: `[Network Error]: ${err?.message}`, createdAt: new Date().toISOString() },
      ]);
      restoreOptimisticExams();
    } finally {
      setLiveStage(null);
      setSending(false);
    }
  };

  const stopPhrasePlayback = useCallback(() => {
    if (phraseAudioElRef.current) {
      try {
        phraseAudioElRef.current.pause();
        phraseAudioElRef.current.src = '';
      } catch {
        // ignore audio cleanup error
      }
      phraseAudioElRef.current = null;
    }
    if (phraseBlobRevokeRef.current) {
      phraseBlobRevokeRef.current();
      phraseBlobRevokeRef.current = null;
    }
  }, []);

  useEffect(() => () => stopPhrasePlayback(), [stopPhrasePlayback]);

  const handleSpeakPhrase = useCallback(
    async (text: string, lang: string) => {
      if (!activeSessionId || !text.trim()) return;
      const pKey = buildPhraseKey(lang, text);
      stopPhrasePlayback();

      const playPayload = (audio: ChatAudioPayload) => {
        const blobInfo = audioPayloadToBlobUrl(audio);
        if (!blobInfo) {
          setActivePhraseKey(null);
          setActivePhraseState(null);
          return;
        }
        phraseBlobRevokeRef.current = blobInfo.revoke;
        const el = new Audio(blobInfo.url);
        phraseAudioElRef.current = el;
        setActivePhraseKey(pKey);
        setActivePhraseState('playing');
        const clear = () => {
          setActivePhraseKey((cur) => (cur === pKey ? null : cur));
          setActivePhraseState((cur) => (cur === 'playing' ? null : cur));
          if (phraseBlobRevokeRef.current === blobInfo.revoke) {
            blobInfo.revoke();
            phraseBlobRevokeRef.current = null;
          }
        };
        el.onended = clear;
        el.onerror = clear;
        el.play().catch(clear);
      };

      const cached = phraseAudioCacheRef.current.get(pKey);
      if (cached?.data) {
        playPayload(cached);
        return;
      }

      setActivePhraseKey(pKey);
      setActivePhraseState('loading');
      try {
        const res = await api.post<{ audio: ChatAudioPayload }>(
          `/api/v1/chat-sessions/${activeSessionId}/speak-phrase`,
          { text, lang },
        );
        const audio = res.data?.audio;
        if (audio?.data) {
          phraseAudioCacheRef.current.set(pKey, audio);
          playPayload(audio);
        } else {
          setActivePhraseKey(null);
          setActivePhraseState(null);
        }
      } catch {
        setActivePhraseKey(null);
        setActivePhraseState(null);
      }
    },
    [activeSessionId, stopPhrasePlayback],
  );

  const handleSpeakMessage = async (msgId: string) => {
    if (!activeSessionId || speakingMsgId) return;
    setSpeakingMsgId(msgId);
    try {
      const res = await api.post<{ audio: ChatAudioPayload }>(
        `/api/v1/chat-sessions/${activeSessionId}/messages/${msgId}/speak`,
      );
      const audio = res.data?.audio;
      if (audio?.data) {
        setMessages((prev) =>
          prev.map((m) => (m.id === msgId ? { ...m, audio, autoPlayAudio: true } : m)),
        );
      }
    } catch {
      // ignore transient error
    } finally {
      setSpeakingMsgId(null);
    }
  };

  const handleFillQuickReply = useCallback((fillText: string) => {
    setInput(fillText);
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.style.height = 'auto';
        el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
        const len = fillText.length;
        try {
          el.setSelectionRange(len, len);
        } catch {
          // ignore selection range errors on unsupported inputs
        }
      }
    });
  }, []);

  const sendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || !activeSessionId || !activeModelSlug || sending) return;
    const text = input.trim();
    setInput('');
    await dispatchTurn(text);
  };

  const blobToBase64 = (blob: Blob): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onloadend = () => {
        const res = String(reader.result || '');
        const idx = res.indexOf(',');
        resolve(idx >= 0 ? res.slice(idx + 1) : res);
      };
      reader.onerror = () => reject(new Error('Failed to read audio'));
      reader.readAsDataURL(blob);
    });

  const handleCancelRecording = () => {
    if (!recording || !mediaRecorderRef.current) return;
    recordingCancelledRef.current = true;
    mediaRecorderRef.current.stop();
    setRecording(false);
  };

  const handleToggleRecording = async () => {
    if (recording && mediaRecorderRef.current) {
      recordingCancelledRef.current = false;
      mediaRecorderRef.current.stop();
      setRecording(false);
      return;
    }
    if (!canRecordAudio || !activeSessionId || !activeModelSlug || sending) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : '';
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      recordedChunksRef.current = [];
      recordingCancelledRef.current = false;
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) recordedChunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        if (recordingCancelledRef.current) {
          recordingCancelledRef.current = false;
          recordedChunksRef.current = [];
          return;
        }
        const blob = new Blob(recordedChunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        if (blob.size < 100) return;
        const b64 = await blobToBase64(blob);
        const fmt = (recorder.mimeType || '').includes('ogg') ? 'ogg' : 'webm';
        const note = input.trim();
        setInput('');
        await dispatchTurn(note, note ? `🎤 ${note}` : '🎤 Voice message', { data: b64, format: fmt });
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      setRecording(false);
    }
  };

  const handleAudioFilePicked = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !activeSessionId || !activeModelSlug || sending) return;
    const b64 = await blobToBase64(file);
    const ext = file.name.split('.').pop()?.toLowerCase() || 'wav';
    const note = input.trim();
    setInput('');
    await dispatchTurn(note, note ? `🎤 ${file.name} — ${note}` : `🎤 ${file.name}`, { data: b64, format: ext });
  };

  const handleSaveUserSettings = async (nextSettings: Record<string, any>) => {
    if (!activePipelineId || !activeSessionId) return;
    setSavingUserSettings(true);
    try {
      const res = await api.put<UserSettingsApiResponse>(
        '/api/v1/user-settings',
        { settings: nextSettings },
        { params: { pipeline_id: activePipelineId, session_key: activeSessionId } },
      );
      setUserSettings(res.data);
    } finally {
      setSavingUserSettings(false);
    }
  };

  const triggerProposeExam = async () => {
    if (!activePipelineId || !activeSessionId) return;
    const res = await api.post<ProgressionApiResponse>('/api/v1/progression/propose-test', {
      pipeline_id: activePipelineId,
      session_key: activeSessionId,
    });
    setProgression(res.data);
  };

  const dismissExamOptimistically = (examId: string) => {
    setDismissedExamIds((prev) => (prev.includes(examId) ? prev : [...prev, examId]));
    setExamFullscreenId((cur) => (cur === examId ? null : cur));
  };

  const canRunExamTurn = () =>
    Boolean(activeSessionId && activeModelSlug && !sending && !serverGenerating);

  const handleExamSubmit = (exam: ExamPayload, submissionMsg: string) => {
    if (!canRunExamTurn()) return;
    dismissExamOptimistically(exam.exam_id);
    const preview = submissionMsg.split(EXAM_SUBMISSION_PREFIX)[0].trim();
    void dispatchTurn(submissionMsg, preview || 'Submitted exam answers', undefined, [exam.exam_id]);
  };

  const handleExamCancel = (exam: ExamPayload) => {
    if (!canRunExamTurn()) return;
    dismissExamOptimistically(exam.exam_id);
    void dispatchTurn(buildExamCancelMessage(exam), 'Cancel quiz', undefined, [exam.exam_id]);
  };

  const progState = effectiveProgression?.state;
  const hasProgression = Boolean(progression?.enabled);
  const activePlanStep = progState?.plan?.steps?.find((s) => s.index === progState.plan?.active_step_index);

  // Auto-switch off Progress tab if the active pipeline has no Progression node
  useEffect(() => {
    if (!hasProgression) {
      if (mobileTab === 'progress') setMobileTab('chat');
      if (desktopRightTab === 'progress') setDesktopRightTab('trace');
    }
  }, [hasProgression, mobileTab, desktopRightTab]);

  // Session Selection Page (when opening /playground without an active session)
  if (!activeSessionId) {
    return (
      <SessionSelectionView
        sessions={sessions}
        sessionsLoading={sessionsLoading}
        models={models}
        newChatModalOpen={newChatModalOpen}
        creatingChat={creatingChat}
        onOpenNewChatModal={handleOpenNewChatModal}
        onCloseNewChatModal={() => setNewChatModalOpen(false)}
        onCreateChatForPipeline={(m) => void createNewChatForPipeline(m)}
        onSelectSession={handleSelectSession}
        onRenameSession={(id, title) => void handleRenameSession(id, title)}
        onTogglePin={(s) => void handleTogglePin(s)}
        onDeleteSession={(id) => void handleDeleteSession(id)}
      />
    );
  }

  return (
    <div className="flex flex-col lg:flex-row h-full overflow-hidden relative">
      {/* New Chat Pipeline Picker Modal */}
      <NewChatModal
        open={newChatModalOpen}
        models={models}
        creating={creatingChat}
        onSelectPipeline={(m) => void createNewChatForPipeline(m)}
        onClose={() => setNewChatModalOpen(false)}
      />

      {/* Desktop Left Saved Sessions Sidebar */}
      {desktopSidebarOpen && (
        <aside className="hidden lg:flex w-64 shrink-0 border-r border-[#EAE4DA] flex-col min-h-0">
          <SessionSidebar
            sessions={sessions}
            activeSessionId={activeSessionId}
            loading={sessionsLoading}
            onSelect={handleSelectSession}
            onCreateNew={handleOpenNewChatModal}
            onRename={(sid, t) => void handleRenameSession(sid, t)}
            onTogglePin={(s) => void handleTogglePin(s)}
            onDelete={(sid) => void handleDeleteSession(sid)}
          />
        </aside>
      )}

      {/* Mobile Slide-Over Saved Sessions Drawer */}
      {mobileDrawerOpen && (
        <div className="lg:hidden fixed inset-0 z-40 flex">
          <div className="w-[82vw] max-w-xs h-full border-r border-[#EAE4DA] shadow-2xl">
            <SessionSidebar
              sessions={sessions}
              activeSessionId={activeSessionId}
              loading={sessionsLoading}
              onSelect={handleSelectSession}
              onCreateNew={handleOpenNewChatModal}
              onRename={(sid, t) => void handleRenameSession(sid, t)}
              onTogglePin={(s) => void handleTogglePin(s)}
              onDelete={(sid) => void handleDeleteSession(sid)}
              onCloseMobile={() => setMobileDrawerOpen(false)}
            />
          </div>
          <div className="flex-1 bg-[#1E1D1B]/40 backdrop-blur-[2px]" onClick={() => setMobileDrawerOpen(false)} />
        </div>
      )}

      {/* Full-Screen Exam Sheet Overlay (for mobile or desktop 1-tap focus mode) */}
      {fullscreenExam && (
        <ExamRunner
          key={fullscreenExam.exam_id}
          exam={fullscreenExam}
          disabled={sending}
          initialFullscreen
          onCloseFullscreen={() => setExamFullscreenId(null)}
          onSubmit={(submissionMsg) => {
            setExamFullscreenId(null);
            handleExamSubmit(fullscreenExam, submissionMsg);
          }}
          onCancel={() => {
            setExamFullscreenId(null);
            handleExamCancel(fullscreenExam);
          }}
        />
      )}

      {/* Mobile Tab Switcher: Chat | [Progress] | Trace */}
      <div
        className={`lg:hidden shrink-0 grid ${
          hasProgression ? 'grid-cols-3' : 'grid-cols-2'
        } border-b border-[#EAE4DA] bg-[#F7F5F0] px-3 py-2 gap-1.5`}
      >
        <button
          onClick={() => setMobileTab('chat')}
          className={`py-2 rounded-full text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
            mobileTab === 'chat'
              ? 'bg-[#21201E] text-white shadow-card'
              : 'bg-white border border-[#EAE4DA] text-[#6E6A63]'
          }`}
        >
          <MessageSquare className="w-3.5 h-3.5" />
          Chat
        </button>
        {hasProgression && (
          <button
            onClick={() => setMobileTab('progress')}
            className={`py-2 rounded-full text-xs font-semibold flex items-center justify-center gap-1.5 transition-all relative ${
              mobileTab === 'progress'
                ? 'bg-[#21201E] text-white shadow-card'
                : 'bg-white border border-[#EAE4DA] text-[#6E6A63]'
            }`}
          >
            <TrendingUp className="w-3.5 h-3.5" />
            Progress
            {(quizLive || progState?.phase === 'welcome_proposed') && (
              <span className="w-2 h-2 rounded-full bg-[#F7945E] animate-pulse" />
            )}
          </button>
        )}
        <button
          onClick={() => setMobileTab('trace')}
          className={`py-2 rounded-full text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
            mobileTab === 'trace'
              ? 'bg-[#21201E] text-white shadow-card'
              : 'bg-white border border-[#EAE4DA] text-[#6E6A63]'
          }`}
        >
          <Activity className="w-3.5 h-3.5" />
          Trace {trace ? `(${trace.steps.length})` : ''}
        </button>
      </div>

      {/* Center: Full-Fledged Chat Canvas */}
      <div
        className={`${
          mobileTab === 'chat' ? 'flex' : 'hidden'
        } lg:flex flex-1 flex-col min-w-0 min-h-0 lg:border-r border-[#EAE4DA] bg-[#F7F5F0]`}
      >
        {/* Single-Row Chat Top Bar: (<Saved Chats>) (<Progression Bar>) (<Trash>) */}
        <header className="border-b border-[#EAE4DA] bg-[#F7F5F0]/95 px-3 sm:px-4 py-2 shrink-0">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                if (window.innerWidth < 1024) setMobileDrawerOpen(true);
                else setDesktopSidebarOpen((o) => !o);
              }}
              title={desktopSidebarOpen ? 'Hide saved chats' : 'Show saved chats'}
              aria-label="Toggle saved chat sessions"
              className="px-2.5 py-2 rounded-full border border-[#EAE4DA] bg-white hover:border-[#F7945E] text-[#1E1D1B] shadow-card shrink-0 flex items-center gap-1.5 transition-colors"
            >
              <PanelLeft className="w-4 h-4" />
              <span className="lg:hidden text-[11px] font-semibold">{sessions.length}</span>
            </button>

            {activeSession && progression?.enabled && progState ? (
              <div
                onClick={() => {
                  if (window.innerWidth < 1024) setMobileTab('progress');
                  else setDesktopRightTab('progress');
                }}
                title="View progress & quizzes"
                className="min-w-0 flex-1 px-3 py-1.5 rounded-full border border-[#EAE4DA] bg-white hover:border-[#F7945E] shadow-card cursor-pointer flex items-center gap-2 transition-colors"
              >
                <span className="w-5 h-5 rounded-full bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
                  <TrendingUp className="w-3 h-3" />
                </span>
                <span className="text-[11px] sm:text-xs font-bold text-[#1E1D1B] whitespace-nowrap shrink-0">
                  {progState.current_stage_id}
                  {progState.next_stage_id ? ` → ${progState.next_stage_id}` : ''}
                </span>
                <div className="flex-1 min-w-[36px] max-w-[140px] h-2 rounded-full bg-[#EFECE4] overflow-hidden">
                  <div
                    className="h-full bg-[#F7945E] rounded-full transition-all duration-300"
                    style={{ width: `${progState.readiness_score}%` }}
                  />
                </div>
                <span className="text-[11px] font-bold text-[#E57A42] shrink-0">
                  {progState.readiness_score}%
                </span>
                {activePlanStep && (
                  <span className="text-[11px] text-[#7A746B] truncate hidden md:inline">
                    · Step {activePlanStep.index}: {activePlanStep.title}
                  </span>
                )}
                {quizLive && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setExamFullscreenId(activeExams[0]?.exam_id ?? null);
                    }}
                    className="ml-auto px-2.5 py-1 rounded-full bg-[#F7945E] hover:bg-[#E57A42] text-white text-[11px] font-bold flex items-center gap-1 shrink-0 shadow transition-colors"
                  >
                    <ClipboardCheck className="w-3 h-3" /> Quiz
                    {activeExams.length > 1 ? ` (${activeExams.length})` : ''}
                  </button>
                )}
              </div>
            ) : (
              <div className="flex-1" />
            )}

            {activeSession && activeModelHasTts && (
              <div
                role="radiogroup"
                aria-label={t('chat.autoPlayToggle')}
                className="relative grid grid-cols-3 items-center p-0.5 rounded-full border border-[#EAE4DA] bg-[#F4EFE7] shadow-card shrink-0"
              >
                <span
                  aria-hidden="true"
                  className={`pointer-events-none absolute top-0.5 bottom-0.5 left-0.5 w-[calc((100%-4px)/3)] rounded-full transition-all duration-200 ease-out ${
                    autoPlayMode === 'manual'
                      ? 'translate-x-0 bg-white shadow-sm'
                      : autoPlayMode === 'no_autoplay'
                      ? 'translate-x-full bg-[#FFF4ED] ring-1 ring-[#F7945E]/50 shadow-sm'
                      : 'translate-x-[200%] bg-[#21201E] shadow-sm'
                  }`}
                />
                {(
                  [
                    {
                      id: 'manual' as const,
                      label: t('chat.audioModeManual'),
                      hint: t('chat.audioModeManualHint'),
                      icon: <VolumeX className="w-3.5 h-3.5 shrink-0" />,
                      activeCls: 'text-[#21201E]',
                    },
                    {
                      id: 'no_autoplay' as const,
                      label: t('chat.audioModeNoAutoplay'),
                      hint: t('chat.audioModeNoAutoplayHint'),
                      icon: <Volume1 className="w-3.5 h-3.5 shrink-0" />,
                      activeCls: 'text-[#C85F28]',
                    },
                    {
                      id: 'autoplay' as const,
                      label: t('chat.audioModeAutoplay'),
                      hint: t('chat.audioModeAutoplayHint'),
                      icon: <Volume2 className="w-3.5 h-3.5 shrink-0" />,
                      activeCls: 'text-white',
                    },
                  ] as const
                ).map((opt) => {
                  const active = autoPlayMode === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      aria-label={opt.hint}
                      title={opt.hint}
                      onClick={() => selectAudioMode(opt.id)}
                      className={`relative z-10 px-2 sm:px-2.5 py-1.5 rounded-full text-[11px] font-semibold flex items-center justify-center gap-1 transition-colors whitespace-nowrap ${
                        active ? opt.activeCls : 'text-[#8E8980] hover:text-[#5C5852]'
                      }`}
                    >
                      {opt.icon}
                      <span className="hidden md:inline">{opt.label}</span>
                    </button>
                  );
                })}
              </div>
            )}

            {activeSession && (
              <button
                type="button"
                onClick={() => void handleClearSession()}
                title="Clear chat & reset progress"
                aria-label="Clear chat & reset progress"
                className="p-2 rounded-full border border-[#EAE4DA] bg-white hover:border-[#D64545]/40 hover:text-[#D64545] text-[#5C5852] shadow-card shrink-0 transition-colors"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            )}
          </div>
        </header>

        {/* Scrollable Message History OR Pipeline Start State */}
        <div className="flex-1 overflow-y-auto p-3.5 sm:p-5 space-y-3.5">
          {!activeSession ? (
            <div className="max-w-md mx-auto pt-10 sm:pt-14 px-2 space-y-5 text-center">
              <div className="w-12 h-12 rounded-3xl bg-white border border-[#EAE4DA] shadow-soft mx-auto flex items-center justify-center text-[#F7945E]">
                <MessageSquarePlus className="w-6 h-6" />
              </div>
              <div className="space-y-1.5">
                <p className="text-base font-bold text-[#1E1D1B]">Start a New Conversation</p>
                <p className="text-xs text-[#7A746B] leading-relaxed">
                  Pick a pipeline below to start a saved chat session with its own memory, progress, and quizzes.
                </p>
              </div>
              {models.length > 0 ? (
                <div className="space-y-2 text-left">
                  {models.slice(0, 4).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      disabled={creatingChat}
                      onClick={() => void createNewChatForPipeline(m)}
                      className="w-full rounded-2xl border border-[#EAE4DA] bg-white hover:border-[#F7945E] p-3.5 flex items-center gap-3 shadow-card transition-all text-left"
                    >
                      <span className="w-8 h-8 rounded-xl bg-[#FFF4ED] text-[#E57A42] flex items-center justify-center shrink-0">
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
                  {models.length > 4 && (
                    <button
                      type="button"
                      onClick={handleOpenNewChatModal}
                      className="w-full py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold shadow-card"
                    >
                      Browse all {models.length} pipelines…
                    </button>
                  )}
                </div>
              ) : (
                <button
                  type="button"
                  onClick={handleOpenNewChatModal}
                  className="px-5 py-2.5 rounded-full bg-[#21201E] hover:bg-[#353330] text-white text-xs font-semibold shadow-card"
                >
                  Choose Pipeline
                </button>
              )}
            </div>
          ) : (
            <>
              {messages.length === 0 && (
                <div className="text-center text-xs sm:text-sm text-[#7A746B] pt-14 px-4 space-y-2">
                  <div className="w-12 h-12 rounded-3xl bg-white border border-[#EAE4DA] shadow-soft mx-auto flex items-center justify-center text-[#F7945E] mb-3">
                    <MessageSquare className="w-6 h-6" />
                  </div>
                  <p className="text-base font-bold text-[#1E1D1B]">
                    Start chatting with <span className="text-[#E57A42] font-mono">{activeModelSlug}</span>
                  </p>
                  <p className="text-xs text-[#7A746B] max-w-sm mx-auto leading-relaxed">
                    Your chats, progress, achievements, and interactive quizzes sync automatically across your devices.
                  </p>
                </div>
              )}

              {messages.map((m, idx) => {
                // Keep a stable per-session index key so post-turn silent DB sync (which backfills m.id)
                // never unmounts an actively playing <AudioBubblePlayer>.
                const msgKey = `${activeSessionId || 'draft'}:${idx}`;
                const tsLabel = formatMessageTimestamp(m.createdAt);
                const showTs = Boolean(tsLabel && revealedTsKey === msgKey);
                const isLastMsg = idx === messages.length - 1;
                const isSynthesizingAudio = Boolean(
                  m.role === 'assistant' && isLastMsg && sending && m.content && liveStage === 'synthesizing' && !m.audio,
                );
                const hasCustomUserNote =
                  m.role === 'user' &&
                  m.content &&
                  m.content.trim() !== '🎤 Voice message' &&
                  !m.content.trim().startsWith('🎤 ');

                return (
                  <div key={msgKey} className="space-y-1">
                    <div className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                      <div
                        onClick={() => {
                          if (tsLabel) revealMessageTimestamp(msgKey);
                          if (m.role === 'assistant' && m.runId && activeSessionId) {
                            void fetchRuntimeInspector(activePipelineId, activeSessionId, m.runId);
                          }
                        }}
                        className={`min-w-0 max-w-[90%] sm:max-w-[84%] rounded-3xl px-4 py-3 text-sm leading-relaxed overflow-hidden cursor-pointer transition-colors ${
                          m.role === 'user'
                            ? 'bg-[#21201E] text-white shadow-soft rounded-br-lg'
                            : 'bg-white border border-[#EAE4DA] text-[#1E1D1B] shadow-card rounded-bl-lg hover:border-[#F7945E]/60'
                        }`}
                      >
                        {m.role === 'assistant' ? (
                          <div className="space-y-2.5">
                            {m.content ? (
                              <MarkdownContent
                                content={m.annotatedContent || m.content}
                                onSpeakPhrase={activeModelHasTts ? handleSpeakPhrase : undefined}
                                activePhraseKey={activePhraseKey}
                                activePhraseState={activePhraseState}
                                pronounceHint={t('chat.tapToPronounce')}
                              />
                            ) : sending && isLastMsg ? (
                              <span className="inline-flex items-center gap-2 text-xs font-medium text-[#7A746B]">
                                <span className="w-2 h-2 rounded-full bg-[#F7945E] animate-pulse" />
                                {sendingLabel}
                              </span>
                            ) : (
                              ''
                            )}
                            {isSynthesizingAudio && (
                              <div className="inline-flex items-center gap-1.5 rounded-full bg-[#FFF4ED] border border-[#FCD9C2] px-2.5 py-1 text-[11px] font-medium text-[#C85F28]">
                                <Loader2 className="w-3 h-3 animate-spin" />
                                {t('chat.stageSynthesizing')}
                              </div>
                            )}
                            {m.audio?.data && (
                              <div className="pt-0.5">
                                <AudioBubblePlayer
                                  audio={m.audio}
                                  variant="assistant"
                                  autoPlay={Boolean(m.autoPlayAudio)}
                                  speedTitle={t('chat.playbackSpeed')}
                                />
                              </div>
                            )}
                            {activeModelHasTts && !m.audio?.data && m.id && m.content && !sending && (
                              <div className="flex justify-end pt-0.5">
                                {(() => {
                                  const isThisSpeaking = speakingMsgId === m.id;
                                  const isOtherSpeaking = speakingMsgId !== null && !isThisSpeaking;
                                  return (
                                    <button
                                      type="button"
                                      disabled={speakingMsgId !== null}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        if (m.id) void handleSpeakMessage(m.id);
                                      }}
                                      title={isThisSpeaking ? t('chat.stageSynthesizing') : t('chat.listenReply')}
                                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                                        isThisSpeaking
                                          ? 'border-[#F7945E] bg-[#FFF4ED] text-[#C85F28] cursor-wait shadow-sm'
                                          : isOtherSpeaking
                                          ? 'border-[#EAE4DA] bg-[#FAF8F4] text-[#6E6A63] opacity-40 cursor-not-allowed'
                                          : 'border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:text-[#C85F28] text-[#6E6A63]'
                                      }`}
                                    >
                                      {isThisSpeaking ? (
                                        <>
                                          <Loader2 className="w-3 h-3 animate-spin text-[#E57A42]" />
                                          <span>{t('chat.stageSynthesizing')}</span>
                                        </>
                                      ) : (
                                        <>
                                          <Volume2 className="w-3 h-3" />
                                          <span>{t('chat.listenReply')}</span>
                                        </>
                                      )}
                                    </button>
                                  );
                                })()}
                              </div>
                            )}
                          </div>
                        ) : m.audio?.data ? (
                          <div className="space-y-2">
                            <AudioBubblePlayer
                              audio={m.audio}
                              variant="user"
                              speedTitle={t('chat.playbackSpeed')}
                            />
                            {m.transcript ? (
                              <div className="flex items-start gap-1.5 text-xs text-white/85 leading-relaxed whitespace-pre-wrap">
                                {m.sttLanguage && m.sttLanguage !== 'auto' && (
                                  <span className="mt-0.5 px-1.5 py-0.5 rounded bg-white/15 text-[9px] font-mono uppercase tracking-wider text-white/90 shrink-0">
                                    {m.sttLanguage}
                                  </span>
                                )}
                                <span className="italic">“{m.transcript}”</span>
                              </div>
                            ) : sending && idx === messages.length - 2 ? (
                              <div className="text-[11px] text-white/65 italic">{t('chat.stageTranscribing')}</div>
                            ) : null}
                            {hasCustomUserNote && (
                              <div className="text-xs text-white/90 whitespace-pre-wrap border-t border-white/10 pt-1.5">
                                {m.content}
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="whitespace-pre-wrap">{m.content}</div>
                        )}
                      </div>
                    </div>

                    {tsLabel && (
                      <div
                        aria-hidden={!showTs}
                        className={`flex ${m.role === 'user' ? 'justify-end pr-2' : 'justify-start pl-2'} transition-all duration-200 overflow-hidden ${
                          showTs ? 'opacity-100 max-h-5' : 'opacity-0 max-h-0 pointer-events-none'
                        }`}
                      >
                        <span className="text-[10px] font-mono text-[#8E8980]">{tsLabel}</span>
                      </div>
                    )}

                    {m.examResult && (
                      <div className="max-w-full sm:max-w-[85%] pt-1">
                        <ExamResultCard result={m.examResult} />
                      </div>
                    )}

                    {m.role === 'assistant' && isLastMsg && !sending && !serverGenerating && !quizLive && m.content && (() => {
                      const chips = buildContextualQuickReplies({
                        llmQuickReplies: m.quickReplies,
                        userSettings,
                        progression: effectiveProgression,
                        uiLocale: locale,
                      });
                      if (chips.length === 0) return null;
                      return (
                        <div className="flex flex-wrap gap-1.5 pt-1.5 pl-1 max-w-[92%] sm:max-w-[84%]">
                          {chips.map((chip, cIdx) => (
                            <button
                              key={`${msgKey}-qr-${cIdx}`}
                              type="button"
                              onClick={() => handleFillQuickReply(chip.fillText)}
                              title={t('chat.quickReplyHint')}
                              className="inline-flex items-center gap-1.5 rounded-full border border-[#E7DFD3] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] hover:text-[#B84A16] px-3 py-1.5 text-xs font-medium text-[#3F3D39] shadow-sm transition-colors text-left"
                            >
                              <CornerDownRight className="w-3 h-3 text-[#E57A42] shrink-0" />
                              <span>{chip.label}</span>
                            </button>
                          ))}
                        </div>
                      );
                    })()}
                  </div>
                );
              })}

              {/* Reconnected while server is still finishing a background turn */}
              {!sending && serverGenerating && (
                <div className="flex justify-start">
                  <div className="max-w-[92%] sm:max-w-[82%] rounded-3xl rounded-bl-lg px-4 py-3 text-sm bg-white border border-[#EAE4DA] text-[#1E1D1B] shadow-card">
                    {serverGeneratingContent ? (
                      <MarkdownContent content={serverGeneratingContent} />
                    ) : (
                      <span className="inline-flex items-center gap-2 text-xs font-medium text-[#7A746B]">
                        <span className="w-2 h-2 rounded-full bg-[#F7945E] animate-pulse" />
                        {sendingLabel}
                      </span>
                    )}
                  </div>
                </div>
              )}

              {/* Inline Interactive Quiz / Exam Cards (supports multiple concurrent quizzes) */}
              {inlineExams.length > 0 && (
                <div className="pt-2 space-y-3">
                  {inlineExams.map((exam) => (
                    <div key={exam.exam_id} className="space-y-2">
                      <div className="sm:hidden">
                        <button
                          type="button"
                          onClick={() => setExamFullscreenId(exam.exam_id)}
                          className="w-full py-2.5 px-4 rounded-full bg-[#21201E] text-[#F7945E] text-xs font-bold flex items-center justify-center gap-1.5 shadow"
                        >
                          <Maximize2 className="w-3.5 h-3.5" /> Open Full-Screen Quiz View
                        </button>
                      </div>
                      <ExamRunner
                        exam={exam}
                        disabled={sending}
                        onSubmit={(submissionMsg) => handleExamSubmit(exam, submissionMsg)}
                        onCancel={() => handleExamCancel(exam)}
                      />
                    </div>
                  ))}
                </div>
              )}
            </>
          )}

          <div ref={endRef} />
        </div>

        {/* Warm Editorial Pill Composer */}
        {activeSession && (
          <form onSubmit={sendMessage} className="p-2.5 sm:p-4 bg-[#F7F5F0] border-t border-[#EAE4DA] flex items-end gap-1.5 sm:gap-2 shrink-0">
            <input
              ref={audioFileInputRef}
              type="file"
              accept="audio/*,.wav,.mp3,.ogg,.webm,.flac,.m4a"
              className="hidden"
              onChange={(e) => void handleAudioFilePicked(e)}
            />
            {activeModelHasStt && canRecordAudio && (
              <>
                <button
                  type="button"
                  disabled={!activeModelSlug || sending}
                  onClick={() => void handleToggleRecording()}
                  title={recording ? t('chat.stopRecording') : t('chat.recordVoice')}
                  className={`h-10 w-10 sm:h-11 sm:w-11 rounded-full border flex items-center justify-center shrink-0 shadow-card transition-colors ${
                    recording
                      ? 'border-rose-500 bg-rose-500 text-white animate-pulse'
                      : 'border-[#EAE4DA] bg-white hover:border-[#F7945E] text-[#5C5852] hover:text-[#D4622A]'
                  } disabled:opacity-40`}
                >
                  {recording ? <Square className="w-4 h-4 fill-current" /> : <Mic className="w-4 h-4" />}
                </button>
                {recording && (
                  <button
                    type="button"
                    onClick={handleCancelRecording}
                    title={t('chat.cancelRecording')}
                    aria-label={t('chat.cancelRecording')}
                    className="h-10 w-10 sm:h-11 sm:w-11 rounded-full border border-[#EAE4DA] bg-white hover:border-rose-400 text-[#6E6A63] hover:text-rose-600 flex items-center justify-center shrink-0 shadow-card transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </>
            )}
            {activeModelHasStt && !recording && (
              <button
                type="button"
                disabled={!activeModelSlug || sending}
                onClick={() => audioFileInputRef.current?.click()}
                title={t('chat.uploadAudio')}
                className="h-10 w-10 sm:h-11 sm:w-11 rounded-full border border-[#EAE4DA] bg-white hover:border-[#F7945E] text-[#5C5852] hover:text-[#D4622A] disabled:opacity-40 flex items-center justify-center shrink-0 shadow-card transition-colors"
              >
                <Paperclip className="w-4 h-4" />
              </button>
            )}
            {recording ? (
              <div className="flex-1 min-w-0 h-10 sm:h-11 rounded-2xl border border-rose-200 bg-rose-50/70 px-3.5 flex items-center justify-between gap-2 text-sm text-rose-700 font-medium shadow-card">
                <span className="inline-flex items-center gap-2 truncate">
                  <span className="w-2.5 h-2.5 rounded-full bg-rose-500 animate-pulse shrink-0" />
                  <span className="truncate">{t('chat.recordingNow')}</span>
                </span>
                <span className="font-mono text-xs font-bold shrink-0">
                  {formatRecordingTimer(recordingSeconds)}
                </span>
              </div>
            ) : (
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    void sendMessage(e);
                  }
                }}
                placeholder={t('chat.inputPlaceholderShort')}
                aria-label={t('chat.inputPlaceholder', { model: activeModelSlug })}
                disabled={!activeModelSlug || sending}
                className="flex-1 min-w-0 min-h-[40px] sm:min-h-[44px] max-h-32 rounded-2xl border border-[#EAE4DA] bg-white px-3.5 py-2 sm:py-2.5 text-sm leading-[22px] text-[#1E1D1B] placeholder:text-[#9A948A] placeholder:whitespace-nowrap placeholder:overflow-hidden placeholder:text-ellipsis shadow-card focus:border-[#F7945E] focus:outline-none resize-none overflow-hidden"
              />
            )}
            <button
              type="submit"
              disabled={!activeModelSlug || !input.trim() || sending || recording}
              className="h-10 w-10 sm:w-auto sm:h-11 sm:px-4 rounded-full bg-[#21201E] hover:bg-[#353330] disabled:opacity-40 text-white flex items-center justify-center gap-1.5 text-sm font-semibold shrink-0 shadow-card transition-colors"
            >
              <Send className="w-4 h-4 text-[#F7945E]" />
              <span className="hidden sm:inline">{t('chat.send')}</span>
            </button>
          </form>
        )}
      </div>

      {/* Right Panel: Progress & Quizzes + Execution Trace */}
      <aside
        className={`${
          mobileTab === 'progress' || mobileTab === 'trace' ? 'flex' : 'hidden'
        } lg:flex flex-1 lg:flex-none lg:w-96 shrink-0 bg-[#F2EFE8] flex-col min-h-0`}
      >
        {/* Desktop Right-Pane Tab Switcher (only shown when Progression is enabled) */}
        {hasProgression && (
          <div className="hidden lg:grid grid-cols-2 border-b border-[#EAE4DA] bg-[#F2EFE8] p-2.5 gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => setDesktopRightTab('progress')}
              className={`py-2 rounded-full text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
                desktopRightTab === 'progress'
                  ? 'bg-[#21201E] text-white shadow-card'
                  : 'bg-white border border-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B]'
              }`}
            >
              <TrendingUp className="w-3.5 h-3.5" />
              {t('chat.progressTab')}
              {quizLive && <span className="w-2 h-2 rounded-full bg-[#F7945E] animate-pulse" />}
            </button>
            <button
              type="button"
              onClick={() => setDesktopRightTab('trace')}
              className={`py-2 rounded-full text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
                desktopRightTab === 'trace'
                  ? 'bg-[#21201E] text-white shadow-card'
                  : 'bg-white border border-[#EAE4DA] text-[#6E6A63] hover:text-[#1E1D1B]'
              }`}
            >
              <Activity className="w-3.5 h-3.5" />
              {t('chat.traceTab')}
            </button>
          </div>
        )}

        <div ref={rightPaneRef} className="flex-1 overflow-y-auto p-4 space-y-5">
          {/* Session Preferences Card (when pipeline has user_settings node) */}
          {userSettings?.enabled && (
            <UserSettingsCard
              data={userSettings}
              saving={savingUserSettings}
              onSave={handleSaveUserSettings}
            />
          )}

          {/* Progress & Quizzes View */}
          {hasProgression && (
            <div
              className={`${
                mobileTab === 'progress' ? 'block' : 'hidden'
              } ${desktopRightTab === 'progress' ? 'lg:block' : 'lg:hidden'}`}
            >
              <ProgressionPanel
                progression={effectiveProgression}
                sending={sending}
                onDispatchTurn={(u, d) => void dispatchTurn(u, d)}
                onTriggerProposeExam={() => void triggerProposeExam()}
                onOpenExamSheet={(examId) =>
                  setExamFullscreenId(examId ?? activeExams[0]?.exam_id ?? null)
                }
              />
            </div>
          )}

          {/* Execution Trace & Session State View */}
          <div
            className={`${
              mobileTab === 'trace' ? 'block' : 'hidden'
            } ${!hasProgression || desktopRightTab === 'trace' ? 'lg:block' : 'lg:hidden'} space-y-4`}
          >
            <div className="flex items-center gap-2 border-b border-[#EAE4DA] pb-2.5">
              <Activity className="w-4 h-4 text-[#E57A42]" />
              <h2 className="text-sm font-bold text-[#1E1D1B]">Live Execution Trace</h2>
            </div>

            {!trace ? (
              <p className="text-xs text-[#7A746B]">
                Send a message (or tap an assistant message) to inspect node timings, RAG hits, routing decisions,
                failover events, and Session State.
              </p>
            ) : (
              <div className="space-y-3.5">
                <div className="grid grid-cols-2 gap-2.5 text-xs">
                  <div className="rounded-2xl border border-[#EAE4DA] bg-white p-3 shadow-card">
                    <div className="text-[#8E8980] text-[10px] font-medium">Total Latency</div>
                    <div className="font-mono font-bold text-[#1E1D1B] mt-0.5">{trace.total_ms} ms</div>
                  </div>
                  <div className="rounded-2xl border border-[#EAE4DA] bg-white p-3 shadow-card">
                    <div className="text-[#8E8980] text-[10px] font-medium">Tokens (P / C)</div>
                    <div className="font-mono font-bold text-[#1E1D1B] mt-0.5">
                      {trace.usage?.prompt_tokens ?? 0} / {trace.usage?.completion_tokens ?? 0}
                    </div>
                  </div>
                </div>

                {trace.failover_used && (
                  <div className="flex items-center gap-2 p-3 rounded-2xl bg-[#FFF4ED] border border-[#FCCCA9] text-xs text-[#9C4417] font-medium">
                    <AlertTriangle className="w-4 h-4 shrink-0 text-[#E57A42]" />
                    Primary provider failed — Failover model was used.
                  </div>
                )}

                <div className="space-y-2">
                  <div className="text-[11px] uppercase tracking-wider text-[#7A746B] font-bold">Node Steps</div>
                  {trace.steps.map((s, i) => (
                    <div key={i} className="rounded-2xl border border-[#EAE4DA] bg-white p-3 space-y-1 shadow-card">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-[#1E1D1B] truncate">{s.node_name}</span>
                        <span className="text-[10px] font-mono text-[#7A746B] shrink-0">{s.duration_ms} ms</span>
                      </div>
                      {s.summary && <div className="text-[11px] text-[#C85F28] font-mono break-all">{s.summary}</div>}
                      {s.details?.hits && Array.isArray(s.details.hits) && s.details.hits.length > 0 && (
                        <div className="pt-1 space-y-1">
                          {s.details.hits.map((h: any, hi: number) => (
                            <div key={hi} className="text-[10px] p-2 rounded-xl bg-[#F7F5F0] text-[#4F4B45] border border-[#EAE4DA]">
                              <span className="text-[#E57A42] font-mono font-bold">[{h.score}]</span> {h.preview}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {sessionState && Object.keys(sessionState).length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider text-[#7A746B] font-bold">
                  Session State
                </div>
                <pre className="p-3 rounded-2xl border border-[#EAE4DA] bg-white text-[11px] font-mono text-[#236B42] overflow-x-auto shadow-card">
                  {JSON.stringify(sessionState, null, 2)}
                </pre>
              </div>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
};
