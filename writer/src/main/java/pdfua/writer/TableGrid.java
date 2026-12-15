package pdfua.writer;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * Where each reviewed table cell goes on the grid. Pure logic, no engine objects, so it can be tested on
 * its own; {@code ReviewedTagWriter.buildTable} turns the plan into Accessure table objects.
 *
 * <p>Rules (they keep the grid consistent; an inconsistent grid gives rows of unequal width, veraPDF 7.2-42):
 * <ul>
 *   <li>On a continuation part, the first {@code repeat} rows repeat the header: their cells are
 *       {@link Fate#REPEATED} (their text becomes a pagination Artifact) and the rest move up.</li>
 *   <li>A cell outside the grid, or with a span below 1, is {@link Fate#OUTSIDE} (skipped; its text is
 *       picked up later as stray table text).</li>
 *   <li>A cell whose span hits a slot an earlier cell holds shrinks to 1x1; if its anchor slot is taken
 *       too, it is {@link Fate#MERGED} into the cell there. A later cell never overwrites slots: the earlier
 *       cell would drop out of the grid with its text.</li>
 *   <li>Slots no cell covers stay -1 in {@link #slots}: the writer fills them with empty data cells.</li>
 * </ul>
 */
final class TableGrid {

    /** One reviewed cell as the contract gives it: row numbers count the repeated header rows. */
    record Cell(int row, int col, int rowSpan, int colSpan) {}

    enum Fate { PLACED, MERGED, REPEATED, OUTSIDE }

    /**
     * What happens to one input cell. PLACED: the slots it covers (span possibly reduced), rows counted
     * after the repeated header rows. MERGED: {@code owner} is the input index of the placed cell it joins.
     */
    record Outcome(Fate fate, int row, int col, int rowSpan, int colSpan, int owner) {
        static Outcome of(Fate fate) {
            return new Outcome(fate, -1, -1, 0, 0, -1);
        }
    }

    /** A report line; the writer prefixes it with the element (and WARNING when {@code warning}). */
    record Message(boolean warning, String text) {}

    final int rows;
    final int cols;
    final int repeat;
    final boolean valid;
    final Outcome[] outcomes;
    /** Input index of the placed cell covering each slot, -1 where none does. */
    final int[][] slots;
    final List<Message> messages;

    private TableGrid(int rows, int cols, int repeat, boolean valid, Outcome[] outcomes, int[][] slots,
                      List<Message> messages) {
        this.rows = rows;
        this.cols = cols;
        this.repeat = repeat;
        this.valid = valid;
        this.outcomes = outcomes;
        this.slots = slots;
        this.messages = messages;
    }

    /**
     * @param nRows  the table's row count as reviewed (including repeated header rows)
     * @param repeat repeated header rows on a continuation part (0 otherwise)
     */
    static TableGrid plan(int nRows, int nCols, int repeat, List<Cell> cells) {
        List<Message> messages = new ArrayList<>();
        Outcome[] outcomes = new Outcome[cells.size()];
        if (repeat < 0) {
            repeat = 0;
        }
        if (repeat > 0 && repeat >= nRows) {
            messages.add(new Message(true, "repeat_header_rows " + repeat + " leaves no rows, ignored"));
            repeat = 0;
        }
        int rows = nRows - repeat;
        if (rows < 1 || nCols < 1) {
            messages.add(new Message(true, "invalid grid " + rows + "x" + nCols + ", skipped"));
            Arrays.fill(outcomes, Outcome.of(Fate.OUTSIDE));
            return new TableGrid(rows, nCols, repeat, false, outcomes, new int[0][0], messages);
        }
        int[][] slots = new int[rows][nCols];
        for (int[] row : slots) {
            Arrays.fill(row, -1);
        }
        for (int i = 0; i < cells.size(); i++) {
            Cell c = cells.get(i);
            int r = c.row() - repeat;
            int col = c.col();
            int rs = c.rowSpan();
            int cs = c.colSpan();
            if (r < 0) {
                outcomes[i] = Outcome.of(Fate.REPEATED);
                if (r + rs > 0) {
                    messages.add(new Message(true, "cell (" + c.row() + "," + col
                        + ") spans out of the repeated header rows, dropped with them"));
                }
                continue;
            }
            if (rs < 1 || cs < 1) {
                outcomes[i] = Outcome.of(Fate.OUTSIDE);
                messages.add(new Message(true, "cell (" + r + "," + col + ") has span " + rs + "x" + cs
                    + ", skipped"));
                continue;
            }
            if (col < 0 || r + rs > rows || col + cs > nCols) {
                outcomes[i] = Outcome.of(Fate.OUTSIDE);
                messages.add(new Message(true, "cell (" + r + "," + col + ") outside the grid, skipped"));
                continue;
            }
            if (overlaps(slots, r, col, rs, cs)) {
                int owner = slots[r][col];
                if (owner >= 0) {
                    outcomes[i] = new Outcome(Fate.MERGED, r, col, 0, 0, owner);
                    messages.add(new Message(true, "cell (" + r + "," + col + ") lies on another cell,"
                        + " merged into it"));
                    continue;
                }
                messages.add(new Message(true, "cell (" + r + "," + col + ") span " + rs + "x" + cs
                    + " overlaps another cell, reduced to 1x1"));
                rs = 1;
                cs = 1;
            }
            for (int rr = r; rr < r + rs; rr++) {
                for (int cc = col; cc < col + cs; cc++) {
                    slots[rr][cc] = i;
                }
            }
            outcomes[i] = new Outcome(Fate.PLACED, r, col, rs, cs, -1);
        }
        return new TableGrid(rows, nCols, repeat, true, outcomes, slots, messages);
    }

    /** Slots that no cell covers (the writer fills each with an empty data cell). */
    int emptySlots() {
        int n = 0;
        for (int[] row : slots) {
            for (int s : row) {
                n += s < 0 ? 1 : 0;
            }
        }
        return n;
    }

    static boolean overlaps(int[][] slots, int r, int col, int rs, int cs) {
        for (int rr = r; rr < r + rs; rr++) {
            for (int cc = col; cc < col + cs; cc++) {
                if (slots[rr][cc] >= 0) {
                    return true;
                }
            }
        }
        return false;
    }
}
