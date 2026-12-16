import { describe, expect, it } from "vitest";
import { textIn } from "./pageText";

describe("textIn", () => {
  it("joins the runs whose centre is inside the box, in content order", () => {
    const runs = [
      { x: 50, y: 700, text: "Annual " },
      { x: 150, y: 700, text: " Report" },
      { x: 50, y: 650, text: "Body text" },
      { x: 400, y: 700, text: "Elsewhere" },
    ];
    expect(textIn(runs, [0, 690, 200, 710])).toBe("Annual Report");
    expect(textIn(runs, [0, 600, 200, 710])).toBe("Annual Report Body text");
    expect(textIn(runs, [500, 0, 600, 10])).toBe("");
  });
});
