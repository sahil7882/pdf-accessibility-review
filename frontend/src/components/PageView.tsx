import { useEffect, useMemo, useRef, useState } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { toSvg, viewBox, type PageSize } from "../coords";
import { describe, useReview } from "../store";
import type { Element } from "../types";

interface Props {
  pdf: PDFDocumentProxy;
  page: number; // 1-based
  scale: number;
}

function label(e: Element, index: number): string {
  const text = (e.text ?? e.alt ?? "").trim();
  const flags = e.review?.length ?? 0;
  return (
    `${describe(e, index)}, reading order ${index + 1}` +
    (text ? `: ${text.slice(0, 80)}` : "") +
    (flags ? `; ${flags} review note${flags > 1 ? "s" : ""}` : "")
  );
}

/** One page: the pdf.js bitmap with an SVG overlay in displayed-page points (see coords.ts). */
export function PageView({ pdf, page, scale }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<PageSize | null>(null);
  const reviewed = useReview((s) => s.reviewed);
  const selected = useReview((s) => s.selected);
  const select = useReview((s) => s.select);
  const boxRefs = useRef(new Map<number, SVGRectElement>());

  useEffect(() => {
    let task: RenderTask | null = null;
    let cancelled = false;
    pdf.getPage(page).then((p) => {
      if (cancelled || !canvas.current) return;
      const base = p.getViewport({ scale: 1 }); // the displayed page in points (rotation applied)
      setSize({ width: base.width, height: base.height });
      const ratio = window.devicePixelRatio || 1;
      const viewport = p.getViewport({ scale: scale * ratio });
      const c = canvas.current;
      c.width = Math.floor(viewport.width);
      c.height = Math.floor(viewport.height);
      c.style.width = `${base.width * scale}px`;
      c.style.height = `${base.height * scale}px`;
      task = p.render({ canvas: c, viewport });
      task.promise.catch(() => undefined); // cancelled on page change
    });
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [pdf, page, scale]);

  // Elements on this page, in reading order, with their index in the whole document.
  const onPage = useMemo(
    () =>
      (reviewed?.elements ?? [])
        .map((e, index) => ({ e, index }))
        .filter(({ e }) => e.page === page),
    [reviewed, page],
  );
  const artifacts = useMemo(
    () => (reviewed?.artifacts ?? []).filter((a) => a.page === page),
    [reviewed, page],
  );
  const tabStop = onPage.some(({ index }) => index === selected) ? selected : onPage[0]?.index;

  function onKey(event: React.KeyboardEvent, position: number, index: number) {
    const moves: Record<string, number> = {
      ArrowDown: position + 1,
      ArrowRight: position + 1,
      ArrowUp: position - 1,
      ArrowLeft: position - 1,
      Home: 0,
      End: onPage.length - 1,
    };
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      select(index);
    } else if (event.key in moves) {
      event.preventDefault();
      const target = onPage[Math.max(0, Math.min(onPage.length - 1, moves[event.key]))];
      if (target) {
        select(target.index);
        boxRefs.current.get(target.index)?.focus();
      }
    }
  }

  return (
    <div className="page-view">
      <canvas ref={canvas} aria-hidden="true" />
      {size && (
        <svg
          className="overlay"
          viewBox={viewBox(size)}
          width={size.width * scale}
          height={size.height * scale}
          role="group"
          aria-label={`Page ${page}: ${onPage.length} elements. Arrow keys move between them in reading order.`}
        >
          {artifacts.map((a, i) => {
            const r = toSvg(a.bbox, size);
            return (
              <rect
                key={`a${i}`}
                className={`box artifact${a.review?.length ? " flagged" : ""}`}
                {...r}
                aria-hidden="true"
              />
            );
          })}
          {onPage.map(({ e, index }, position) => {
            const r = toSvg(e.bbox, size);
            const isSelected = index === selected;
            return (
              <g key={index}>
                <rect
                  ref={(node) => {
                    if (node) boxRefs.current.set(index, node);
                    else boxRefs.current.delete(index);
                  }}
                  className={`box type-${e.type}${isSelected ? " selected" : ""}${
                    e.review?.length ? " flagged" : ""
                  }`}
                  {...r}
                  role="button"
                  tabIndex={index === tabStop ? 0 : -1}
                  aria-pressed={isSelected}
                  aria-label={label(e, index)}
                  onClick={() => select(index)}
                  onKeyDown={(ev) => onKey(ev, position, index)}
                />
                {/* Left of the box, so it never covers the text; inside only at the page edge. */}
                <text
                  className="order-badge"
                  x={r.x >= 14 ? r.x - 2 : r.x + 2}
                  y={r.y + 8}
                  textAnchor={r.x >= 14 ? "end" : "start"}
                  aria-hidden="true"
                >
                  {index + 1}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
