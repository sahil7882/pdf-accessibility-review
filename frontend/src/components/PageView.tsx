import { useEffect, useMemo, useRef, useState } from "react";
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist";
import { toSvg, viewBox, type PageSize } from "../coords";
import { missingAlt, notesFor, summary } from "../review";
import { describe, useReview } from "../store";
import type { Element } from "../types";

export type Zoom = number | "fit";

interface Props {
  pdf: PDFDocumentProxy;
  page: number; // 1-based
  zoom: Zoom;
  availableWidth: number; // CSS px the page may use when zoom is "fit"
  showOverlays: boolean;
}

function label(e: Element, index: number, notes: number): string {
  const text = summary(e);
  return (
    `${describe(e, index)}, reading order ${index + 1}` +
    (text ? `: ${text.slice(0, 80)}` : "") +
    (notes ? `; ${notes} review note${notes > 1 ? "s" : ""}` : "") +
    (e.confirmed ? "; checked" : "")
  );
}

/** One page: the pdf.js bitmap with an SVG overlay in displayed-page points (see coords.ts). */
export function PageView({ pdf, page, zoom, availableWidth, showOverlays }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [proxy, setProxy] = useState<PDFPageProxy | null>(null);
  const reviewed = useReview((s) => s.reviewed);
  const selected = useReview((s) => s.selected);
  const select = useReview((s) => s.select);
  const boxRefs = useRef(new Map<number, SVGRectElement>());
  // The page whose bitmap is on screen; boxes follow it, not the requested page.
  const [drawn, setDrawn] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    pdf.getPage(page).then((p) => !cancelled && setProxy(p));
    return () => {
      cancelled = true;
    };
  }, [pdf, page]);

  // The displayed page in points (rotation applied).
  const size: PageSize | null = useMemo(() => {
    if (!proxy) return null;
    const v = proxy.getViewport({ scale: 1 });
    return { width: v.width, height: v.height };
  }, [proxy]);
  const scale = size
    ? zoom === "fit"
      ? Math.max(0.5, Math.min(3, availableWidth / size.width))
      : zoom
    : 1;

  // Render off screen and copy when done, so the visible bitmap never goes blank mid-render and
  // never shows one page under another page's boxes.
  const [rendering, setRendering] = useState(false);
  useEffect(() => {
    if (!proxy || !size || !canvas.current) return;
    const ratio = window.devicePixelRatio || 1;
    const viewport = proxy.getViewport({ scale: scale * ratio });
    const off = document.createElement("canvas");
    off.width = Math.floor(viewport.width);
    off.height = Math.floor(viewport.height);
    setRendering(true);
    const task: RenderTask = proxy.render({ canvas: off, viewport });
    task.promise
      .then(() => {
        const c = canvas.current;
        if (!c) return;
        c.width = off.width;
        c.height = off.height;
        c.style.width = `${size.width * scale}px`;
        c.style.height = `${size.height * scale}px`;
        c.getContext("2d")?.drawImage(off, 0, 0);
        setDrawn(proxy.pageNumber);
        setRendering(false);
      })
      .catch(() => undefined); // cancelled on page or zoom change
    return () => task.cancel();
  }, [proxy, size, scale]);

  const notes = useMemo(() => notesFor(reviewed?.elements ?? []), [reviewed]);
  // Elements on this page, in reading order, with their index in the whole document.
  const onPage = useMemo(
    () =>
      (reviewed?.elements ?? [])
        .map((e, index) => ({ e, index }))
        .filter(({ e }) => e.page === drawn),
    [reviewed, drawn],
  );
  const artifacts = useMemo(
    () => (reviewed?.artifacts ?? []).filter((a) => a.page === drawn),
    [reviewed, drawn],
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

  // Chips are sized in screen pixels, whatever the zoom.
  const px = 1 / scale;
  return (
    <div className="paper" style={size ? { width: size.width * scale, height: size.height * scale } : undefined}>
      <canvas ref={canvas} aria-hidden="true" />
      {(rendering || drawn !== page) && (
        <span className="rendering" aria-hidden="true">
          Rendering page {page}…
        </span>
      )}
      {size && showOverlays && drawn === page && (
        <svg
          className="overlay"
          viewBox={viewBox(size)}
          width={size.width * scale}
          height={size.height * scale}
          role="group"
          aria-label={`Page ${drawn}: ${onPage.length} elements. Arrow keys move between them in reading order.`}
        >
          {artifacts.map((a, i) => (
            <rect
              key={`a${i}`}
              className={`box artifact${a.review?.length ? " flagged" : ""}`}
              {...toSvg(a.bbox, size)}
              aria-hidden="true"
            />
          ))}
          {onPage.map(({ e, index }, position) => {
            const r = toSvg(e.bbox, size);
            const isSelected = index === selected;
            const count = notes[index]?.length ?? 0;
            const chip = `${index + 1}${count ? " !" : e.confirmed ? " ✓" : ""}`;
            const chipW = (chip.length * 6 + 8) * px;
            const chipH = 14 * px;
            const chipX = Math.max(0, r.x - chipW - 2 * px);
            const chipY = Math.max(0, r.y);
            return (
              <g key={index} className={`t-${e.type}${missingAlt(e) ? " missing" : ""}`}>
                <rect
                  ref={(node) => {
                    if (node) boxRefs.current.set(index, node);
                    else boxRefs.current.delete(index);
                  }}
                  className={`box${isSelected ? " selected" : ""}`}
                  {...r}
                  rx={2 * px}
                  role="button"
                  tabIndex={index === tabStop ? 0 : -1}
                  aria-pressed={isSelected}
                  aria-label={label(e, index, count)}
                  onClick={() => select(index)}
                  onKeyDown={(ev) => onKey(ev, position, index)}
                />
                <g aria-hidden="true" className={`chip${count ? " warn" : e.confirmed ? " ok" : ""}`}>
                  <rect x={chipX} y={chipY} width={chipW} height={chipH} rx={3 * px} />
                  <text x={chipX + chipW / 2} y={chipY + chipH * 0.72} fontSize={9.5 * px} textAnchor="middle">
                    {chip}
                  </text>
                </g>
              </g>
            );
          })}
        </svg>
      )}
      {size && !showOverlays && (
        <p className="visually-hidden">Boxes are hidden. The reading order list still lists every element.</p>
      )}
    </div>
  );
}
