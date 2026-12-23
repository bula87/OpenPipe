/** Pure helpers for the Playground (audio autoplay preferences, timers, file encoding). */
export type AudioResponseMode = 'manual' | 'no_autoplay' | 'autoplay';

const AUTOPLAY_SESSION_STORAGE_KEY = 'openpipe_audio_autoplay_by_session';

export function loadSessionAutoPlayMode(sessionId: string | null): AudioResponseMode {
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

export function saveSessionAutoPlayMode(sessionId: string, mode: AudioResponseMode): void {
  try {
    const raw = localStorage.getItem(AUTOPLAY_SESSION_STORAGE_KEY);
    const map = raw ? JSON.parse(raw) : {};
    const next = map && typeof map === 'object' ? { ...map, [sessionId]: mode } : { [sessionId]: mode };
    localStorage.setItem(AUTOPLAY_SESSION_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage errors
  }
}

export function formatRecordingTimer(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

export function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const res = String(reader.result || '');
      const idx = res.indexOf(',');
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.onerror = () => reject(new Error('Failed to read audio'));
    reader.readAsDataURL(blob);
  });
}
