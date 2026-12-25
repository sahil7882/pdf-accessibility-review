package pdfua.writer;

import org.verapdf.wcag.algorithms.entities.content.TextChunk;
import org.verapdf.wcag.algorithms.entities.content.TextLine;
import org.verapdf.wcag.algorithms.entities.geometry.BoundingBox;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import pdfua.writer.TableGrid.Cell;
import pdfua.writer.TableGrid.Fate;

/**
 * Unit checks for the writer's pure helpers, in plain Java so the writer needs no build tool yet
 * (the quality gate compiles and runs this; exit code 1 on any failure). When the writer moves to
 * Maven/Gradle, turn these into JUnit tests.
 */
public final class WriterSelfTest {
    private static final List<String> failures = new ArrayList<>();
    private static int checks;

    private static void check(boolean ok, String what) {
        checks++;
        if (!ok) {
            failures.add(what);
        }
    }

    private static void label(String line, String expectedLabel) {
        int n = ReviewedTagWriter.labelLength(line);
        String got = line.substring(0, n);
        check(got.equals(expectedLabel), "labelLength(\"" + line + "\") gave \"" + got + "\", expected \"" + expectedLabel + "\"");
    }

    private static void levels(List<Integer> set, List<Integer> expected) {
        List<Integer> got = ReviewedTagWriter.levelsWithoutGaps(set);
        check(got.equals(expected), "levelsWithoutGaps(" + set + ") gave " + got + ", expected " + expected);
    }

    private static void headingLevels() {
        levels(List.of(), List.of());
        levels(List.of(1, 2, 3, 3, 2, 1, 2), List.of(1, 2, 3, 3, 2, 1, 2)); // no gap: unchanged
        levels(List.of(1, 3, 2), List.of(1, 2, 2)); // the H2 after the gap stays an H2
        levels(List.of(1, 3, 3, 4, 2, 3), List.of(1, 2, 2, 3, 2, 3)); // equal headings stay equal
        levels(List.of(2, 3, 2), List.of(1, 2, 1)); // the first heading must be an H1
        levels(List.of(3, 2, 1, 2), List.of(1, 1, 1, 2));
    }

    private static Cell cell(int row, int col) {
        return new Cell(row, col, 1, 1);
    }

    /** Rows of the slot map as strings, e.g. "0 0 1" = slots held by input cells 0, 0 and 1; "-" = empty. */
    private static String slots(TableGrid g) {
        List<String> rows = new ArrayList<>();
        for (int[] row : g.slots) {
            rows.add(String.join(" ", Arrays.stream(row).mapToObj(s -> s < 0 ? "-" : String.valueOf(s)).toList()));
        }
        return String.join(" | ", rows);
    }

    private static void slotsAre(TableGrid g, String expected, String what) {
        String got = slots(g);
        check(got.equals(expected), what + ": slots " + got + ", expected " + expected);
    }

    private static boolean warns(TableGrid g, String fragment) {
        return g.messages.stream().anyMatch(m -> m.warning() && m.text().contains(fragment));
    }

    /** Grid placement (TableGrid.plan): what buildTable turns into the engine's table objects. */
    private static void grid() {
        // A plain 2x2 grid: every slot held by its own cell, no messages.
        TableGrid g = TableGrid.plan(2, 2, 0, List.of(cell(0, 0), cell(0, 1), cell(1, 0), cell(1, 1)));
        slotsAre(g, "0 1 | 2 3", "plain grid");
        check(g.valid && g.messages.isEmpty() && g.emptySlots() == 0, "plain grid: valid, quiet, full");

        // The budget sample's shape: "Program" spans 2 rows, "Budget" spans 2 columns.
        g = TableGrid.plan(3, 3, 0, List.of(
            new Cell(0, 0, 2, 1), new Cell(0, 1, 1, 2), cell(1, 1), cell(1, 2), cell(2, 0), cell(2, 1), cell(2, 2)));
        slotsAre(g, "0 1 1 | 0 2 3 | 4 5 6", "row and column spans fill every slot they cover");
        check(g.messages.isEmpty(), "spans: no messages");

        // Uncovered slots stay empty (the writer fills them with empty TDs).
        g = TableGrid.plan(2, 2, 0, List.of(cell(0, 0), cell(1, 1)));
        slotsAre(g, "0 - | - 1", "gaps");
        check(g.emptySlots() == 2, "gaps: 2 empty slots");

        // A later cell whose span hits an earlier cell shrinks to 1x1; the earlier cell keeps its slots.
        g = TableGrid.plan(2, 2, 0, List.of(new Cell(1, 0, 1, 2), new Cell(0, 1, 2, 1)));
        slotsAre(g, "- 1 | 0 0", "overlapping span reduced to its anchor slot");
        check(g.outcomes[1].rowSpan() == 1 && g.outcomes[1].colSpan() == 1 && warns(g, "reduced to 1x1"),
            "overlapping span: outcome 1x1, warned");

        // A cell on a slot another cell already holds joins that cell instead of replacing it.
        g = TableGrid.plan(1, 2, 0, List.of(new Cell(0, 0, 1, 2), cell(0, 1)));
        slotsAre(g, "0 0", "cell on a taken slot does not overwrite it");
        check(g.outcomes[1].fate() == Fate.MERGED && g.outcomes[1].owner() == 0 && warns(g, "merged into it"),
            "cell on a taken slot: merged into cell 0, warned");

        // Outside the grid, or a span below 1: skipped with a warning.
        g = TableGrid.plan(2, 2, 0, List.of(cell(0, 0), cell(2, 0), new Cell(0, 1, 1, 2), new Cell(1, 0, 0, 1)));
        check(g.outcomes[1].fate() == Fate.OUTSIDE && g.outcomes[2].fate() == Fate.OUTSIDE
            && g.outcomes[3].fate() == Fate.OUTSIDE, "row past the grid, span past the grid, zero span: skipped");
        check(warns(g, "outside the grid") && warns(g, "has span 0x1"), "skipped cells are warned");
        slotsAre(g, "0 - | - -", "skipped cells hold no slots");

        // Continuation part with a repeated header row: header cells are REPEATED, the rest move up a row.
        g = TableGrid.plan(3, 2, 1, List.of(cell(0, 0), cell(0, 1), cell(1, 0), cell(1, 1), cell(2, 0), cell(2, 1)));
        check(g.rows == 2 && g.repeat == 1, "repeat 1 of 3 rows leaves 2");
        check(g.outcomes[0].fate() == Fate.REPEATED && g.outcomes[1].fate() == Fate.REPEATED,
            "repeated header cells");
        slotsAre(g, "2 3 | 4 5", "rows after the repeated header move up");
        check(g.messages.isEmpty(), "repeated header: no messages");

        // A repeated header cell spanning into the data rows is dropped with the header, with a warning.
        g = TableGrid.plan(3, 1, 1, List.of(new Cell(0, 0, 2, 1), cell(2, 0)));
        check(g.outcomes[0].fate() == Fate.REPEATED && warns(g, "spans out of the repeated header rows"),
            "header span into data rows: dropped, warned");
        slotsAre(g, "- | 1", "its data-row slot is left empty");

        // repeat_header_rows covering the whole part is ignored, not an empty table.
        g = TableGrid.plan(2, 1, 2, List.of(cell(0, 0), cell(1, 0)));
        check(g.valid && g.repeat == 0 && g.rows == 2 && warns(g, "leaves no rows, ignored"),
            "repeat >= rows: ignored, warned");

        // An empty grid is invalid: the writer skips the table.
        g = TableGrid.plan(0, 3, 0, List.of(cell(0, 0)));
        check(!g.valid && warns(g, "invalid grid 0x3"), "0 rows: invalid, warned");
        g = TableGrid.plan(2, 0, 0, List.of());
        check(!g.valid, "0 columns: invalid");

        // Slot overlap test itself.
        int[][] taken = {{0, -1, -1}, {0, -1, -1}};
        check(TableGrid.overlaps(taken, 1, 0, 1, 1), "slot (1,0) is covered by the row span");
        check(!TableGrid.overlaps(taken, 0, 1, 2, 2), "2x2 block at (0,1) is free");
        check(TableGrid.overlaps(taken, 0, 0, 1, 3), "a full-width row 0 hits the span");
    }

    public static void main(String[] args) {
        headingLevels();
        // List labels: the label (and the spaces after it) becomes Lbl, the rest LBody.
        label("• Reading closely", "• ");
        label("◦ nested bullet", "◦ ");
        label("- dash item", "- ");
        label("– en dash item", "– ");
        label("1. First", "1. ");
        label("12) Twelfth", "12) ");
        label("(a) Option", "(a) ");
        label("iv. Fourth", "iv. ");
        label("B) Second", "B) ");
        label("  • indented", "  • ");
        label("Plain text without a label", "");
        label("1.", "");             // a label with no text after it is not a labelled item
        label("2026 budget", "");    // a number without "." or ")" is text, not an enumerator
        label("1.5 million", "");    // a decimal number is text
        label("e.g. this", "");      // a letter + "." without a space after it is an abbreviation
        label("i.e. that", "");
        label("-5 °C overnight", ""); // a minus sign, not a dash bullet
        label("•Tight bullet", "•");  // typographic bullets may touch the text
        label("a. first", "a. ");
        // Seen on the corpus (Utah board minutes, a Google Docs export, the IRS W-9):
        label("A.1. Welcome", "A.1. ");
        label("B.4. Opening Remarks", "B.4. ");
        label("1.2) Scope", "1.2) ");
        label("2.1.0 BOARD ELECTION PROCESS", "2.1.0 ");
        label("** For more information", "** ");
        label("*Opening Recording Ends", "");  // an annotation marker touching the text, not a bullet
        // Word's bullets (Houston budget, a UNM syllabus): the Courier "o" sub-bullet and the Symbol
        // bullet extracted as a private-use character.
        label("o The FY2026 Budget provides", "o ");
        label("\uF0B7 Maintain and operate", "\uF0B7 ");
        label("\uF0A7Square bullet", "\uF0A7");
        label("only text", "");      // "o" inside a word is not a label
        label("o", "");              // a bullet with no text after it
        label("O Captain", "");      // only the lowercase letter is Word's bullet

        // A bullet drawn a little lower than its text (another font) still starts the line.
        TextChunk text = new TextChunk(new BoundingBox(0, 90, 100, 300, 112), "State Accountability", 11, 102);
        TextChunk bullet = new TextChunk(new BoundingBox(0, 72, 99, 78, 107), "\u25CF", 8, 99);
        List<TextLine> lines = ReviewedTagWriter.column(List.of(text, bullet)).getLines();
        check(lines.size() == 1, "bullet and text on one line, got " + lines.size());
        check(lines.get(0).getValue().startsWith("\u25CF"), "line read left to right: " + lines.get(0).getValue());

        // Centre-inside test with 2 pt tolerance (how elements claim text chunks).
        BoundingBox cell = new BoundingBox(0, 100, 100, 200, 120);
        check(ReviewedTagWriter.centreInside(new BoundingBox(0, 110, 105, 150, 115), cell), "chunk inside cell");
        check(ReviewedTagWriter.centreInside(new BoundingBox(0, 180, 105, 223, 115), cell),
            "chunk whose centre (201.5) is within the 2 pt tolerance");
        check(!ReviewedTagWriter.centreInside(new BoundingBox(0, 190, 105, 230, 115), cell),
            "chunk whose centre (210) is outside");
        check(!ReviewedTagWriter.centreInside(new BoundingBox(0, 110, 125, 150, 135), cell),
            "chunk on the line above");

        grid();

        if (failures.isEmpty()) {
            System.out.println("[selftest] " + checks + " checks passed");
        } else {
            failures.forEach(f -> System.out.println("[selftest] FAIL " + f));
            System.out.println("[selftest] " + failures.size() + " of " + checks + " checks failed");
            System.exit(1);
        }
    }
}
