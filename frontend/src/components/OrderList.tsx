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
import { memo, useMemo } from "react";
import { describe, useReview } from "../store";
import type { Element } from "../types";

// Sortable ids must not be 0, so element n has id n + 1.
const idOf = (index: number) => index + 1;
const indexOf = (id: string | number) => Number(id) - 1;

const Row = memo(function Row({
  e,
  index,
  selected,
  onSelect,
}: {
  e: Element;
  index: number;
  selected: boolean;
  onSelect: (index: number) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: idOf(index),
  });
  const flags = e.review?.length ?? 0;
  const decide = e.review?.some((f) => f.level === "decide");
  const text = e.text || e.alt || (e.type === "Figure" ? "(no alt text)" : "");
  // The <li> stays a list item; the sortable control inside it is named by its visible text, so
  // speech users can say what they see ("click H1 Introduction").
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`order-row${selected ? " selected" : ""}${isDragging ? " dragging" : ""}`}
    >
      <div
        className="order-handle"
        {...attributes}
        {...listeners}
        aria-roledescription="sortable element"
        aria-current={selected ? "true" : undefined}
        onClick={() => onSelect(index)}
        onKeyDown={(event) => {
          if (event.key === "Enter") onSelect(index);
          listeners?.onKeyDown?.(event);
        }}
      >
        <span className="order-num">{index + 1}</span>{" "}
        <span className={`type-tag type-${e.type}`}>
          {e.type === "H" ? `H${e.level ?? 1}` : e.type}
        </span>{" "}
        <span className="order-text">{text.length > 80 ? `${text.slice(0, 80)}…` : text}</span>{" "}
        {flags > 0 && (
          <span className={`flag-badge${decide ? " decide" : ""}`}>
            {decide ? "decide" : "check"}
            <span className="visually-hidden">
              {" "}
              ({flags} review note{flags > 1 ? "s" : ""})
            </span>
          </span>
        )}{" "}
        <span className="order-page">
          <span className="visually-hidden">page </span>
          <span aria-hidden="true">p</span>
          {e.page}
        </span>
      </div>
    </li>
  );
});

/** The authoritative reading order: drag, or Space then arrow keys then Space, to reorder. */
export function OrderList() {
  const elements = useReview((s) => s.reviewed?.elements ?? []);
  const selected = useReview((s) => s.selected);
  const select = useReview((s) => s.select);
  const move = useReview((s) => s.move);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const ids = useMemo(() => elements.map((_, i) => idOf(i)), [elements]);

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
    <section className="order-panel" aria-labelledby="order-heading">
      <h2 id="order-heading">Reading order</h2>
      <p className="hint" id="order-hint">
        The order a screen reader reads. To move an element: Space to pick it up, arrow keys to move,
        Space to drop, Escape to cancel. Enter selects it.
      </p>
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
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ol className="order-list" aria-describedby="order-hint">
            {elements.map((e, i) => (
              <Row key={idOf(i)} e={e} index={i} selected={i === selected} onSelect={select} />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
    </section>
  );
}
