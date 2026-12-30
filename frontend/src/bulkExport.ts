// Exporting many documents at once: which were picked, what is still open in each, and how far the
// exports are. Kept outside the Documents screen, so it is still there after a look at one of them.
// The server does the exporting, also when this page is closed.

import { create } from "zustand";
import { api } from "./api";
import { fieldViews, unnamed } from "./forms";
import { langUnchecked } from "./languages";
import { openDecisions } from "./review";
import type { DocumentFields, DocumentInfo, Reviewed } from "./types";

/** One ZIP file holds at most this many (the server's MAX_ZIP). */
export const MOST = 200;

/** What a person should know before this document is exported without another look. */
export function reasonsAgainst(reviewed: Reviewed, form: DocumentFields): string[] {
  const { elements, artifacts, tags_choice: tagsChoice, recognised } = reviewed;
  const open = openDecisions(elements, artifacts, {
    langGuessed: langUnchecked(reviewed),
    tagsChoice,
    recognised,
    unnamedFields: unnamed(fieldViews(form, elements, reviewed)),
  }).lines;
  const untouched = tagsChoice !== "keep" && elements.length > 0 && !elements.some((e) => e.confirmed);
  return [
    ...(untouched ? [`nobody has checked its tags: 0 of ${elements.length} elements`] : []),
    ...open,
    ...(form.signed ? ["it is digitally signed: the exported copy will not be validly signed"] : []),
  ];
}

export type Step = "off" | "pick" | "look" | "ask" | "run";

interface BulkExport {
  step: Step;
  picked: ReadonlySet<string>;
  /** Documents looked at so far. */
  looked: number;
  /** For each document something is open in: what. The others can be exported. */
  open: ReadonlyMap<string, string[]>;
  /** Documents to export all the same. */
  include: ReadonlySet<string>;
  /** Documents that go into the ZIP file, once they are exported. */
  running: string[];
  /** The exports are being started: the list of documents does not show them yet. */
  starting: boolean;
  /** Exports that could not be started, and why. */
  refused: ReadonlyMap<string, string>;
  start: () => void;
  stop: () => void;
  pick: (ids: Iterable<string>) => void;
  setInclude: (id: string, on: boolean) => void;
  /** Look at what is open in the picked documents, and export at once when nothing is. `again`:
   * only look, after the reviewer has been to one of them. `refresh` asks for the list anew. */
  look: (docs: DocumentInfo[], refresh: () => Promise<void>, again?: boolean) => Promise<void>;
  /** Export what can be, and what was included. */
  run: (docs: DocumentInfo[], refresh: () => Promise<void>) => Promise<void>;
}

const FRESH = {
  picked: new Set<string>(),
  looked: 0,
  open: new Map<string, string[]>(),
  include: new Set<string>(),
  running: [] as string[],
  starting: false,
  refused: new Map<string, string>(),
};

/** Exported since the last change to its review: nothing to ask or do again. */
const isExported = (d: DocumentInfo) => d.export_status === "exported";

export const useBulkExport = create<BulkExport>()((set, get) => {
  let round = 0; // a look that was cancelled must not go on
  const chosen = (docs: DocumentInfo[]) => docs.filter((d) => get().picked.has(d.id) && d.status === "ready");
  return {
    step: "off",
    ...FRESH,
    start: () => set({ step: "pick", ...FRESH }),
    stop: () => {
      round++;
      set({ step: "off", ...FRESH });
    },
    pick: (ids) => set({ picked: new Set(ids) }),
    setInclude: (id, on) =>
      set((s) => {
        const include = new Set(s.include);
        if (on) include.add(id);
        else include.delete(id);
        return { include };
      }),
    look: async (docs, refresh, again = false) => {
      const mine = ++round;
      const wanted = chosen(docs);
      if (!wanted.length) return;
      set((s) => ({ step: "look", looked: 0, open: new Map(), include: again ? s.include : new Set() }));
      const open = new Map<string, string[]>();
      for (const [i, d] of wanted.entries()) {
        if (!isExported(d)) {
          try {
            const [{ reviewed }, form] = await Promise.all([api.reviewed(d.id), api.fields(d.id)]);
            const reasons = reasonsAgainst(reviewed, form);
            if (reasons.length) open.set(d.id, reasons);
          } catch (e) {
            open.set(d.id, [`it could not be looked at: ${(e as Error).message}`]);
          }
          if (mine !== round) return;
        }
        set({ looked: i + 1 });
      }
      set({ open });
      if (open.size || again) set({ step: "ask" });
      else await get().run(docs, refresh);
    },
    run: async (docs, refresh) => {
      const mine = round;
      const { open, include } = get();
      const go = chosen(docs).filter((d) => !open.has(d.id) || include.has(d.id));
      if (!go.length) return;
      const refused = new Map<string, string>();
      set({ step: "run", running: go.map((d) => d.id), starting: true, refused });
      for (const d of go) {
        if (isExported(d) || d.export_status === "exporting") continue;
        try {
          await api.startExport(d.id);
        } catch (e) {
          refused.set(d.id, (e as Error).message);
        }
      }
      await refresh().catch(() => {});
      if (mine === round) set({ starting: false, refused });
    },
  };
});
