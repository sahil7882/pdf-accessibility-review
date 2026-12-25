// The top of a document's first page on its card, so that a file is recognised by sight.

import { FileText } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { drawFirstPage } from "../pdf";

const WIDTH = 208;
const HEIGHT = 144;

// Drawn once per document while the app is open; the oldest go first.
const drawn = new Map<string, HTMLCanvasElement>();
const KEEP = 60;

// One at a time, because each one reads a PDF. A card that has gone by its turn is skipped.
let queue: Promise<unknown> = Promise.resolve();

function proofOf(id: string, wanted: () => boolean): Promise<HTMLCanvasElement | null> {
  const turn = queue.then(async () => {
    const known = drawn.get(id);
    if (known || !wanted()) return known ?? null;
    const canvas = await drawFirstPage(api.originalUrl(id), WIDTH, HEIGHT);
    drawn.set(id, canvas);
    if (drawn.size > KEEP) drawn.delete(drawn.keys().next().value!);
    return canvas;
  });
  queue = turn.catch(() => undefined);
  return turn;
}

/** Decorative: the name next to it says which document it is. A PDF that can't be drawn keeps the icon. */
export function PageProof({ id }: { id: string }) {
  const frame = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    let here = true;
    let page: HTMLCanvasElement | null = null;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        observer.disconnect();
        proofOf(id, () => here)
          .then((canvas) => {
            if (!here || !canvas) return;
            page = canvas;
            el.append(canvas);
            setShown(true);
          })
          .catch(() => undefined);
      },
      { rootMargin: "200px" },
    );
    observer.observe(el);
    return () => {
      here = false;
      observer.disconnect();
      page?.remove();
    };
  }, [id]);

  return (
    <div className="proof" aria-hidden="true">
      <div ref={frame} className={`proof-page${shown ? " drawn" : ""}`} style={{ width: WIDTH, height: HEIGHT }}>
        {!shown && <FileText />}
      </div>
    </div>
  );
}
