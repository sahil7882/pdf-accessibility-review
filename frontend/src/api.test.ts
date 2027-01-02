import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, WATCH_AGAIN } from "./api";
import { addReads } from "./components/FormulaBulkPanel";
import type { DocumentInfo, FormulaRead } from "./types";

class Stream {
  static all: Stream[] = [];
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor() {
    Stream.all.push(this);
  }
  close() {
    this.closed = true;
  }
  say(doc: Partial<DocumentInfo>) {
    this.onmessage!({ data: JSON.stringify(doc) });
  }
}

describe("following a document", () => {
  const seen: string[] = [];
  let stop: () => void;
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("EventSource", Stream);
    Stream.all = [];
    seen.length = 0;
    stop = api.watch("a", (d) => seen.push(d.export_status));
  });
  afterEach(() => {
    stop();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("asks again when the connection breaks during an export", () => {
    Stream.all[0].say({ status: "ready", export_status: "exporting" });
    Stream.all[0].onerror!();
    vi.advanceTimersByTime(WATCH_AGAIN);
    expect(Stream.all).toHaveLength(2);
    Stream.all[1].onerror!(); // not back yet
    vi.advanceTimersByTime(WATCH_AGAIN);
    Stream.all[2].say({ status: "ready", export_status: "exported" });
    expect(seen).toEqual(["exporting", "exported"]);
    Stream.all[2].onerror!(); // the server ends the stream
    vi.advanceTimersByTime(10 * WATCH_AGAIN);
    expect(Stream.all).toHaveLength(3);
    expect(Stream.all.every((s) => s.closed)).toBe(true);
  });

  it("does not ask again once nobody looks", () => {
    Stream.all[0].onerror!();
    stop();
    vi.advanceTimersByTime(10 * WATCH_AGAIN);
    expect(Stream.all).toHaveLength(1);
  });
});

describe("results of a formula pass", () => {
  const read = (n: number): FormulaRead => ({ page: n, bbox: [0, 0, 1, 1], latex: `x_${n}` });

  it("an answer that comes out of order is left out, and the rest asked for again", () => {
    const held = addReads([], { since: 0, results: [read(1)] })!;
    const two = addReads(held, { since: 1, results: [read(2)] })!;
    // Asked before "2" was here, answered after it: it also has 3, and says the pass is done.
    expect(addReads(two, { since: 1, results: [read(2), read(3)] })).toBeNull();
    expect(addReads(two, { since: 2, results: [read(3)] })!.map((r) => r.page)).toEqual([1, 2, 3]);
    expect(addReads(two, { since: 0, results: [] })).toEqual([]); // a new pass
  });
});
