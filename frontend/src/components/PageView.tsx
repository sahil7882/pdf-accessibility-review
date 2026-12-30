import { useEffect, useMemo, useRef, useState } from "react";
import { calm, EASE, scrollHow } from "../motion";
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist";
import { toContract, toSvg, viewBox, type PageSize, type SvgRect } from "../coords";
import { pageRuns, textIn } from "../pageText";
import { fieldKey, type FieldView } from "../forms";
import { missingAlt, notesFor, summary } from "../review";
import { BOXED, describe, useReview } from "../store";
import type { BBox, Element } from "../types";

export type Zoom = number | "fit";

interface Props {
  pdf: PDFDocumentProxy;
  page: number; // 1-based
  zoom: Zoom;
  availableWidth: number; // CSS px the page may use when zoom is "fit"
  showOverlays: boolean;
  /** Draw mode: a drag on the page adds an element. */
  drawing?: boolean;
  onDrawEnd?: () => void;
  /** Boxes to point out that are not elements, such as a link. */
  mark?: { page: number; bboxes: BBox[] } | null;
  /** Form fields to outline. */
  fields?: FieldView[];
  /** Goes up when the selected element is asked for again. */
  shown?: number;
}

/** A box being dragged: a corner of the selected element, or a new box. Viewbox points. */
type Drag =
  | { kind: "resize"; index: number; fixed: { x: number; y: number }; rect: SvgRect }
  | { kind: "draw"; fixed: { x: number; y: number }; rect: SvgRect };

const MIN_SIZE = 4; // points: smaller drags are clicks
const CORNERS = ["nw", "ne", "sw", "se"] as const;

function rectFrom(a: { x: number; y: number }, b: { x: number; y: number }): SvgRect {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) };
}

const EDGE = 16; // px kept free around the selected element
const DOCK = 72; // and at the bottom, where the dock floats over the page

/** How far to scroll so that a..b is seen between from..to. Nothing, when it is; the start, when it can't all be. */
function shift(a: number, b: number, from: number, to: number): number {
  if (a >= from && b <= to) return 0;
  if (b - a > to - from) return a >= from && a <= (from + to) / 2 ? 0 : a - from;
  return (a + b) / 2 - (from + to) / 2;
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
export function PageView({ pdf, page, zoom, availableWidth, showOverlays, drawing = false, onDrawEnd, mark, fields = [], shown }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [proxy, setProxy] = useState<PDFPageProxy | null>(null);
  const reviewed = useReview((s) => s.reviewed);
  const selected = useReview((s) => s.selected);
  const picked = useReview((s) => s.picked);
  const select = useReview((s) => s.select);
  const setBox = useReview((s) => s.setBox);
  const addElement = useReview((s) => s.addElement);
  const boxRefs = useRef(new Map<number, SVGRectElement>());
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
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
  const shownPage = useRef<number | null>(null); // a new page fades in; a new zoom does not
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
        if (shownPage.current !== proxy.pageNumber && !calm()) c.animate({ opacity: [0.2, 1] }, { duration: 260, easing: EASE });
        shownPage.current = proxy.pageNumber;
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

  /** Pointer position in viewbox points, kept on the page. */
  function point(ev: React.PointerEvent) {
    const r = svg.current!.getBoundingClientRect();
    const clamp = (v: number, max: number) => Math.max(0, Math.min(max, v));
    return { x: clamp((ev.clientX - r.left) / scale, size!.width), y: clamp((ev.clientY - r.top) / scale, size!.height) };
  }

  function startResize(ev: React.PointerEvent, index: number, corner: (typeof CORNERS)[number]) {
    if (!size) return;
    ev.preventDefault();
    ev.stopPropagation();
    svg.current?.setPointerCapture(ev.pointerId);
    const r = toSvg(reviewed!.elements[index].bbox, size);
    // The opposite corner stays put.
    const fixed = { x: corner.endsWith("w") ? r.x + r.width : r.x, y: corner.startsWith("n") ? r.y + r.height : r.y };
    setDrag({ kind: "resize", index, fixed, rect: r });
  }

  function onPointerDown(ev: React.PointerEvent) {
    if (!drawing || !size || ev.button !== 0) return;
    ev.preventDefault();
    svg.current?.setPointerCapture(ev.pointerId);
    const p = point(ev);
    setDrag({ kind: "draw", fixed: p, rect: { ...p, width: 0, height: 0 } });
  }

  function onPointerMove(ev: React.PointerEvent) {
    if (!drag) return;
    setDrag({ ...drag, rect: rectFrom(drag.fixed, point(ev)) });
  }

  async function onPointerUp(ev: React.PointerEvent) {
    if (!drag || !size) return;
    setDrag(null);
    const rect = rectFrom(drag.fixed, point(ev)); // where it was let go, which may be past the last move drawn
    if (rect.width < MIN_SIZE || rect.height < MIN_SIZE) return;
    // A pointer is no more precise than a point: whole points keep the edit log readable.
    const bbox = toContract(rect, size).map(Math.round) as Element["bbox"];
    const text = textIn(await pageRuns(pdf, page), bbox);
    if (drag.kind === "resize") {
      setBox(drag.index, bbox, text);
    } else {
      // Text under the box: a paragraph (retag it as a heading in the inspector). None: a figure.
      addElement(text ? { type: "P", page, bbox, text } : { type: "Figure", page, bbox, alt: "" });
      onDrawEnd?.();
    }
  }

  // Draw mode ends with Escape too.
  useEffect(() => {
    if (!drawing) return;
    const onKey = (ev: KeyboardEvent) => ev.key === "Escape" && onDrawEnd?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawing, onDrawEnd]);

  // Bring the selected element into view, and start a page that was turned to at its top.
  const paper = useRef<HTMLDivElement>(null);
  const seenPage = useRef<number | null>(null);
  const clicked = useRef(false); // on the page itself, so it is seen already: don't move it from under the pointer
  const inView = availableWidth > 0; // not in a narrow window that shows another pane
  useEffect(() => {
    const box = paper.current?.closest(".canvas-scroll");
    if (!box || !paper.current || !size || drawn !== page || !inView) return;
    const turned = seenPage.current !== drawn;
    seenPage.current = drawn;
    if (turned) box.scrollTo({ top: 0, behavior: "auto" });
    const byClick = clicked.current;
    clicked.current = false;
    const e = selected === null ? undefined : useReview.getState().reviewed?.elements[selected];
    if (byClick || !e || e.page !== drawn) return;
    const r = toSvg(e.bbox, size);
    const p = paper.current.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    const x = p.left + r.x * scale;
    const y = p.top + r.y * scale;
    const left = shift(x, x + r.width * scale, b.left + EDGE, b.left + box.clientWidth - EDGE);
    const top = shift(y, y + r.height * scale, b.top + EDGE, b.top + box.clientHeight - DOCK);
    if (left || top) box.scrollBy({ left, top, behavior: turned ? "auto" : scrollHow() });
  }, [selected, shown, drawn, page, inView]); // eslint-disable-line react-hooks/exhaustive-deps -- not on a zoom or an edit

  const markRef = useRef<SVGRectElement>(null);
  useEffect(() => {
    if (mark?.page === drawn) markRef.current?.scrollIntoView({ block: "center", inline: "nearest", behavior: scrollHow() });
  }, [mark, drawn]);

  const selectedEl = selected !== null ? reviewed?.elements[selected] : undefined;
  const resizable = selectedEl && selectedEl.page === drawn && BOXED.has(selectedEl.type) && !drawing;

  // Chips are sized in screen pixels, whatever the zoom.
  const px = 1 / scale;
  return (
    <div ref={paper} className="paper" style={size ? { width: size.width * scale, height: size.height * scale } : undefined}>
      <canvas ref={canvas} aria-hidden="true" />
      {(rendering || drawn !== page) && (
        <span className="rendering" aria-hidden="true">
          Rendering page {page}…
        </span>
      )}
      {size && showOverlays && drawn === page && (
        <svg
          ref={svg}
          className={`overlay${drawing ? " drawing" : ""}${drag ? " dragging" : ""}`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={(ev) => void onPointerUp(ev)}
          onPointerCancel={() => setDrag(null)}
          viewBox={viewBox(size)}
          width={size.width * scale}
          height={size.height * scale}
          role="group"
          aria-label={`Page ${drawn}: ${onPage.length} elements. Arrow keys move between them in reading order.${drawing ? " Drawing a new box: drag on the page, or press Escape to stop." : ""}`}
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
                  className={`box${isSelected ? " selected" : ""}${picked.has(index) ? " picked" : ""}`}
                  {...r}
                  rx={2 * px}
                  role="button"
                  tabIndex={index === tabStop ? 0 : -1}
                  aria-pressed={isSelected}
                  aria-label={label(e, index, count)}
                  onClick={() => {
                    clicked.current = !isSelected;
                    select(index);
                  }}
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
          {resizable &&
            (() => {
              const r = drag?.kind === "resize" ? drag.rect : toSvg(selectedEl.bbox, size);
              const h = 9 * px;
              return CORNERS.map((c) => (
                <rect
                  key={c}
                  className={`handle handle-${c}`}
                  x={(c.endsWith("w") ? r.x : r.x + r.width) - h / 2}
                  y={(c.startsWith("n") ? r.y : r.y + r.height) - h / 2}
                  width={h}
                  height={h}
                  rx={2 * px}
                  aria-hidden="true"
                  onPointerDown={(ev) => startResize(ev, selected!, c)}
                />
              ));
            })()}
          {fields.flatMap((f) =>
            f.field.places
              .filter((p) => p.page === drawn)
              .map((p) => (
                <rect key={`f${fieldKey(p)}`} className={`box field${f.name ? "" : " nameless"}`} {...toSvg(p.bbox, size)} aria-hidden="true" />
              )),
          )}
          {mark?.page === drawn &&
            mark.bboxes.map((b, i) => (
              <rect key={`m${i}`} ref={i ? undefined : markRef} className="box marked" {...toSvg(b, size)} aria-hidden="true" />
            ))}
          {drag && (
            <rect className="box drag-preview" {...drag.rect} aria-hidden="true" />
          )}
        </svg>
      )}
      {size && !showOverlays && (
        <p className="visually-hidden">Boxes are hidden. The reading order list still lists every element.</p>
      )}
    </div>
  );
}
