import { ArrowRight, Check, CheckCheck, ScanText } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { useEffect, useMemo, useRef, useState } from "react";
import { differing, isDoubtful, isOpen, linesOn, nextOpenPage } from "../scans";
import { useReview } from "../store";
import type { RecognisedLine } from "../types";

type Show = "all" | "open" | "doubt";
/** Points of the page left and right of a line that its picture shows too. */
const AROUND = 5;
const WRAP = 66; // characters that surely fit in one row of the field
const SCALE = 2.4; // pixels a point in the page's picture

/** The page as a picture, to cut the lines out of. */
function usePageImage(pdf: PDFDocumentProxy, page: number): HTMLCanvasElement | null {
  const [image, setImage] = useState<{ page: number; canvas: HTMLCanvasElement } | null>(null);
  useEffect(() => {
    let live = true;
    let stop: (() => void) | undefined;
    void (async () => {
      const proxy = await pdf.getPage(page);
      if (!live) return;
      const viewport = proxy.getViewport({ scale: SCALE });
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      const task = proxy.render({ canvas, viewport });
      stop = () => task.cancel();
      await task.promise;
      if (live) setImage({ page, canvas });
    })().catch(() => undefined); // cancelled, or the page can't be drawn: the text can still be edited
    return () => {
      live = false;
      stop?.();
    };
  }, [pdf, page]);
  return image?.page === page ? image.canvas : null;
}

function LinePicture({ line, image, n }: { line: RecognisedLine; image: HTMLCanvasElement | null; n: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [x0, y0, x1, y1] = line.bbox;
  const width = Math.max(1, Math.round((x1 - x0 + 2 * AROUND) * SCALE));
  const height = Math.max(1, Math.round((y1 - y0) * SCALE));
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context || !image) return;
    context.fillStyle = "#fff";
    context.fillRect(0, 0, width, height);
    context.drawImage(image, -(x0 - AROUND) * SCALE, -(image.height - y1 * SCALE));
  }, [image, x0, y1, width, height]);
  return <canvas ref={canvas} width={width} height={height} className="line-picture" role="img" aria-label={`Line ${n} in the scan`} />;
}

function LineRow(props: {
  at: number;
  n: number;
  image: HTMLCanvasElement | null;
  onNext: () => void;
}) {
  const { at, n, image, onNext } = props;
  const line = useReview((s) => s.reviewed!.recognised![at]);
  const lang = useReview((s) => s.reviewed!.lang);
  const { setLine } = useReview.getState();
  const [draft, setDraft] = useState(line.text);
  useEffect(() => setDraft(line.text), [line.text]);
  const id = `line-${at}`;
  const other = line.other && line.other !== line.text ? line.other : null;
  return (
    <li className={`scan-line${line.checked ? " done" : isDoubtful(line) ? " doubt" : ""}`}>
      <LinePicture line={line} image={image} n={n} />
      <div className="scan-field">
        <label htmlFor={id} className="visually-hidden">
          Text of line {n}
        </label>
        {/* As many rows as the text needs: a line that is cut off can't be compared. */}
        <textarea
          id={id}
          rows={Math.max(1, Math.ceil(draft.length / WRAP))}
          lang={lang}
          value={draft}
          maxLength={2000}
          spellCheck
          autoComplete="off"
          aria-describedby={`${id}-more`}
          onChange={(ev) => setDraft(ev.target.value)}
          onBlur={() => {
            // The line as it is now: Enter has marked it right before the field is left.
            const now = useReview.getState().reviewed?.recognised?.[at];
            if (now && draft !== now.text) setLine(at, draft, Boolean(now.checked));
          }}
          onKeyDown={(ev) => {
            if (ev.key !== "Enter" || ev.nativeEvent.isComposing) return;
            ev.preventDefault();
            setLine(at, draft, true);
            onNext();
          }}
        />
        <button
          type="button"
          className={`btn btn-sm ${line.checked ? "btn-ok" : "btn-light"}`}
          aria-pressed={Boolean(line.checked)}
          aria-label={`Line ${n} is right`}
          onClick={() => setLine(at, draft, !line.checked)}
        >
          <Check aria-hidden="true" /> Right
        </button>
      </div>
      <div id={`${id}-more`} className="scan-more small">
        {other && !line.checked && (
          <p className="scan-other">
            <span>Read a second time as:</span>{" "}
            <span lang={lang}>
              {differing(other, line.text).map(({ word, differs }, i) => (
                <span key={i}>
                  {i > 0 && " "}
                  {differs ? <mark>{word}</mark> : word}
                </span>
              ))}
            </span>
          </p>
        )}
        {!line.text && <p>Empty: nothing is read here.</p>}
      </div>
      {other && !line.checked && (
        <button type="button" className="link-button small" aria-label={`Use this for line ${n}`} onClick={() => setLine(at, other, false)}>
          Use this
        </button>
      )}
    </li>
  );
}

/** The text a model read on a scanned page, line by line under its picture, to correct and confirm. */
export function ScanView({ pdf, page, onPage }: { pdf: PDFDocumentProxy; page: number; onPage: (page: number) => void }) {
  const lines = useReview((s) => s.reviewed?.recognised);
  const [show, setShow] = useState<Show>("all");
  const image = usePageImage(pdf, page);
  const next = useRef<HTMLButtonElement>(null);
  const top = useRef<HTMLDivElement>(null);
  const here = useMemo(() => linesOn(lines, page), [lines, page]);
  const count = {
    all: here.length,
    open: here.filter((i) => isOpen(lines![i])).length,
    doubt: here.filter((i) => isDoubtful(lines![i])).length,
  };
  // What is shown is decided when the filter or the page changes: a line marked as right stays, so
  // the keyboard is not left on a row that is gone.
  const shown = useMemo(() => {
    const all = useReview.getState().reviewed?.recognised ?? [];
    return linesOn(all, page).filter((i) => show === "all" || (show === "open" ? isOpen(all[i]) : isDoubtful(all[i])));
  }, [page, show]);
  useEffect(() => {
    // Only the pane: scrollIntoView would also move the panes around it.
    top.current?.closest(".canvas-scroll")?.scrollTo({ top: 0 });
  }, [page]);

  const unused = (lines ?? []).filter((l) => l.page === page && l.left_out).length;
  const more = nextOpenPage(lines, page);
  const goOn = more !== null && (
    <button ref={next} type="button" className="btn btn-dark btn-sm" onClick={() => onPage(more)}>
      Go to page {more} <ArrowRight aria-hidden="true" />
    </button>
  );
  if (!here.length)
    return (
      <div className="read-view" ref={top}>
        <p className="strong">{unused ? "Nothing on this page could be read as text." : "This page is not a scan: its text is its own."}</p>
        <div>{goOn}</div>
      </div>
    );
  const focus = (k: number) => {
    const at = shown[k + 1];
    const field = at === undefined ? (next.current ?? document.getElementById("scan-status")) : document.getElementById(`line-${at}`);
    field?.focus();
  };
  return (
    <div className="read-view" ref={top}>
      <p className="hint small">
        A model read this page, and it is just as sure of its mistakes. Compare each line with its picture and correct
        it. Enter means it is right, and goes to the next line. Often a space is missing between two words.
      </p>
      <div className="scan-bar">
        <div className="filter-pills" role="group" aria-label="Show lines">
          {(
            [
              ["all", "All"],
              ["open", "Not compared"],
              ["doubt", "Look closely"],
            ] as const
          ).map(([key, name]) => (
            <button key={key} type="button" className="pill-button" aria-pressed={show === key} onClick={() => setShow(key)}>
              {name} <span className="count">{count[key]}</span>
            </button>
          ))}
        </div>
        <p id="scan-status" tabIndex={-1} role="status" className="small strong">
          {count.open ? `${count.all - count.open} of ${count.all} compared` : "Every line on this page is compared"}
        </p>
      </div>
      {show === "doubt" && (
        <p className="hint small">Read differently the second time. Mistakes are often here, but not only here.</p>
      )}
      {shown.length === 0 && <p>No such lines on this page.</p>}
      <ol className="scan-list" aria-label={`Lines read on page ${page}`}>
        {shown.map((at, k) => (
          <LineRow key={at} at={at} n={here.indexOf(at) + 1} image={image} onNext={() => focus(k)} />
        ))}
      </ol>
      {unused > 0 && (
        <p className="hint small">
          {unused} other mark{unused === 1 ? " was" : "s were"} hardly text and {unused === 1 ? "is" : "are"} not used.
        </p>
      )}
      <div className="button-row">
        {count.open > 0 && (
          <button
            type="button"
            className="btn btn-light btn-sm"
            onClick={() => {
              useReview.getState().checkLines(here);
              document.getElementById("scan-status")?.focus();
            }}
          >
            <CheckCheck aria-hidden="true" /> I compared them all: the page is right
          </button>
        )}
        {goOn}
      </div>
    </div>
  );
}

/** Opens the lines of a scanned page. Nothing for a page with its own text. */
export function CompareButton({ page, onOpen }: { page: number; onOpen: () => void }) {
  const lines = useReview((s) => s.reviewed?.recognised);
  const here = linesOn(lines, page);
  if (!here.length) return null;
  const open = here.filter((i) => isOpen(lines![i])).length;
  return (
    <button type="button" className={`btn btn-sm ${open ? "btn-dark" : "btn-light"}`} title="This page is a scan: compare the text that was read" onClick={onOpen}>
      <ScanText aria-hidden="true" /> <span className="fold-word">Scanned text</span>
      {open > 0 && <span className="count">{open}</span>}
    </button>
  );
}
