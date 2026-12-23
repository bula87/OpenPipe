import { useEffect, useRef, useState, type ChangeEvent, type Dispatch, type SetStateAction } from 'react';
import { blobToBase64 } from './playgroundUtils';

interface UseAudioRecorderOptions {
  canStart: boolean;
  busy: boolean;
  input: string;
  setInput: Dispatch<SetStateAction<string>>;
  onAudioTurn: (
    note: string,
    displayText: string,
    audio: { data: string; format: string },
  ) => Promise<void> | void;
}

/** Microphone recording + audio upload flow for the Playground composer. */
export function useAudioRecorder({
  canStart,
  busy,
  input,
  setInput,
  onAudioTurn,
}: UseAudioRecorderOptions) {
  const audioFileInputRef = useRef<HTMLInputElement | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const recordedChunksRef = useRef<Blob[]>([]);
  const recordingCancelledRef = useRef(false);
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);

  const canRecordAudio =
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined';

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
    if (!canRecordAudio || !canStart || busy) return;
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
        await onAudioTurn(note, note ? `🎤 ${note}` : '🎤 Voice message', { data: b64, format: fmt });
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      setRecording(false);
    }
  };

  const handleAudioFilePicked = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !canStart || busy) return;
    const b64 = await blobToBase64(file);
    const ext = file.name.split('.').pop()?.toLowerCase() || 'wav';
    const note = input.trim();
    setInput('');
    await onAudioTurn(note, note ? `🎤 ${file.name} — ${note}` : `🎤 ${file.name}`, {
      data: b64,
      format: ext,
    });
  };

  return {
    canRecordAudio,
    recording,
    recordingSeconds,
    audioFileInputRef,
    handleCancelRecording,
    handleToggleRecording,
    handleAudioFilePicked,
  };
}
