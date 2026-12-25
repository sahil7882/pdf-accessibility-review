// Motion that shows what changed: short, on one curve, and off when the system asks for less of it.
// Most of it is CSS (styles.css, "Motion"); here is what CSS can't do alone.

import { useEffect, useRef } from "react";
import { flushSync } from "react-dom";

export const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";

export const calm = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? true;

export const scrollHow = (): ScrollBehavior => (calm() ? "auto" : "smooth");

/** Make a change to the whole screen, or to a list, as one transition from the old picture to the new. */
export function withTransition(change: () => void) {
  if (calm() || document.hidden || !document.startViewTransition) return change();
  // A newer transition cuts an older one short; its change is still made.
  document.startViewTransition(() => flushSync(change)).ready.catch(() => undefined);
}

/** The chosen item's surface slides from one item of a switch to the next. */
export function useGlide<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const box = ref.current;
    if (!box) return;
    const place = () => {
      const on = box.querySelector<HTMLElement>(':scope > [aria-pressed="true"]');
      box.style.setProperty("--glide-shown", on ? "1" : "0");
      if (!on || !on.offsetWidth) return;
      box.style.setProperty("--glide-x", `${on.offsetLeft}px`);
      box.style.setProperty("--glide-y", `${on.offsetTop}px`);
      box.style.setProperty("--glide-w", `${on.offsetWidth}px`);
      box.style.setProperty("--glide-h", `${on.offsetHeight}px`);
    };
    place();
    const changed = new MutationObserver(place);
    changed.observe(box, { subtree: true, childList: true, characterData: true, attributeFilter: ["aria-pressed"] });
    const resized = new ResizeObserver(place);
    resized.observe(box);
    void document.fonts?.ready.then(place);
    const ready = requestAnimationFrame(() => box.classList.add("glides")); // not on its way to the first place
    return () => {
      cancelAnimationFrame(ready);
      changed.disconnect();
      resized.disconnect();
    };
  }, []);
  return ref;
}
