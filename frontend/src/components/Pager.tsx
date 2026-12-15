import { ChevronLeft, ChevronRight } from "lucide-react";

/** Which slice of `total` items page `index` (0-based) shows. */
export function pageSlice(total: number, size: number, index: number) {
  const pages = Math.max(1, Math.ceil(total / size));
  const current = Math.min(Math.max(0, index), pages - 1);
  return { pages, current, start: current * size, end: Math.min(total, (current + 1) * size) };
}

/**
 * Previous / next controls for a long list. Renders nothing when everything fits on one page.
 * `label` names the list for screen readers ("Reading order pages").
 */
export function Pager({
  label,
  total,
  size,
  index,
  onChange,
  compact = false,
}: {
  label: string;
  total: number;
  size: number;
  index: number;
  onChange: (index: number) => void;
  compact?: boolean;
}) {
  const { pages, current, start, end } = pageSlice(total, size, index);
  if (pages <= 1) return null;
  return (
    <nav className={`pager${compact ? " compact" : ""}`} aria-label={label}>
      <button
        type="button"
        className="icon-button"
        onClick={() => onChange(current - 1)}
        disabled={current === 0}
        aria-label="Show previous items"
      >
        <ChevronLeft size={14} aria-hidden="true" />
      </button>
      <span className="pager-status" aria-live="polite">
        <span className="strong">
          {start + 1}–{end}
        </span>{" "}
        of {total}
        <span className="pager-pages">
          {" "}
          · page {current + 1}/{pages}
        </span>
      </span>
      <button
        type="button"
        className="icon-button"
        onClick={() => onChange(current + 1)}
        disabled={current === pages - 1}
        aria-label="Show next items"
      >
        <ChevronRight size={14} aria-hidden="true" />
      </button>
    </nav>
  );
}
