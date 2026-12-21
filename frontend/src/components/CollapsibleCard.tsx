// A card in the right-hand pane whose heading folds it away, like Fonts and Headers and footers.

import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";
import { type PanelId, useOpen, usePanels } from "../panels";

export function CollapsibleCard({ id, title, children }: { id: PanelId; title: ReactNode; children: ReactNode }) {
  const open = useOpen(id);
  const toggle = usePanels((s) => s.toggle);
  return (
    <section className="card" aria-labelledby={`${id}-heading`}>
      <h2 id={`${id}-heading`} className="card-head-button">
        <button type="button" aria-expanded={open} aria-controls={`${id}-body`} onClick={() => toggle(id)}>
          <span className="mono-title">{title}</span>
          <ChevronDown size={16} className={open ? "rotate" : ""} aria-hidden="true" />
        </button>
      </h2>
      <div id={`${id}-body`} className="card-body stack-sm" hidden={!open}>
        {children}
      </div>
    </section>
  );
}
