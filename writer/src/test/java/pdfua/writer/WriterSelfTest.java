package pdfua.writer;

import org.verapdf.wcag.algorithms.entities.geometry.BoundingBox;
import org.verapdf.wcag.algorithms.entities.tables.tableBorders.TableBorderCell;
import org.verapdf.wcag.algorithms.entities.tables.tableBorders.TableBorderRow;

import java.util.ArrayList;
import java.util.List;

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

    public static void main(String[] args) {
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

        // Centre-inside test with 2 pt tolerance (how elements claim text chunks).
        BoundingBox cell = new BoundingBox(0, 100, 100, 200, 120);
        check(ReviewedTagWriter.centreInside(new BoundingBox(0, 110, 105, 150, 115), cell), "chunk inside cell");
        check(ReviewedTagWriter.centreInside(new BoundingBox(0, 180, 105, 223, 115), cell),
            "chunk whose centre (201.5) is within the 2 pt tolerance");
        check(!ReviewedTagWriter.centreInside(new BoundingBox(0, 190, 105, 230, 115), cell),
            "chunk whose centre (210) is outside");
        check(!ReviewedTagWriter.centreInside(new BoundingBox(0, 110, 125, 150, 135), cell),
            "chunk on the line above");

        // Grid overlap test used before placing a (spanned) cell.
        TableBorderRow[] rows = {new TableBorderRow(0, 3, 1L), new TableBorderRow(1, 3, 2L)};
        TableBorderCell spanned = new TableBorderCell(0, 0, 2, 1, 3L); // rows 0-1, column 0
        rows[0].getCells()[0] = spanned;
        rows[1].getCells()[0] = spanned;
        check(ReviewedTagWriter.overlaps(rows, 1, 0, 1, 1), "slot (1,0) is covered by the row span");
        check(!ReviewedTagWriter.overlaps(rows, 0, 1, 2, 2), "2x2 block at (0,1) is free");
        check(ReviewedTagWriter.overlaps(rows, 0, 0, 1, 3), "a full-width row 0 hits the span");

        if (failures.isEmpty()) {
            System.out.println("[selftest] " + checks + " checks passed");
        } else {
            failures.forEach(f -> System.out.println("[selftest] FAIL " + f));
            System.out.println("[selftest] " + failures.size() + " of " + checks + " checks failed");
            System.exit(1);
        }
    }
}
