// The AI provider settings, loaded once and shared: the settings screen edits them, and the top
// bar says truthfully whether documents stay on this computer.

import { create } from "zustand";
import { api } from "./api";
import type { AiProvider, AiSettings } from "./types";

interface AiState {
  settings: AiSettings | null;
  load: () => Promise<void>;
  set: (s: AiSettings) => void;
}

export const useAi = create<AiState>()((set) => ({
  settings: null,
  load: async () => {
    try {
      set({ settings: await api.aiSettings() });
    } catch {
      // settings unavailable (an older server): treat AI as off
    }
  },
  set: (settings) => set({ settings }),
}));

export function activeProvider(s: AiSettings | null): AiProvider | null {
  if (!s?.enabled || !s.provider) return null;
  return s.providers.find((p) => p.id === s.provider) ?? null;
}

/** One line for the top bar about where documents go. */
export function privacyLine(s: AiSettings | null): { cloud: boolean; text: string } {
  const p = activeProvider(s);
  if (!p) return { cloud: false, text: "Local only · documents stay on this computer" };
  if (!p.leaves_machine) return { cloud: false, text: "Local only · AI runs on this computer" };
  const where = p.id === "openai_compatible" ? hostOf(p.base_url) : p.destination;
  return { cloud: true, text: `AI on · page crops can go to ${where}` };
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host || url;
  } catch {
    return url;
  }
}
