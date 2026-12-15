import { describe, expect, it } from "vitest";
import { toContract, toSvg, viewBox } from "./coords";

const letter = { width: 612, height: 792 };

describe("toSvg", () => {
  it("flips y: a box near the top of the page has a small SVG y", () => {
    expect(toSvg([72, 700, 300, 720], letter)).toEqual({ x: 72, y: 72, width: 228, height: 20 });
  });

  it("accepts corners in either order", () => {
    expect(toSvg([300, 720, 72, 700], letter)).toEqual(toSvg([72, 700, 300, 720], letter));
  });

  it("uses the displayed page size, so a rotated (landscape) page needs nothing extra", () => {
    const landscape = { width: 792, height: 612 };
    expect(toSvg([0, 0, 792, 612], landscape)).toEqual({ x: 0, y: 0, width: 792, height: 612 });
  });
});

describe("toContract", () => {
  it("is the inverse of toSvg", () => {
    const box: [number, number, number, number] = [56.25, 101.5, 400.75, 230];
    expect(toContract(toSvg(box, letter), letter)).toEqual(box);
  });

  it("rounds to hundredths of a point", () => {
    expect(toContract({ x: 1.23456, y: 10, width: 5, height: 5 }, letter)).toEqual([
      1.23, 777, 6.23, 782,
    ]);
  });
});

it("viewBox spans the displayed page in points", () => {
  expect(viewBox(letter)).toBe("0 0 612 792");
});
