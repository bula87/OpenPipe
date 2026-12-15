import React from 'react';
import { Handle, Position, NodeToolbar, useReactFlow, type NodeProps } from '@xyflow/react';
import {
  AlertCircle,
  AlertTriangle,
  Anchor,
  Award,
  Book,
  Brain,
  CheckCircle,
  Clock,
  Compass,
  Cpu,
  Database,
  FileText,
  GitBranch,
  GitMerge,
  Globe,
  Languages,
  Layers,
  LogIn,
  LogOut,
  MessageSquare,
  Mic,
  Search,
  Settings,
  Shield,
  Sliders,
  Smile,
  Trash2,
  TrendingUp,
  Type,
  UserCircle,
  Volume2,
  Wand2,
} from 'lucide-react';
import { useManifestStore } from '../../../store/useManifestStore';
import { useI18n } from '../../../i18n';
import {
  getLocalizedNodeCategory,
  getLocalizedNodeName,
  getLocalizedPortLabel,
} from '../../../i18n/pluginI18n';

const ICON_MAP: Record<string, React.ElementType> = {
  'log-in': LogIn,
  'log-out': LogOut,
  'message-square': MessageSquare,
  mic: Mic,
  'volume-2': Volume2,
  layers: Layers,
  book: Book,
  brain: Brain,
  database: Database,
  'file-text': FileText,
  sliders: Sliders,
  'git-branch': GitBranch,
  'git-merge': GitMerge,
  search: Search,
  'wand-2': Wand2,
  shield: Shield,
  'check-circle': CheckCircle,
  'user-circle': UserCircle,
  settings: Settings,
  compass: Compass,
  languages: Languages,
  smile: Smile,
  anchor: Anchor,
  clock: Clock,
  globe: Globe,
  type: Type,
  cpu: Cpu,
  award: Award,
  'trending-up': TrendingUp,
};

const ACCENT_MAP: Record<string, string> = {
  emerald: 'border-emerald-500/70 text-emerald-400',
  purple: 'border-purple-500/70 text-purple-400',
  amber: 'border-amber-500/70 text-amber-400',
  violet: 'border-violet-500/70 text-violet-400',
  cyan: 'border-cyan-500/70 text-cyan-400',
  indigo: 'border-indigo-500/70 text-indigo-400',
  orange: 'border-orange-500/70 text-orange-400',
  red: 'border-rose-500/70 text-rose-400',
  teal: 'border-teal-500/70 text-teal-400',
  pink: 'border-pink-500/70 text-pink-400',
  slate: 'border-slate-500/70 text-slate-300',
};

export const UniversalNode: React.FC<NodeProps> = ({ id, data, selected }) => {
  const { locale, t } = useI18n();
  const nodeById = useManifestStore((s) => s.nodeById);
  const { deleteElements } = useReactFlow();
  const pluginType = String(data.plugin_type || '');
  const manifest = nodeById[pluginType];

  const Icon = ICON_MAP[manifest?.icon || 'cpu'] || Cpu;
  const accent = ACCENT_MAP[manifest?.color || 'slate'] || ACCENT_MAP.slate;
  const validationError = data.validationError as string | undefined;
  const validationWarning = data.validationWarning as string | undefined;

  const inputs = manifest?.io_inputs || [];
  const outputs = manifest?.io_outputs || [];

  const borderCls = validationError
    ? 'border-rose-500 ring-2 ring-rose-500/30'
    : validationWarning
      ? 'border-amber-500/80'
      : selected
        ? `${accent.split(' ')[0]} ring-2 ring-indigo-500/30`
        : 'border-slate-700/80 hover:border-slate-600';

  const subtitle =
    pluginType === 'openai_api_ingress' && data.model_slug
      ? `model: ${data.model_slug}`
      : getLocalizedNodeCategory(manifest, locale) || pluginType;

  return (
    <div className={`min-w-[180px] sm:min-w-[195px] rounded-xl bg-slate-900/95 border-2 shadow-lg transition-all ${borderCls}`}>
      <NodeToolbar isVisible={selected} position={Position.Top} offset={6}>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            void deleteElements({ nodes: [{ id }] });
          }}
          className="flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-slate-900 border border-slate-700 text-xs text-rose-400 hover:bg-rose-500/20 shadow"
        >
          <Trash2 className="w-3.5 h-3.5" /> {t('common.delete')}
        </button>
      </NodeToolbar>

      {validationError && (
        <div title={validationError} className="absolute -top-2 -right-2 w-5 h-5 rounded-full bg-rose-500 flex items-center justify-center shadow">
          <AlertCircle className="w-3.5 h-3.5 text-white" />
        </div>
      )}
      {!validationError && validationWarning && (
        <div title={validationWarning} className="absolute -top-2 -right-2 w-5 h-5 rounded-full bg-amber-500 flex items-center justify-center shadow">
          <AlertTriangle className="w-3.5 h-3.5 text-slate-950" />
        </div>
      )}

      <div className="px-3 py-2.5 border-b border-slate-800/80 flex items-center gap-2">
        <Icon className={`w-4 h-4 shrink-0 ${accent.split(' ')[1]}`} />
        <div className="min-w-0">
          <div className="text-xs font-semibold text-slate-100 truncate">
            {getLocalizedNodeName(manifest, locale, pluginType)}
          </div>
          <div className="text-[10px] text-slate-400 truncate font-mono">{subtitle}</div>
        </div>
      </div>

      <div className="px-2.5 py-2.5 flex justify-between gap-4 text-[11px] text-slate-400">
        <div className="space-y-2">
          {inputs.map((p) => (
            <div key={p.id} className="relative flex items-center pl-2">
              <Handle
                type="target"
                position={Position.Left}
                id={p.id}
                style={{ left: -12, width: 13, height: 13 }}
                className="!bg-indigo-400 !border-2 !border-slate-900"
              />
              <span>{getLocalizedPortLabel(manifest, p, locale)}</span>
            </div>
          ))}
        </div>
        <div className="space-y-2 text-right">
          {outputs.map((p) => (
            <div key={p.id} className="relative flex items-center justify-end pr-2">
              <span>{getLocalizedPortLabel(manifest, p, locale)}</span>
              <Handle
                type="source"
                position={Position.Right}
                id={p.id}
                style={{ right: -12, width: 13, height: 13 }}
                className="!bg-emerald-400 !border-2 !border-slate-900"
              />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
