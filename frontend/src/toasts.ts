// Short confirmations ("Review saved."). Shown briefly and announced through one polite live
// region (Toaster); errors that need action stay on screen in their own panel instead.

import { create } from "zustand";

export type Tone = "success" | "info" | "error";

export interface Toast {
  id: number;
  message: string;
  tone: Tone;
  leaving?: boolean; // fading out
}

interface ToastState {
  toasts: Toast[];
  push: (message: string, tone?: Tone) => void;
  dismiss: (id: number) => void;
}

let next = 1;

export const useToasts = create<ToastState>()((set, get) => ({
  toasts: [],
  push: (message, tone = "success") => {
    const id = next++;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { id, message, tone }] }));
    window.setTimeout(() => get().dismiss(id), 4000);
  },
  dismiss: (id) => {
    set((s) => ({ toasts: s.toasts.map((t) => (t.id === id ? { ...t, leaving: true } : t)) }));
    window.setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), 200);
  },
}));

export const toast = (message: string, tone?: Tone) => useToasts.getState().push(message, tone);
