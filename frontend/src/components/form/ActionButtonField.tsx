import React, { useState } from 'react';
import { Trash2 } from 'lucide-react';
import { api } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { FieldWrapper } from './FieldWrapper';

export const ActionButtonField: React.FC<{
  title: string;
  description?: string;
  options: Record<string, any>;
  formData: Record<string, any>;
  widgetContext: Record<string, any>;
}> = ({ title, description, options, formData, widgetContext }) => {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const runAction = async () => {
    if (options.confirm) {
      const ok = await confirmDialog({
        title: `${title}?`,
        message: description || `Are you sure you want to run "${title}"?`,
        confirmLabel: 'Confirm',
        variant: options.variant === 'danger' ? 'danger' : 'warning',
      });
      if (!ok) return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const req = options.request || {};
      const body: Record<string, any> = {};
      for (const k of req.body_from_form || []) {
        if (formData[k] !== undefined) body[k] = formData[k];
      }
      for (const k of req.body_from_context || []) {
        if (widgetContext[k] !== undefined) body[k] = widgetContext[k];
      }
      await api.request({ method: req.method || 'POST', url: req.url, data: body });
      setFeedback('Done');
    } catch (err: any) {
      setFeedback(err?.message || 'Failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pt-1">
      <button
        type="button"
        disabled={busy}
        onClick={runAction}
        className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 text-xs font-medium disabled:opacity-50"
      >
        <Trash2 className="w-3.5 h-3.5" />
        {busy ? 'Running…' : title}
      </button>
      {feedback && <p className="text-[11px] text-emerald-400 mt-1">{feedback}</p>}
      {description && <p className="text-[11px] text-slate-400 mt-1">{description}</p>}
    </div>
  );
};

interface StageDraft {
  id: string;
  label: string;
  advancement_mode?: string;
  min_turns?: number;
  min_minutes?: number;
  milestones?: string[];
  criteria?: string;
  behavior_instructions?: string;
  test_instructions?: string;
}

