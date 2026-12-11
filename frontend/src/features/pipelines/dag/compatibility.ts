import type { IOPortDecl } from '../../../api/client';

export type CompatLevel = 'full' | 'soft' | 'hard';

export function checkPortCompatibility(
  source: Pick<IOPortDecl, 'io_type' | 'stream_modes'>,
  target: Pick<IOPortDecl, 'io_type' | 'stream_modes'>,
): { level: CompatLevel; message: string | null } {
  if (source.io_type !== target.io_type && source.io_type !== 'any' && target.io_type !== 'any') {
    return {
      level: 'hard',
      message: `Type mismatch: ${source.io_type} → ${target.io_type}`,
    };
  }
  const norm = (modes: string[]) => new Set(modes.map((m) => (m === 'batch' ? 'none' : m === 'generator' ? 'stream' : m)));
  const s = norm(source.stream_modes || ['batch']);
  const t = norm(target.stream_modes || ['batch']);
  for (const m of s) {
    if (t.has(m)) return { level: 'full', message: null };
  }
  return {
    level: 'soft',
    message: 'Stream mode will be buffered automatically at runtime.',
  };
}
