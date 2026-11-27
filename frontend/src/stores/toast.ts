import { create } from 'zustand';

interface Toast {
  id: string;
  type: 'success' | 'error' | 'warning' | 'info';
  title: string;
  message?: string;
}

interface ToastState {
  toasts: Toast[];
  addToast: (toast: Omit<Toast, 'id'>) => string;
  dismiss: (id: string) => void;
  success: (title: string, message?: string) => void;
  error: (title: string, message?: string) => void;
  warning: (title: string, message?: string) => void;
  info: (title: string, message?: string) => void;
}

export const useToastStore = create<ToastState>((set) => ({
  toasts: [],
  addToast: (toast) => {
    const id = Math.random().toString(36).substring(2, 9);
    set((state) => ({ toasts: [...state.toasts, { ...toast, id }] }));
    return id;
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
  success: (title, message) => set((state) => ({ toasts: [...state.toasts, { id: Math.random().toString(36).substring(2, 9), type: 'success', title, message }] })),
  error: (title, message) => set((state) => ({ toasts: [...state.toasts, { id: Math.random().toString(36).substring(2, 9), type: 'error', title, message }] })),
  warning: (title, message) => set((state) => ({ toasts: [...state.toasts, { id: Math.random().toString(36).substring(2, 9), type: 'warning', title, message }] })),
  info: (title, message) => set((state) => ({ toasts: [...state.toasts, { id: Math.random().toString(36).substring(2, 9), type: 'info', title, message }] })),
}));

export const toast = {
  success: (title: string, message?: string) => useToastStore.getState().success(title, message),
  error: (title: string, message?: string) => useToastStore.getState().error(title, message),
  warning: (title: string, message?: string) => useToastStore.getState().warning(title, message),
  info: (title: string, message?: string) => useToastStore.getState().info(title, message),
};