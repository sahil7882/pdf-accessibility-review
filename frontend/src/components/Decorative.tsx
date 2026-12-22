import { ImageOff, Undo2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { boxText } from "../pageText";
import { isDecorative } from "../review";
import { useReview } from "../store";
import { toast } from "../toasts";
import { CollapsibleCard } from "./CollapsibleCard";
import { Pager, pageSlice } from "./Pager";

/** For a figure that conveys nothing: screen readers skip it, and the export counts it as the
 * reviewer's decision. Text printed inside it would be skipped too, so say what that text is. */
export function MarkDecorative({ index, pdf }: { index: number; pdf: PDFDocumentProxy | null | undefined }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const mark = useReview((s) => s.markDecorative);
  const [inside, setInside] = useState("");
  useEffect(() => {
    let live = true;
    setInside("");
    if (pdf) void boxText(pdf, e.page, e.bbox).then((t) => live && setInside(t), () => undefined);
    return () => {
      live = false;
    };
  }, [pdf, e.page, e.bbox]);
  return (
    <div className="remove-row">
      <button
        type="button"
        className="btn btn-light btn-sm"
        aria-describedby="decorative-hint"
        onClick={() => {
          mark(index, inside);
          toast("Marked as decorative: screen readers skip it.", "info");
        }}
      >
        <ImageOff size={14} aria-hidden="true" /> Mark as decorative
      </button>
      <div id="decorative-hint">
        <p className="hint small">
          For an image that tells the reader nothing, such as a border or a background. Screen readers skip it.
        </p>
        {inside && (
          <p className="notice small">
            It contains text that would be skipped too: “{inside.length > 120 ? `${inside.slice(0, 120)}…` : inside}”
          </p>
        )}
      </div>
    </div>
  );
}

const PER_PAGE = 20;

/** The images marked as decorative, so the decision can be seen and taken back later. */
export function DecorativeCard({ onShowPage }: { onShowPage: (page: number) => void }) {
  const artifacts = useReview((s) => s.reviewed?.artifacts);
  const restore = useReview((s) => s.restoreFigure);
  const [listPage, setListPage] = useState(0);
  const images = useMemo(
    () => (artifacts ?? []).flatMap((a, index) => (isDecorative(a) ? [{ a, index }] : [])).sort((x, y) => x.a.page - y.a.page),
    [artifacts],
  );
  if (!images.length) return null;
  const { start, end } = pageSlice(images.length, PER_PAGE, listPage);
  return (
    <CollapsibleCard
      id="decorative"
      title={
        <>
          Decorative images <span className="count-pill">{images.length}</span>
        </>
      }
    >
      <p className="hint small">Screen readers skip these. Bring one back if it tells the reader something.</p>
      <ul className="furniture-list">
        {images.slice(start, end).map(({ a, index }, i) => {
          const name = `image ${start + i + 1}, page ${a.page}`;
          return (
            <li key={index} className="furniture-item">
              <div className="furniture-text">
                <p>
                  Image {start + i + 1} · page {a.page}
                </p>
                {a.text && <span className="mono-small">Text inside, also skipped: {a.text.slice(0, 120)}</span>}
              </div>
              <div className="btn-row">
                <button type="button" className="btn btn-light btn-sm" onClick={() => onShowPage(a.page)}>
                  Show page<span className="visually-hidden"> of {name}</span>
                </button>
                <button
                  type="button"
                  className="btn btn-light btn-sm"
                  onClick={() => {
                    restore(index);
                    toast(`A figure again (page ${a.page}). ${a.alt ? "Check its alt text." : "It needs alt text."}`);
                  }}
                >
                  <Undo2 size={13} aria-hidden="true" /> Not decorative<span className="visually-hidden">({name})</span>
                </button>
              </div>
            </li>
          );
        })}
      </ul>
      <Pager label="Decorative image list pages" total={images.length} size={PER_PAGE} index={listPage} onChange={setListPage} compact />
    </CollapsibleCard>
  );
}
