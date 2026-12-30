// Which cards in the right-hand pane the reviewer has collapsed. Remembered in this browser, so a
// card folded away stays folded from one document to the next.

import { create } from "zustand";

export type PanelId = "refresh" | "tags" | "formulas" | "inspector" | "export" | "decorative" | "headings" | "links" | "fields" | "report";

const KEY = "pdf-accessibility-review.collapsed-panels";

function load(): PanelId[] {
  try {
    const saved: unknown = JSON.parse(globalThis.localStorage?.getItem(KEY) ?? "[]");
    return Array.isArray(saved) ? saved.filter((v): v is PanelId => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function save(collapsed: PanelId[]) {
  try {
    globalThis.localStorage?.setItem(KEY, JSON.stringify(collapsed));
  } catch {
    // Storage off or full: the choice lasts until the page is reloaded.
  }
}

/** The app is about to scroll to something in the card, so it must have its full height at once. */
function unfoldAtOnce() {
  const root = globalThis.document?.documentElement;
  if (!root) return;
  root.classList.add("unfold-at-once");
  setTimeout(() => root.classList.remove("unfold-at-once"), 100);
}

interface Panels {
  collapsed: PanelId[];
  toggle: (id: PanelId) => void;
  /** Unfold a card the app is about to take the reviewer into. */
  open: (id: PanelId) => void;
}

export const usePanels = create<Panels>()((set, get) => ({
  collapsed: load(),
  toggle: (id) => {
    const now = get().collapsed;
    const next = now.includes(id) ? now.filter((p) => p !== id) : [...now, id];
    save(next);
    set({ collapsed: next });
  },
  open: (id) => {
    const now = get().collapsed;
    if (!now.includes(id)) return;
    unfoldAtOnce();
    const next = now.filter((p) => p !== id);
    save(next);
    set({ collapsed: next });
  },
}));

export const useOpen = (id: PanelId) => usePanels((s) => !s.collapsed.includes(id));
