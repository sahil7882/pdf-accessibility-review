import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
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
import { AlertTriangle, Check, CheckCheck, CheckCircle2, ChevronDown, ChevronUp, GripVertical, Keyboard } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { notesFor, summary, tagOf, type Note } from "../review";
import { describe, useReview } from "../store";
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
  onSelect,
  onMove,
}: {
  e: Element;
  index: number;
  last: number;
  notes: Note[];
  selected: boolean;
  sortable: boolean;
  onSelect: (index: number) => void;
  onMove: (from: number, to: number) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: idOf(index),
    disabled: !sortable,
  });
  const decide = notes.some((n) => n.level === "decide");
  const text = summary(e);
  const ref = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "nearest" });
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
      className={`order-row t-${e.type}${selected ? " selected" : ""}${isDragging ? " dragging" : ""}`}
    >
      <div
        className="order-handle"
        {...attributes}
        {...listeners}
        aria-roledescription={sortable ? "sortable element" : undefined}
        aria-current={selected ? "true" : undefined}
        onClick={() => onSelect(index)}
        onKeyDown={(event) => {
          if (event.key === "Enter") onSelect(index);
          listeners?.onKeyDown?.(event);
        }}
      >
        <GripVertical size={14} className="grip" aria-hidden="true" />
        <span className="order-num">{index + 1}</span>{" "}
        <span className="tag-badge">{tagOf(e)}</span>{" "}
        <span className="order-main">
          <span className="order-text">{text.length > 90 ? `${text.slice(0, 90)}…` : text}</span>
          {notes.length > 0 && (
            <span className={`order-note${decide ? " decide" : ""}`}>
              <AlertTriangle size={11} aria-hidden="true" /> {notes[0].message.split(". ")[0]}
              {notes.length > 1 && <span className="muted"> (+{notes.length - 1})</span>}
            </span>
          )}
        </span>{" "}
        {e.confirmed && notes.length === 0 && (
          <span className="checked-mark" title="Checked">
            <Check size={13} aria-hidden="true" />
            <span className="visually-hidden">checked</span>
          </span>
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
            <ChevronUp size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="icon-button tiny"
            disabled={index === last}
            aria-label={`Move ${describe(e, index)} down`}
            onClick={() => onMove(index, index + 1)}
          >
            <ChevronDown size={14} aria-hidden="true" />
          </button>
        </span>
      )}
    </li>
  );
});

type Scope = "page" | "all" | "issues";
// Rows per list page. Each row is a sortable item with several controls; a 700-page book has
// over 10,000 elements, so the list is paged, and the list page follows the selection.
const PAGE_SIZE = 100;
// Above this, the list starts scoped to the page on screen.
const PAGE_SCOPE_FROM = 300;

/** The authoritative reading order: drag, Space then arrow keys then Space, or the move buttons. */
export function OrderList({ page }: { page: number }) {
  const elements = useReview((s) => s.reviewed?.elements ?? []);
  const selected = useReview((s) => s.selected);
  const select = useReview((s) => s.select);
  const move = useReview((s) => s.move);
  const setChecked = useReview((s) => s.setChecked);
  const [scope, setScope] = useState<Scope>(() =>
    useReview.getState().reviewed!.elements.length > PAGE_SCOPE_FROM ? "page" : "all",
  );
  const [listPage, setListPage] = useState(0);
  const [legend, setLegend] = useState(false);
  const [moving, setMoving] = useState<number | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const notes = useMemo(() => notesFor(elements), [elements]);
  const issues = useMemo(() => notes.filter((n) => n.length > 0).length, [notes]);
  const onPage = useMemo(() => elements.reduce((n, e) => n + Number(e.page === page), 0), [elements, page]);
  const checked = useMemo(() => elements.reduce((n, e) => n + Number(Boolean(e.confirmed)), 0), [elements]);
  const uncheckedOnPage = useMemo(
    () => elements.flatMap((e, i) => (e.page === page && !e.confirmed ? [i] : [])),
    [elements, page],
  );
  const shown = useMemo(() => {
    const rows: { e: Element; index: number }[] = [];
    elements.forEach((e, index) => {
      if (scope === "all" || (scope === "page" ? e.page === page : notes[index].length > 0)) rows.push({ e, index });
    });
    return rows;
  }, [elements, notes, scope, page]);
  // Show the list page that holds the selection whenever the selection changes.
  const position = selected === null ? -1 : shown.findIndex((r) => r.index === selected);
  useEffect(() => {
    if (position >= 0) setListPage(Math.floor(position / PAGE_SIZE));
  }, [position]);
  const pageKey = scope === "page" ? page : 0; // turning the PDF page only matters in the Page view
  useEffect(() => setListPage(position >= 0 ? Math.floor(position / PAGE_SIZE) : 0), [scope, pageKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const { start, end } = pageSlice(shown.length, PAGE_SIZE, listPage);
  const visible = shown.slice(start, end);
  const pager = (
    <Pager label="Reading order list pages" total={shown.length} size={PAGE_SIZE} index={listPage} onChange={setListPage} compact />
  );
  const ids = useMemo(() => visible.map((r) => idOf(r.index)), [visible]);
  const sortable = scope !== "issues";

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
    setMoving(null);
    if (over && active.id !== over.id) move(indexOf(active.id), indexOf(over.id));
  }

  return (
    <section className="pane-section order-panel" aria-labelledby="order-heading">
      <div className="pane-head">
        <div className="pane-title-row">
          <h2 id="order-heading" className="mono-title">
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
            <Keyboard size={14} aria-hidden="true" />
          </button>
        </div>
        <div className="segmented full three" role="group" aria-label="Show elements">
          <button type="button" aria-pressed={scope === "page"} onClick={() => setScope("page")}>
            Page {page} <span className="count">{onPage}</span>
          </button>
          <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")}>
            All <span className="count">{elements.length}</span>
          </button>
          <button type="button" aria-pressed={scope === "issues"} onClick={() => setScope("issues")}>
            Needs review <span className={`count ${issues ? "bad" : "good"}`}>{issues}</span>
          </button>
        </div>
        <p id="order-legend" className="legend" hidden={!legend}>
          <kbd>Space</kbd> pick up / drop · <kbd>↑</kbd>
          <kbd>↓</kbd> move · <kbd>Esc</kbd> cancel · <kbd>Enter</kbd> select. The order here is the
          order a screen reader reads.
        </p>
        {moving !== null && (
          <p className="moving-banner">
            Moving #{moving + 1} — arrow keys to move, Space to drop, Esc to cancel
          </p>
        )}
        <div className="checked-progress">
          <span className="mono-small">
            Checked <strong>{checked}</strong> / {elements.length}
          </span>
          <meter min={0} max={elements.length || 1} value={checked} aria-label="Elements checked" />
        </div>
        {scope === "page" && uncheckedOnPage.length > 0 && (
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
            <CheckCheck size={14} aria-hidden="true" /> Check all {uncheckedOnPage.length} on page {page}
          </button>
        )}
        {!sortable && <p className="hint small">Reordering is available in the Page and All views.</p>}
      </div>
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragStart={({ active }) => setMoving(indexOf(active.id))}
        onDragEnd={onDragEnd}
        onDragCancel={() => setMoving(null)}
        accessibility={{
          announcements,
          screenReaderInstructions: {
            draggable:
              "To pick up an element, press Space. Use the arrow keys to move it, Space to drop it, Escape to cancel.",
          },
        }}
      >
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          {shown.length === 0 ? (
            scope === "issues" ? (
              <div className="empty-pane">
                <CheckCircle2 size={28} aria-hidden="true" />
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
                  onSelect={select}
                  onMove={move}
                />
              ))}
            </ol>
            {pager}
            </>
          )}
        </SortableContext>
      </DndContext>
    </section>
  );
}
