import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";
import { fetchReview, forgetReview, hasUnsaved, leaveReview, loadServerVersion, openReview, save, useSaving } from "./saving";
import { useReview } from "./store";
import type { Reviewed } from "./types";

vi.mock("./toasts", () => ({ toast: () => undefined }));

const DOC = "a";
const review = (title = "Server"): Reviewed => ({
  source: "x.pdf", title, lang: "en-US", edits: [], dropped: [], elements: [], artifacts: [],
});

/** A server that checks versions the way the real one does. */
const server = { version: 1, review: review(), fail: null as Error | null, puts: 0 };
const tag = () => `"v${server.version}"`;

beforeEach(() => {
  forgetReview(DOC);
  Object.assign(server, { version: 1, review: review(), fail: null, puts: 0 });
  vi.spyOn(api, "reviewed").mockImplementation(async () => ({ reviewed: server.review, etag: tag() }));
  vi.spyOn(api, "save").mockImplementation(async (_id, reviewed, etag) => {
    server.puts++;
    if (server.fail) throw server.fail;
    if (etag && etag !== tag()) throw new ApiError(412, "changed");
    server.version++;
    server.review = reviewed;
    return tag();
  });
});

const open = async () => openReview(DOC, await fetchReview(DOC));
const edit = (title: string) => useReview.getState().setTitle(title);
const title = () => useReview.getState().reviewed!.title;

describe("saving the review", () => {
  it("saves again and again on the version it got from the last save", async () => {
    await open();
    edit("One");
    expect(await save()).toBe(true);
    edit("Two");
    expect(await save()).toBe(true);
    expect(server.review.title).toBe("Two");
    expect(await save()).toBe(true); // nothing to save
    expect(server.puts).toBe(2);
  });

  it("an edit made while a save is under way is still unsaved afterwards", async () => {
    await open();
    edit("One");
    const first = save();
    await Promise.resolve(); // the save has taken its copy
    edit("Two");
    await first;
    expect(server.review.title).toBe("One");
    expect(useReview.getState().dirty).toBe(true);
    await save();
    expect(server.review.title).toBe("Two");
  });

  it("leaving saves what is left, and opening again waits for it", async () => {
    await open();
    edit("Left in a hurry");
    leaveReview(DOC);
    expect(hasUnsaved()).toBe(true); // closing the window now would lose it
    await open();
    expect(title()).toBe("Left in a hurry");
    expect(server.review.title).toBe("Left in a hurry");
    expect(hasUnsaved()).toBe(false);
  });

  it("leaving while a save is under way saves the later edit too", async () => {
    await open();
    edit("One");
    void save();
    await Promise.resolve();
    edit("Two");
    leaveReview(DOC);
    await open();
    expect(server.review.title).toBe("Two");
  });

  it("edits that could not be saved on leaving come back, still unsaved", async () => {
    await open();
    edit("Kept");
    server.fail = new Error("server stopped");
    leaveReview(DOC);
    await open();
    expect(title()).toBe("Kept");
    expect(useReview.getState().dirty).toBe(true);
    server.fail = null;
    expect(await save()).toBe(true);
    expect(server.review.title).toBe("Kept");
  });

  it("a failed save says why and keeps the edits", async () => {
    await open();
    edit("One");
    server.fail = new Error("server stopped");
    expect(await save()).toBe(false);
    expect(useSaving.getState()).toMatchObject({ status: "error", error: "server stopped" });
    expect(useReview.getState().dirty).toBe(true);
  });

  it("a review saved elsewhere is never overwritten without asking", async () => {
    await open();
    server.version++; // another tab
    server.review = review("Other tab");
    edit("Mine");
    expect(await save()).toBe(false);
    expect(useSaving.getState().status).toBe("conflict");
    expect(await save()).toBe(false); // the timer or Ctrl+S: not even sent
    expect(server.puts).toBe(1);
    expect(server.review.title).toBe("Other tab");

    // Leaving and coming back doesn't decide it either.
    leaveReview(DOC);
    await open();
    expect(title()).toBe("Mine");
    expect(await save()).toBe(false);
    expect(server.review.title).toBe("Other tab");

    expect(await save(true)).toBe(true);
    expect(server.review.title).toBe("Mine");
    edit("Mine again");
    expect(await save()).toBe(true);
  });

  it("the other version can be loaded instead", async () => {
    await open();
    server.version++;
    server.review = review("Other tab");
    edit("Mine");
    await save();
    await loadServerVersion(DOC);
    expect(title()).toBe("Other tab");
    expect(useSaving.getState().status).toBe("idle");
    expect(useReview.getState().dirty).toBe(false);
  });
});
