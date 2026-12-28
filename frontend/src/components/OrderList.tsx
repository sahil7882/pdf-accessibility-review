import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  useDndContext,
  type Announcements,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { AlertTriangle, Check, CheckCheck, CheckCircle2, ChevronDown, ChevronUp, GripVertical, Keyboard, Search } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { memo, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { Switch } from "./Switch";
import { scrollHow } from "../motion";
import { languageName } from "../languages";
import { fold, isKind, kindsOf, matches, snippet, textOf } from "../find";
import { notesFor, summary, tagOf, type Note } from "../review";
import { describe, useReview } from "../store";
import { BulkBar } from "./BulkBar";
import { Pager, pageSlice } from "./Pager";
import type { Element } from "../types";

// Sortable ids must not be 0, so element n has id n + 1.
const idOf = (index: number) => index + 1;
const indexOf = (id: string | number) => Number(id) - 1;

const Row = memo(function Row({
  e,
  index,
  last,
  notes,
  selected,
  sortable,
  query,
  picked,
  onPick,
  onSelect,
  onMove,
}: {
  e: Element;
  index: number;
  last: number;
  notes: Note[];
  selected: boolean;
  sortable: boolean;
  /** What the list is searched for (folded), to show the words around it. */
  query: string;
  /** Picked to change with others; undefined when not picking. */
  picked?: boolean;
  onPick: (index: number, on: boolean, range: boolean) => void;
  onSelect: (index: number) => void;
  onMove: (from: number, to: number) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: idOf(index),
    disabled: !sortable,
  });
  const decide = notes.some((n) => n.level === "decide");
  const text = summary(e);
  const found = query ? snippet(textOf(e), query) : null;
  const ref = useRef<HTMLLIElement | null>(null);
  const listed = useRef(false); // a row that has just appeared is put in place without scrolling there
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "nearest", behavior: listed.current ? scrollHow() : "auto" });
    listed.current = true;
  }, [selected]);
  // The <li> stays a list item; the sortable control inside it is named by its visible text, so
  // speech users can say what they see ("click H1 Introduction"). Move buttons sit beside it.
  return (
    <li
      ref={(node) => {
        setNodeRef(node);
        ref.current = node;
      }}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`order-row t-${e.type}${selected ? " selected" : ""}${isDragging ? " dragging" : ""}${picked ? " picked" : ""}`}
    >
      {picked !== undefined && (
        <label className="pick">
          <input
            type="checkbox"
            checked={picked}
            aria-label={`Select ${describe(e, index)} ${text.slice(0, 60)}`}
            // A click also comes from the Space key, and tells whether Shift is held.
            onClick={(event) => onPick(index, event.currentTarget.checked, event.shiftKey)}
            onChange={() => undefined}
          />
        </label>
      )}
      <div
        className="order-handle"
        {...attributes}
        {...listeners}
        aria-disabled={undefined} // it still selects when it can't be moved
        aria-roledescription={sortable ? "sortable element" : undefined}
        aria-current={selected ? "true" : undefined}
        onClick={() => onSelect(index)}
        onKeyDown={(event) => {
          if (event.key === "Enter") onSelect(index);
          listeners?.onKeyDown?.(event);
        }}
      >
        {picked === undefined && <GripVertical className="grip" aria-hidden="true" />}
        <span className="order-num">{index + 1}</span>{" "}
        <span className="tag-badge">{tagOf(e)}</span>{" "}
        {e.lang && (
          <>
            <span className="lang-badge" title={languageName(e.lang)}>
              <span aria-hidden="true">{e.lang}</span>
              <span className="visually-hidden">in {languageName(e.lang)}</span>
            </span>{" "}
          </>
        )}
        <span className="order-main">
          {found ? (
            <span className="order-text found">
              {found.before}
              <mark>{found.match}</mark>
              {found.after}
            </span>
          ) : (
            <span className="order-text">{text.length > 90 ? `${text.slice(0, 90)}…` : text}</span>
          )}
          {notes.length > 0 && (
            <span className={`order-note${decide ? " decide" : ""}`}>
              <AlertTriangle aria-hidden="true" /> {notes[0].message.split(". ")[0]}
              {notes.length > 1 && <span className="muted"> (+{notes.length - 1})</span>}
            </span>
          )}
        </span>{" "}
        {e.confirmed && notes.length === 0 ? (
          <span className="checked-mark" title="Checked">
            <Check aria-hidden="true" />
            <span className="visually-hidden">checked</span>
          </span>
        ) : (
          <span className="checked-mark" /> // the same room, which the move buttons take
        )}
        <span className="page-pill">
          <span className="visually-hidden">page </span>
          <span aria-hidden="true">p</span>
          {e.page}
        </span>
      </div>
      {sortable && (
        <span className="move-buttons">
          <button
            type="button"
            className="icon-button tiny"
            disabled={index === 0}
            aria-label={`Move ${describe(e, index)} up`}
            onClick={() => onMove(index, index - 1)}
          >
            <ChevronUp aria-hidden="true" />
          </button>
          <button
            type="button"
            className="icon-button tiny"
            disabled={index === last}
            aria-label={`Move ${describe(e, index)} down`}
            onClick={() => onMove(index, index + 1)}
          >
            <ChevronDown aria-hidden="true" />
          </button>
        </span>
      )}
    </li>
  );
});

/** Which keys work while an element is moved with the keyboard. From the drag itself, so it can't outlast it. */
function MovingBanner() {
  const { active, activatorEvent } = useDndContext();
  if (!active || !(activatorEvent instanceof KeyboardEvent)) return null;
  return (
    <p className="moving-banner">
      Moving #{indexOf(active.id) + 1}: arrow keys to move, Space to drop, Esc to cancel
    </p>
  );
}

type Scope = "page" | "all" | "issues";
// Rows per list page. Each row is a sortable item with several controls; a 700-page book has
// over 10,000 elements, so the list is paged, and the list page follows the selection.
const PAGE_SIZE = 100;
// Above this, the list starts scoped to the page on screen.
const PAGE_SCOPE_FROM = 300;

/** The authoritative reading order: drag, Space then arrow keys then Space, or the move buttons. */
export function OrderList({
  page,
  pdf,
  onSelect,
}: {
  page: number;
  pdf?: PDFDocumentProxy;
  onSelect: (index: number) => void;
}) {
  const elements = useReview((s) => s.reviewed?.elements ?? []);
  const selected = useReview((s) => s.selected);
  const move = useReview((s) => s.move);
  const setChecked = useReview((s) => s.setChecked);
  const [scope, setScope] = useState<Scope>(() =>
    useReview.getState().reviewed!.elements.length > PAGE_SCOPE_FROM ? "page" : "all",
  );
  const [listPage, setListPage] = useState(0);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const query = fold(useDeferredValue(search)).trim();
  const finding = query !== "" || kind !== "";
  const narrowed = useRef(false); // finding moved the list from the Page view to All
  const [legend, setLegend] = useState(false);
  const [picking, setPicking] = useState(false);
  const picked = useReview((s) => s.picked);
  const setPicked = useReview((s) => s.setPicked);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const notes = useMemo(() => notesFor(elements), [elements]);
  const kinds = useMemo(() => kindsOf(elements), [elements]);
  const found = useMemo(() => {
    const rows: { e: Element; index: number }[] = [];
    elements.forEach((e, index) => {
      if (isKind(e, kind) && (!query || matches(e, query))) rows.push({ e, index });
    });
    return rows;
  }, [elements, kind, query]);
  const issues = useMemo(() => found.filter((r) => notes[r.index].length > 0).length, [found, notes]);
  const onPage = useMemo(() => found.filter((r) => r.e.page === page).length, [found, page]);
  const checked = useMemo(() => elements.reduce((n, e) => n + Number(Boolean(e.confirmed)), 0), [elements]);
  const uncheckedOnPage = useMemo(
    () => elements.flatMap((e, i) => (e.page === page && !e.confirmed ? [i] : [])),
    [elements, page],
  );
  const shown = useMemo(
    () => found.filter((r) => scope === "all" || (scope === "page" ? r.e.page === page : notes[r.index].length > 0)),
    [found, notes, scope, page],
  );
  // Show the list page that holds the selection whenever the selection changes.
  const position = selected === null ? -1 : shown.findIndex((r) => r.index === selected);
  useEffect(() => {
    if (position >= 0) setListPage(Math.floor(position / PAGE_SIZE));
  }, [position]);
  const pageKey = scope === "page" ? page : 0; // turning the PDF page only matters in the Page view
  useEffect(() => setListPage(position >= 0 ? Math.floor(position / PAGE_SIZE) : 0), [scope, pageKey, query, kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const { start, end } = pageSlice(shown.length, PAGE_SIZE, listPage);
  const visible = shown.slice(start, end);
  const pager = (
    <Pager label="Reading order list pages" total={shown.length} size={PAGE_SIZE} index={listPage} onChange={setListPage} compact />
  );
  const ids = useMemo(() => visible.map((r) => idOf(r.index)), [visible]);
  // The rows between two matches are hidden, so a move would land somewhere unseen.
  const sortable = scope !== "issues" && !finding && !picking;

  const rows = useRef(shown);
  rows.current = shown;
  const anchor = useRef<number | null>(null); // where a Shift+click range starts
  const pick = useCallback((index: number, on: boolean, range: boolean) => {
    const next = new Set(useReview.getState().picked);
    const order = rows.current.map((r) => r.index);
    const from = range && anchor.current !== null ? order.indexOf(anchor.current) : -1;
    const to = order.indexOf(index);
    const group = from < 0 ? [index] : order.slice(Math.min(from, to), Math.max(from, to) + 1);
    for (const i of group) {
      if (on) next.add(i);
      else next.delete(i);
    }
    anchor.current = index;
    useReview.getState().setPicked(next);
  }, []);
  function stopPicking() {
    setPicking(false);
    setPicked([]);
    anchor.current = null;
    document.getElementById("pick-several")?.focus();
  }
  // Leaving the review forgets the picks with the list that shows them.
  useEffect(() => () => useReview.getState().setPicked([]), []);

  // Look in the whole document, not only the page on screen, and go back to the page afterwards.
  function find(nextSearch: string, nextKind: string) {
    const on = nextSearch.trim() !== "" || nextKind !== "";
    if (on && !finding && scope === "page") {
      narrowed.current = true;
      setScope("all");
    } else if (!on) {
      if (narrowed.current && scope === "all") setScope("page");
      narrowed.current = false;
    }
    setSearch(nextSearch);
    setKind(nextKind);
  }

  /** Select the next (or previous) match after the selection, going round at the end. */
  function step(back: boolean) {
    // From what is typed now: the list on screen may still be a key press behind.
    const typed = fold(search).trim();
    const hits = elements.flatMap((e, i) =>
      isKind(e, kind) &&
      (!typed || matches(e, typed)) &&
      (scope === "all" || (scope === "page" ? e.page === page : notes[i].length > 0))
        ? [i]
        : [],
    );
    if (!hits.length) return;
    const from = selected ?? -1;
    onSelect(back ? (hits.findLast((i) => i < from) ?? hits[hits.length - 1]) : (hits.find((i) => i > from) ?? hits[0]));
  }

  const name = (id: string | number) => {
    const i = indexOf(id);
    return elements[i] ? describe(elements[i], i) : "element";
  };
  const announcements: Announcements = {
    onDragStart: ({ active }) => `Picked up ${name(active.id)}.`,
    onDragOver: ({ active, over }) =>
      over ? `${name(active.id)} is now at position ${indexOf(over.id) + 1}.` : undefined,
    onDragEnd: ({ active, over }) =>
      over
        ? `${name(active.id)} dropped at position ${indexOf(over.id) + 1}.`
        : `${name(active.id)} dropped.`,
    onDragCancel: ({ active }) => `Moving ${name(active.id)} cancelled; it is back in place.`,
  };

  function onDragEnd({ active, over }: DragEndEvent) {
    if (over && active.id !== over.id) move(indexOf(active.id), indexOf(over.id));
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragEnd={onDragEnd}
      accessibility={{
        announcements,
        screenReaderInstructions: {
          draggable:
            "To pick up an element, press Space. Use the arrow keys to move it, Space to drop it, Escape to cancel.",
        },
      }}
    >
    <section className={`pane-section order-panel${picking ? " picking" : ""}`} aria-labelledby="order-heading">
      <div className="pane-head">
        <div className="pane-title-row">
          <h2 id="order-heading" className="section-title">
            Reading order <span className="count-pill">{elements.length}</span>
          </h2>
          <button
            type="button"
            className={`icon-button${legend ? " active" : ""}`}
            aria-expanded={legend}
            aria-controls="order-legend"
            aria-label="Keyboard help"
            onClick={() => setLegend(!legend)}
          >
            <Keyboard aria-hidden="true" />
          </button>
        </div>
        <div className="find-row" role="search" aria-label="Reading order">
          <span className="find-field">
            <Search aria-hidden="true" />
            <input
              type="search"
              className="input-pill"
              aria-label="Search text in the reading order"
              aria-describedby="find-help"
              placeholder="Search text"
              value={search}
              onChange={(event) => find(event.target.value, kind)}
              onKeyDown={(event) => {
                if (event.key === "Enter") step(event.shiftKey);
                else if (event.key === "Escape" && search) {
                  event.preventDefault();
                  find("", kind);
                }
              }}
            />
            <span id="find-help" className="visually-hidden">
              Enter goes to the next match, Shift+Enter to the one before, Escape clears.
            </span>
          </span>
          <select
            className="input-pill"
            aria-label="Type of element"
            value={kind}
            onChange={(event) => find(search, event.target.value)}
          >
            <option value="">All types</option>
            {kind && !kinds.some((k) => k.value === kind) && <option value={kind}>{kind} (0)</option>}
            {kinds.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label} ({k.count})
              </option>
            ))}
          </select>
        </div>
        <p className="find-status" role="status">
          {finding && (
            <>
              {position >= 0 ? `${position + 1} of ${shown.length}` : shown.length} found
            </>
          )}
        </p>
        <Switch className="segmented full three" aria-label="Show elements">
          <button type="button" aria-pressed={scope === "page"} onClick={() => setScope("page")}>
            Page {page} <span className="count">{onPage}</span>
          </button>
          <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")}>
            All <span className="count">{found.length}</span>
          </button>
          <button type="button" aria-pressed={scope === "issues"} onClick={() => setScope("issues")}>
            Needs review <span className={`count ${issues ? "bad" : "good"}`}>{issues}</span>
          </button>
        </Switch>
        <p id="order-legend" className="legend" hidden={!legend}>
          <kbd>Space</kbd> pick up / drop · <kbd>↑</kbd>
          <kbd>↓</kbd> move · <kbd>Esc</kbd> cancel · <kbd>Enter</kbd> select. The order here is the
          order a screen reader reads.
        </p>
        <div className="checked-progress">
          <span className="mono-small">
            Checked <strong>{checked}</strong> / {elements.length}
          </span>
          <meter min={0} max={elements.length || 1} value={checked} aria-label="Elements checked" />
          <button
            id="pick-several"
            type="button"
            className={`btn btn-sm ${picking ? "btn-dark" : "btn-light"}`}
            aria-pressed={picking}
            onClick={() => (picking ? stopPicking() : setPicking(true))}
          >
            Select several
          </button>
          <MovingBanner />
        </div>
        {scope === "page" && !finding && !picking && uncheckedOnPage.length > 0 && (
          <button
            type="button"
            className="btn btn-light btn-sm"
            onClick={() =>
              setChecked(
                uncheckedOnPage,
                true,
                `page ${page}: ${uncheckedOnPage.length} element${uncheckedOnPage.length === 1 ? "" : "s"} checked`,
              )
            }
          >
            <CheckCheck aria-hidden="true" /> Check all {uncheckedOnPage.length} on page {page}
          </button>
        )}
        {!sortable && !(picking && picked.size > 0) && (
          <p className="hint small">
            {picking
              ? "Tick elements to change them together. Shift+click ticks everything in between."
              : finding
              ? "To reorder, clear the search and show all types."
              : "Reordering is available in the Page and All views."}
          </p>
        )}
      </div>
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          {shown.length === 0 ? (
            finding ? (
              <div className="empty-pane">
                <p className="strong">Nothing found{scope === "all" ? "" : " in this view"}</p>
                <button type="button" className="btn btn-light btn-sm" onClick={() => find("", "")}>
                  Show everything again
                </button>
              </div>
            ) : scope === "issues" ? (
              <div className="empty-pane">
                <CheckCircle2 size={24} aria-hidden="true" />
                <p className="strong">Nothing needs review</p>
                <p className="hint">Every figure has alt text, tables have headers and heading levels follow on.</p>
              </div>
            ) : (
              <div className="empty-pane">
                <p className="strong">No elements on this page</p>
                <p className="hint">Everything here is page decoration, or the page has no text.</p>
              </div>
            )
          ) : (
            <>
            {pager}
            <ol className="order-list" aria-label="Reading order elements" start={visible[0].index + 1}>
              {visible.map(({ e, index }) => (
                <Row
                  key={idOf(index)}
                  e={e}
                  index={index}
                  last={elements.length - 1}
                  notes={notes[index]}
                  selected={index === selected}
                  sortable={sortable}
                  query={query}
                  picked={picking ? picked.has(index) : undefined}
                  onPick={pick}
                  onSelect={onSelect}
                  onMove={move}
                />
              ))}
            </ol>
            {pager}
            </>
          )}
        </SortableContext>
      {picking && <BulkBar shown={shown.map((r) => r.index)} pdf={pdf} onDone={stopPicking} />}
    </section>
    </DndContext>
  );
}
