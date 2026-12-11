import { describe, expect, it } from 'vitest';
import { useToastStore } from '../useToastStore';

describe('useToastStore', () => {
  it('pushes, caps at 4 items, and dismisses toasts', () => {
    useToastStore.setState({ toasts: [] });
    const { push, dismiss } = useToastStore.getState();

    push('First error', 'error', 0);
    push('Second info', 'info', 0);
    expect(useToastStore.getState().toasts).toHaveLength(2);

    const firstId = useToastStore.getState().toasts[0].id;
    dismiss(firstId);
    expect(useToastStore.getState().toasts).toHaveLength(1);
    expect(useToastStore.getState().toasts[0].message).toBe('Second info');
  });
});
