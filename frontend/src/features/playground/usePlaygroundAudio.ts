import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { api } from '../../api/client';
import { buildPhraseKey } from '../../components/MarkdownContent';
import { audioPayloadToBlobUrl, type ChatAudioPayload, type ChatMsg } from './chatUtils';

interface UsePlaygroundAudioOptions {
  activeSessionId: string | null;
  setMessages: Dispatch<SetStateAction<ChatMsg[]>>;
}

/** On-demand phrase pronunciation and single-message TTS playback state. */
export function usePlaygroundAudio({ activeSessionId, setMessages }: UsePlaygroundAudioOptions) {
  const [speakingMsgId, setSpeakingMsgId] = useState<string | null>(null);
  const [activePhraseKey, setActivePhraseKey] = useState<string | null>(null);
  const [activePhraseState, setActivePhraseState] = useState<'loading' | 'playing' | null>(null);
  const phraseAudioCacheRef = useRef<Map<string, ChatAudioPayload>>(new Map());
  const phraseAudioElRef = useRef<HTMLAudioElement | null>(null);
  const phraseBlobRevokeRef = useRef<(() => void) | null>(null);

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

  return {
    speakingMsgId,
    activePhraseKey,
    activePhraseState,
    handleSpeakPhrase,
    handleSpeakMessage,
  };
}
