import React, { useEffect, useRef, useState } from 'react';
import { Pause, Play } from 'lucide-react';
import { type ChatAudioPayload, audioPayloadToBlobUrl } from './chatUtils';

const SPEED_STEPS = [1, 1.25, 1.5, 0.75] as const;

function formatClock(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '0:00';
  const total = Math.floor(sec);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

interface AudioBubblePlayerProps {
  audio: ChatAudioPayload;
  variant: 'user' | 'assistant';
  autoPlay?: boolean;
  onAutoPlayed?: () => void;
  speedTitle?: string;
}

export const AudioBubblePlayer: React.FC<AudioBubblePlayerProps> = ({
  audio,
  variant,
  autoPlay = false,
  onAutoPlayed,
  speedTitle = 'Playback speed',
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const autoPlayedRef = useRef(false);
  const [srcUrl, setSrcUrl] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [speedIdx, setSpeedIdx] = useState(0);

  const speed = SPEED_STEPS[speedIdx];

  useEffect(() => {
    const resolved = audioPayloadToBlobUrl(audio);
    setSrcUrl(resolved?.url || null);
    setPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    return () => {
      resolved?.revoke();
    };
  }, [audio.data, audio.format, audio.mime_type]);

  useEffect(() => {
    const el = audioRef.current;
    if (el) {
      el.playbackRate = speed;
    }
  }, [speed, srcUrl]);

  useEffect(() => {
    if (!autoPlay || !srcUrl || autoPlayedRef.current) return;
    const el = audioRef.current;
    if (!el) return;
    autoPlayedRef.current = true;
    el.playbackRate = speed;
    const p = el.play();
    if (p && typeof p.then === 'function') {
      p.then(() => {
        onAutoPlayed?.();
      }).catch(() => {
        // Browser autoplay policy blocked playback; user can tap Play manually
        onAutoPlayed?.();
      });
    } else {
      onAutoPlayed?.();
    }
  }, [autoPlay, srcUrl, speed, onAutoPlayed]);

  if (!srcUrl) return null;

  const isUser = variant === 'user';
  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

  const togglePlay = () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      el.playbackRate = speed;
      void el.play().catch(() => {});
    } else {
      el.pause();
    }
  };

  const handleSeek = (e: React.ChangeEvent<HTMLInputElement>) => {
    const el = audioRef.current;
    const next = Number(e.target.value);
    if (el && Number.isFinite(next)) {
      el.currentTime = next;
      setCurrentTime(next);
    }
  };

  const cycleSpeed = () => {
    setSpeedIdx((i) => (i + 1) % SPEED_STEPS.length);
  };

  return (
    <div
      onClick={(e) => e.stopPropagation()}
      className={`flex items-center gap-2.5 rounded-2xl px-2.5 py-2 min-w-[220px] max-w-sm select-none ${
        isUser
          ? 'bg-white/10 border border-white/15 text-white'
          : 'bg-[#F7F5F0] border border-[#EAE4DA] text-[#1E1D1B]'
      }`}
    >
      <audio
        ref={audioRef}
        preload="metadata"
        src={srcUrl}
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) setDuration(d);
        }}
        onDurationChange={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) setDuration(d);
        }}
        onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setCurrentTime(0);
        }}
      />

      <button
        type="button"
        onClick={togglePlay}
        aria-label={playing ? 'Pause audio' : 'Play audio'}
        className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 transition-colors ${
          isUser
            ? 'bg-[#F7945E] hover:bg-[#E57A42] text-white'
            : 'bg-[#21201E] hover:bg-[#353330] text-white'
        }`}
      >
        {playing ? (
          <Pause className="w-3.5 h-3.5 fill-current" />
        ) : (
          <Play className="w-3.5 h-3.5 fill-current ml-0.5" />
        )}
      </button>

      <div className="flex-1 min-w-0 flex flex-col gap-1">
        <div className="relative h-2 flex items-center">
          <div
            className={`w-full h-1.5 rounded-full overflow-hidden ${
              isUser ? 'bg-white/20' : 'bg-[#E2DCD0]'
            }`}
          >
            <div
              className={`h-full rounded-full transition-[width] duration-100 ${
                isUser ? 'bg-[#F7945E]' : 'bg-[#21201E]'
              }`}
              style={{ width: `${progressPct}%` }}
            />
          </div>
          <input
            type="range"
            min={0}
            max={duration || 1}
            step={0.05}
            value={Math.min(currentTime, duration || 1)}
            onChange={handleSeek}
            aria-label="Seek audio"
            className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
          />
        </div>
        <div
          className={`flex items-center justify-between text-[10px] font-mono leading-none ${
            isUser ? 'text-white/70' : 'text-[#7A746B]'
          }`}
        >
          <span>{formatClock(currentTime)}</span>
          <span>{duration > 0 ? formatClock(duration) : '--:--'}</span>
        </div>
      </div>

      <button
        type="button"
        onClick={cycleSpeed}
        title={speedTitle}
        className={`px-1.5 py-0.5 rounded-lg text-[10px] font-mono font-bold shrink-0 transition-colors ${
          isUser
            ? 'bg-white/15 hover:bg-white/25 text-white'
            : 'bg-white hover:bg-[#EFECE4] border border-[#E2DCD0] text-[#4F4B45]'
        }`}
      >
        {speed}×
      </button>
    </div>
  );
};
