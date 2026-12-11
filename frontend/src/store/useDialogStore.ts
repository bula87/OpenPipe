import { create } from 'zustand';

export type DialogVariant = 'danger' | 'warning' | 'default';

export interface ActiveDialog {
  mode: 'confirm' | 'alert';
  title: string;
  message: string;
  confirmLabel: string;
  cancelLabel: string;
  variant: DialogVariant;
  resolve: (result: boolean) => void;
}

interface DialogStore {
  active: ActiveDialog | null;
  open: (dialog: ActiveDialog) => void;
  close: (result: boolean) => void;
}

export const useDialogStore = create<DialogStore>((set, get) => ({
  active: null,
  open: (dialog) => {
    const prev = get().active;
    if (prev) prev.resolve(false);
    set({ active: dialog });
  },
  close: (result) => {
    const cur = get().active;
    set({ active: null });
    if (cur) cur.resolve(result);
  },
}));

export function confirmDialog(options: {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: DialogVariant;
}): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    useDialogStore.getState().open({
      mode: 'confirm',
      title: options.title,
      message: options.message,
      confirmLabel: options.confirmLabel || (options.variant === 'danger' ? 'Delete' : 'Confirm'),
      cancelLabel: options.cancelLabel || 'Cancel',
      variant: options.variant || 'danger',
      resolve,
    });
  });
}

export function alertDialog(options: {
  title: string;
  message: string;
  buttonLabel?: string;
  variant?: DialogVariant;
}): Promise<void> {
  return new Promise<void>((resolve) => {
    useDialogStore.getState().open({
      mode: 'alert',
      title: options.title,
      message: options.message,
      confirmLabel: options.buttonLabel || 'Got it',
      cancelLabel: '',
      variant: options.variant || 'warning',
      resolve: () => resolve(),
    });
  });
}
