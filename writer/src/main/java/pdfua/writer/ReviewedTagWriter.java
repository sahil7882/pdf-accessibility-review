package pdfua.writer;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.opendataloader.pdf.accessure.tagging.AutoTagger;
import org.opendataloader.pdf.accessure.tagging.TaggingResult;
import org.opendataloader.pdf.accessure.tagging.engine.PagePaints;
import org.opendataloader.pdf.api.Config;
import org.opendataloader.pdf.entities.EnrichedImageChunk;
import org.opendataloader.pdf.processors.DocumentProcessor;
import org.opendataloader.pdf.processors.ExtractionResult;
import org.verapdf.pd.PDDocument;
import org.verapdf.pd.PDPage;
import org.verapdf.wcag.algorithms.entities.IObject;
import org.verapdf.wcag.algorithms.entities.SemanticHeaderOrFooter;
import org.verapdf.wcag.algorithms.entities.SemanticHeading;
import org.verapdf.wcag.algorithms.entities.SemanticParagraph;
import org.verapdf.wcag.algorithms.entities.SemanticTextNode;
import org.verapdf.wcag.algorithms.entities.content.ImageChunk;
import org.verapdf.wcag.algorithms.entities.content.TextBlock;
import org.verapdf.wcag.algorithms.entities.content.TextChunk;
import org.verapdf.wcag.algorithms.entities.content.TextColumn;
import org.verapdf.wcag.algorithms.entities.content.TextLine;
import org.verapdf.wcag.algorithms.entities.enums.SemanticType;
import org.verapdf.wcag.algorithms.entities.geometry.BoundingBox;
import org.verapdf.wcag.algorithms.entities.lists.ListItem;
import org.verapdf.wcag.algorithms.entities.lists.PDFList;
import org.verapdf.wcag.algorithms.entities.tables.tableBorders.TableBorder;
import org.verapdf.wcag.algorithms.entities.tables.tableBorders.TableBorderCell;
import org.verapdf.wcag.algorithms.entities.tables.tableBorders.TableBorderRow;
import org.verapdf.wcag.algorithms.semanticalgorithms.utils.StreamInfo;

import java.io.File;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.PrintStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Writes a reviewed structure into an untagged PDF using Accessure's tagging engine.
 *
 * <p>Input: a "reviewed document" JSON (our own contract) listing elements in reading order, each with a
 * type (H, P, L, Table, Figure), a 1-based page, a bbox in PDF points [x0, y0, x1, y1] (origin bottom-left)
 * and type-specific fields (level, alt, table rows/cols/cells, list items). Content no element claims becomes
 * an Artifact. Schema: docs/architecture.md.
 *
 * <p>How: Accessure's own extraction reads the page and gives the low-level pieces (text chunks, images)
 * that carry {@link StreamInfo}s, the links to the content-stream operators that MCIDs are attached to.
 * We regroup those pieces into our elements by bbox, then call {@code AutoTagger.tagAsIs}.
 *
 * <p>Usage: java -cp accessure-shaded.jar;build pdfua.writer.ReviewedTagWriter reviewed.json out.pdf
 */
public final class ReviewedTagWriter {

    private static final double TOL = 2.0; // points of slack when testing "centre inside bbox"

    /** Low-level pieces of one page, as Accessure extracted them. */
    private static final class PagePool {
        final List<TextChunk> texts = new ArrayList<>();
        final List<ImageChunk> images = new ArrayList<>();
        final List<TableBorder> tables = new ArrayList<>();
        final List<PDFList> lists = new ArrayList<>();
    }

    private final Map<Integer, PagePool> pools = new HashMap<>();
    private final Set<TextChunk> claimed = Collections.newSetFromMap(new IdentityHashMap<>());
    /** Which element (reviewed index) claimed each chunk, so a loss can be traced to its element. */
    private final Map<TextChunk, Integer> claimedBy = new IdentityHashMap<>();
    private int building = -1;
    /** (reviewed index, page, bbox) of each built list, for the stray-text check after building. */
    private final List<Object[]> listChecks = new ArrayList<>();
    /** Per built list (by element index): the level and label of each item built, for nest_lists. */
    private final Map<Integer, List<Integer>> listLevels = new HashMap<>();
    private final Map<Integer, List<String>> listLabels = new HashMap<>();
    /** Work that must wait until every text element has claimed its own chunks. */
    private final List<Runnable> postPass1 = new ArrayList<>();
    /** Chunks drawn as part of a figure: they live in the tree as the figure's content operators. */
    private final Set<TextChunk> figureChunks = Collections.newSetFromMap(new IdentityHashMap<>());
    /**
     * Text the engine grouped as running header/footer. It is in the pool so a reviewer can promote it to
     * content (an element whose bbox covers it claims it as usual); left unclaimed it is an Artifact by
     * design, so it is counted apart from real text left behind.
     */
    private final Set<TextChunk> furniture = Collections.newSetFromMap(new IdentityHashMap<>());
    /** Text of header rows repeated on a continuation page: deliberately left as (pagination) Artifact. */
    private final Set<TextChunk> pagination = Collections.newSetFromMap(new IdentityHashMap<>());
    private final Map<Integer, PagePaints> paints = new HashMap<>();
    private final List<String> report = new ArrayList<>();
    private long nextId = 1_000_000L; // ids for objects we create; far from the extraction's own ids

    public static void main(String[] args) throws Exception {
        // Python reads UTF-8; Java would write in the system's code page on Windows.
        System.setOut(new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8));
        System.setErr(new PrintStream(new FileOutputStream(FileDescriptor.err), true, StandardCharsets.UTF_8));
        if (args.length != 2) {
            System.err.println("usage: ReviewedTagWriter reviewed.json out.pdf");
            System.exit(2);
        }
        JsonNode reviewed = new ObjectMapper().readTree(new File(path(args[0])));
        new ReviewedTagWriter().run(reviewed, path(args[1]));
    }

    /** A path, or a file: address (plain ASCII, so it survives a command line in any code page). */
    static String path(String arg) {
        return arg.startsWith("file:") ? Path.of(URI.create(arg)).toString() : arg;
    }

    void run(JsonNode reviewed, String outPdf) throws Exception {
        String source = reviewed.get("source").asText();
        Config config = new Config();
        List<BoundingBox> shown = shownPages(source);
        if (!shown.isEmpty()) {
            config.getFilterConfig().setFilterOutOfPage(false);
        }
        try (ExtractionResult extraction = DocumentProcessor.extractContents(source, config)) {
            List<List<IObject>> extracted = extraction.getContents();
            for (int p = 0; p < extracted.size(); p++) {
                PagePool pool = new PagePool();
                for (IObject o : extracted.get(p)) {
                    collect(o, pool);
                }
                if (!shown.isEmpty()) {
                    BoundingBox page = shown.get(p);
                    pool.texts.removeIf(t -> page.notOverlaps(t.getBoundingBox()));
                    pool.images.removeIf(i -> page.notOverlaps(i.getBoundingBox()));
                }
                pools.put(p, pool);
            }

            // Pass 1: text-based elements claim their chunks, in reading order.
            JsonNode elements = reviewed.get("elements");
            IObject[] built = new IObject[elements.size()];
            for (int i = 0; i < elements.size(); i++) {
                JsonNode e = elements.get(i);
                String type = e.get("type").asText();
                if (!type.equals("Figure")) {
                    building = i;
                    built[i] = buildTextElement(e, type, i);
                }
            }
            postPass1.forEach(Runnable::run);
            // Pass 2: figures take what is left inside their box (images, paths, stray text like axis labels).
            for (int i = 0; i < elements.size(); i++) {
                JsonNode e = elements.get(i);
                if (e.get("type").asText().equals("Figure")) {
                    building = i;
                    built[i] = buildFigure(e, i);
                }
            }

            for (Object[] check : listChecks) {
                BoundingBox box = (BoundingBox) check[2];
                List<TextChunk> stray = new ArrayList<>();
                for (TextChunk t : pools.get((Integer) check[1]).texts) {
                    if (!claimed.contains(t) && !t.getValue().isBlank() && centreInside(t.getBoundingBox(), box)) {
                        stray.add(t);
                    }
                }
                if (!stray.isEmpty()) {
                    report.add("WARNING " + nr((Integer) check[0]) + " L: " + count(stray.size(), "text chunk")
                        + " inside the list but in no item or other element, left as Artifact: "
                        + preview(stray));
                }
            }

            closeHeadingGaps(elements, built);

            List<List<IObject>> contents = new ArrayList<>();
            for (int p = 0; p < extracted.size(); p++) {
                contents.add(new ArrayList<>());
            }
            for (int i = 0; i < built.length; i++) {
                if (built[i] != null) {
                    contents.get(elements.get(i).get("page").asInt() - 1).add(built[i]);
                }
            }
            for (List<IObject> page : contents) {
                DocumentProcessor.setIDs(page);
            }
            DocumentProcessor.setIndexesForDocumentContents(contents);

            int unclaimed = 0;
            int furnitureLeft = 0;
            for (PagePool pool : pools.values()) {
                for (TextChunk t : pool.texts) {
                    if (!claimed.contains(t) && !t.getValue().isBlank()) {
                        if (furniture.contains(t)) {
                            furnitureLeft++;
                        } else {
                            unclaimed++;
                        }
                    }
                }
            }
            report.add("text chunks left as Artifact: " + unclaimed);
            report.add("header/footer text chunks left as Artifact (pagination): " + furnitureLeft);

            // Invariant: every chunk an element claimed must be reachable from the built tree. A claimed
            // chunk that is not (e.g. in a table cell that never made it into the grid) would vanish
            // silently: not tagged, and not counted as left over either.
            Set<TextChunk> reachable = Collections.newSetFromMap(new IdentityHashMap<>());
            reachable.addAll(figureChunks);
            reachable.addAll(pagination);
            for (IObject o : built) {
                reach(o, reachable);
            }
            List<TextChunk> lost = new ArrayList<>();
            for (TextChunk t : claimed) {
                if (!reachable.contains(t) && !t.getValue().isBlank()) {
                    lost.add(t);
                }
            }
            Map<Integer, List<TextChunk>> lostBy = new TreeMap<>();
            for (TextChunk t : lost) {
                lostBy.computeIfAbsent(claimedBy.get(t), k -> new ArrayList<>()).add(t);
            }
            lostBy.forEach((i, chunks) -> report.add("WARNING " + nr(i) + " claimed text missing from the structure"
                + " tree, left as Artifact: " + count(chunks.size(), "chunk") + ": " + preview(chunks)));

            writeContinuationMap(elements, built, outPdf + ".map.json");

            ExtractionResult reviewedExtraction = new ExtractionResult(contents, extraction.getExtractionNs(), null);
            try (TaggingResult result = AutoTagger.tagAsIs(reviewedExtraction, null)) {
                result.saveTo(outPdf);
            }
        } finally {
            AutoTagger.shutdown();
        }
        report.forEach(r -> System.out.println("[writer] " + r));
        System.out.println("[writer] wrote " + outPdf);
    }

    /**
     * The visible box of every page as displayed, when some page is turned sideways by /Rotate; else empty.
     * The engine leaves out what lies outside the page, but measures a turned page with its width and height
     * the wrong way round and so loses visible text: for such documents we do that check ourselves.
     */
    private static List<BoundingBox> shownPages(String source) throws java.io.IOException {
        List<BoundingBox> shown = new ArrayList<>();
        boolean anyTurned = false;
        PDDocument document = new PDDocument(source);
        try {
            for (PDPage page : document.getPages()) {
                double[] crop = page.getCropBox();
                Long rotation = page.getRotation();
                boolean turned = rotation != null && rotation % 180 != 0;
                shown.add(displayed(shown.size(), crop, turned));
                anyTurned |= turned;
            }
        } finally {
            document.close();
        }
        return anyTurned ? shown : List.of();
    }

    static BoundingBox displayed(int page, double[] crop, boolean turned) {
        double width = Math.abs(crop[2] - crop[0]);
        double height = Math.abs(crop[3] - crop[1]);
        return turned ? new BoundingBox(page, 0, 0, height, width) : new BoundingBox(page, 0, 0, width, height);
    }

    // ---- collecting the extracted pieces -------------------------------------------------------------------

    private void collect(IObject o, PagePool pool) {
        if (o == null) {
            return;
        }
        if (o instanceof TextChunk) {
            pool.texts.add((TextChunk) o);
        } else if (o instanceof ImageChunk) {
            pool.images.add((ImageChunk) o);
        } else if (o instanceof TableBorder) {
            TableBorder t = (TableBorder) o;
            pool.tables.add(t);
            for (TableBorderRow row : t.getRows()) {
                for (TableBorderCell cell : row.getCells()) {
                    if (cell != null && cell.getContents() != null) {
                        cell.getContents().forEach(c -> collect(c, pool));
                    }
                }
            }
        } else if (o instanceof PDFList) {
            PDFList l = (PDFList) o;
            pool.lists.add(l);
            for (ListItem item : l.getListItems()) {
                collect(item, pool);
                if (item.getContents() != null) {
                    item.getContents().forEach(c -> collect(c, pool));
                }
            }
        } else if (o instanceof SemanticTextNode) {
            for (TextColumn col : ((SemanticTextNode) o).getColumns()) {
                for (TextLine line : col.getLines()) {
                    pool.texts.addAll(line.getTextChunks());
                }
            }
        } else if (o instanceof TextBlock) {
            for (TextLine line : ((TextBlock) o).getLines()) {
                pool.texts.addAll(line.getTextChunks());
            }
        } else if (o instanceof TextLine) {
            pool.texts.addAll(((TextLine) o).getTextChunks());
        } else if (o instanceof SemanticHeaderOrFooter) {
            int before = pool.texts.size();
            List<IObject> contents = ((SemanticHeaderOrFooter) o).getContents();
            if (contents != null) {
                contents.forEach(c -> collect(c, pool));
            }
            furniture.addAll(pool.texts.subList(before, pool.texts.size()));
        } else if (Set.of("LineChunk", "LineArtChunk").contains(o.getClass().getSimpleName())) {
            // LineChunk / LineArtChunk: vector strokes, no text. Figures take paths via PagePaints.
            return;
        } else {
            report.add("WARNING extracted object of unknown kind " + o.getClass().getSimpleName()
                + " ignored: any text in it can't be tagged");
        }
    }

    /**
     * Writes OUT.pdf.map.json for the merge step (pdf_accessibility_review.continuations): every built Table and L
     * in reading order with its page, size and whether it continues the previous one of its type (and, for a
     * list, the level and label of each item built, for the nesting step). The
     * engine tags each page separately (StreamInfo has no page), so a table or list broken across pages
     * is built as one part per page and merged in the structure tree afterwards.
     * A P or Table the reviewer put in a list item ({@code in_item}) records the list before it
     * ({@code item_of}); a P also its place among the paragraphs built on its page ({@code nth}, of
     * {@code of}), since the structure tree has no other way to tell which /P it became.
     * A P or Figure with a {@code role} (Caption, Note, Formula ...) is recorded the same way: the engine
     * has no such objects, so its element gets that tag afterwards. So is a P, H or Figure with a language
     * of its own ({@code lang}), which is written afterwards too, and one that a form field belongs in
     * ({@code holds_fields}, set by the export), which gets the field's tag afterwards.
     */
    private void writeContinuationMap(JsonNode elements, IObject[] built, String path) throws java.io.IOException {
        ObjectMapper mapper = new ObjectMapper();
        com.fasterxml.jackson.databind.node.ArrayNode out = mapper.createArrayNode();
        Map<String, Integer> lastCols = new HashMap<>();
        Map<String, Integer> builtOn = new HashMap<>();  // "P 3": paragraphs built so far on page 3
        Map<String, Integer> total = new HashMap<>();
        for (int i = 0; i < built.length; i++) {
            String kind = kindOf(elements.get(i), built[i]);
            if (kind != null) {
                total.merge(kind + " " + elements.get(i).get("page").asInt(), 1, Integer::sum);
            }
        }
        int listBefore = -1;  // the L the next in-item block belongs to, while only such blocks follow it
        for (int i = 0; i < built.length; i++) {
            IObject o = built[i];
            JsonNode e = elements.get(i);
            String elementType = e.path("type").asText();
            boolean inItem = e.path("in_item").asBoolean(false);
            Integer itemOf = null;
            if (inItem && !Set.of("P", "Table").contains(elementType)) {
                report.add("WARNING " + nr(i) + " " + elementType + ": only a P or Table can be in a list item; left where it is");
            } else if (inItem && o != null) {
                if (listBefore < 0) {
                    report.add("WARNING " + nr(i) + " " + elementType + ": in a list item, but no list comes before it; left where it is");
                } else if (built[listBefore] == null) {
                    report.add("WARNING " + nr(i) + " " + elementType + ": in a list item, but list " + nr(listBefore)
                        + " was not built; left where it is");
                } else {
                    itemOf = listBefore;
                }
            }
            if (elementType.equals("L")) {
                listBefore = i;
            } else if (!inItem) {
                listBefore = -1;
            }
            String kind = kindOf(e, o);
            if (kind != null) {
                int page = e.get("page").asInt();
                int nth = builtOn.merge(kind + " " + page, 1, Integer::sum) - 1;
                if (itemOf != null || e.hasNonNull("role") || e.hasNonNull("lang") || e.path("holds_fields").asBoolean(false)) {
                    com.fasterxml.jackson.databind.node.ObjectNode n = out.addObject();
                    n.put("index", i);
                    n.put("type", elementType);
                    n.put("page", page);
                    n.put("nth", nth);
                    n.put("of", total.get(kind + " " + page));
                    if (itemOf != null) {
                        n.put("item_of", itemOf);
                    }
                    if (e.hasNonNull("role")) {
                        n.put("role", e.get("role").asText());
                    }
                }
                continue;
            }
            String type = o instanceof TableBorder ? "Table" : o instanceof PDFList ? "L" : null;
            if (type == null) {
                continue;
            }
            boolean continues = e.path("continues").asBoolean(false);
            int cols = o instanceof TableBorder ? ((TableBorder) o).getNumberOfColumns() : 0;
            if (continues && !lastCols.containsKey(type)) {
                report.add("WARNING " + nr(i) + " " + type + ": continues, but there is no earlier " + type + "; kept separate");
                continues = false;
            } else if (continues && type.equals("Table") && lastCols.get(type) != cols) {
                report.add("WARNING " + nr(i) + " Table: continues a table with " + lastCols.get(type) + " columns but has "
                    + cols + "; kept separate");
                continues = false;
            }
            lastCols.put(type, cols);
            com.fasterxml.jackson.databind.node.ObjectNode n = out.addObject();
            n.put("index", i);
            n.put("type", type);
            n.put("page", e.get("page").asInt());
            n.put("size", o instanceof TableBorder ? ((TableBorder) o).getNumberOfRows()
                : ((PDFList) o).getNumberOfListItems());
            n.put("cols", cols);
            n.put("continues", continues);
            if (itemOf != null) {
                n.put("item_of", itemOf);
            }
            if (o instanceof PDFList && listLevels.containsKey(i)) {
                listLevels.get(i).forEach(n.putArray("levels")::add);
                listLabels.get(i).forEach(n.putArray("labels")::add);
            }
            if (continues) {
                report.add(nr(i) + " " + type + ": continues the previous " + type + " (merged after tagging)");
            }
        }
        mapper.writerWithDefaultPrettyPrinter().writeValue(new File(path), out);
    }

    /**
     * Gives the built headings levels without gaps, as PDF/UA-1 requires, and reports each change. The
     * engine would close gaps itself, but without a word, and it moves the headings after a gap too.
     */
    private void closeHeadingGaps(JsonNode elements, IObject[] built) {
        List<Integer> headings = new ArrayList<>();
        for (int i = 0; i < built.length; i++) {
            if (built[i] instanceof SemanticHeading) {
                headings.add(i);
            }
        }
        headings.sort(java.util.Comparator.comparingInt(i -> elements.get(i).get("page").asInt())); // the engine's order
        List<Integer> set = headings.stream().map(i -> ((SemanticHeading) built[i]).getHeadingLevel()).toList();
        List<Integer> written = levelsWithoutGaps(set);
        for (int n = 0; n < headings.size(); n++) {
            if (!written.get(n).equals(set.get(n))) {
                ((SemanticHeading) built[headings.get(n)]).setHeadingLevel(written.get(n));
                report.add("WARNING " + nr(headings.get(n)) + " H: set to level " + set.get(n) + ", written as level "
                    + written.get(n) + " (the headings must start at level 1 and not skip a level)");
            }
        }
    }

    /**
     * Each heading's depth in the outline: one below the nearest earlier heading of a higher rank. Levels
     * without gaps stay as they are, and headings of the same level under the same heading stay equal.
     */
    static List<Integer> levelsWithoutGaps(List<Integer> levels) {
        List<Integer> out = new ArrayList<>();
        java.util.ArrayDeque<Integer> above = new java.util.ArrayDeque<>();
        for (int level : levels) {
            while (!above.isEmpty() && above.peek() >= level) {
                above.pop();
            }
            above.push(level);
            out.add(above.size());
        }
        return out;
    }

    /** A built paragraph (tagged /P), not a heading. */
    /** What the engine makes of a single element that is not a table or list: H, P or Figure; else null. */
    private static String kindOf(JsonNode e, IObject o) {
        if (o instanceof SemanticHeading) {
            return "H";
        }
        if (o instanceof SemanticParagraph && e.path("type").asText().equals("P")) {
            return "P";
        }
        return o instanceof ImageChunk ? "Figure" : null;
    }

    /** Collects the text chunks reachable from a built element, the way the engine walks it. */
    private static void reach(IObject o, Set<TextChunk> out) {
        if (o instanceof TableBorder) {
            for (TableBorderRow row : ((TableBorder) o).getRows()) {
                for (TableBorderCell cell : row.getCells()) {
                    if (cell != null && cell.getContents() != null) {
                        cell.getContents().forEach(c -> reach(c, out));
                    }
                }
            }
        } else if (o instanceof PDFList) {
            for (ListItem item : ((PDFList) o).getListItems()) {
                reach(item, out);
                if (item.getContents() != null) {
                    item.getContents().forEach(c -> reach(c, out));
                }
            }
        } else if (o instanceof SemanticTextNode) {
            for (TextColumn col : ((SemanticTextNode) o).getColumns()) {
                for (TextLine line : col.getLines()) {
                    out.addAll(line.getTextChunks());
                }
            }
        } else if (o instanceof TextBlock) {
            for (TextLine line : ((TextBlock) o).getLines()) {
                out.addAll(line.getTextChunks());
            }
        }
    }

    // ---- building elements ---------------------------------------------------------------------------------

    private IObject buildTextElement(JsonNode e, String type, int index) {
        int page = e.get("page").asInt() - 1;
        BoundingBox box = bbox(e, page);
        PagePool pool = pools.get(page);
        switch (type) {
            case "H":
            case "P": {
                List<TextChunk> chunks = take(pool.texts, box);
                if (chunks.isEmpty()) {
                    report.add(emptyElement(e, type, index, pool, box));
                    return null;
                }
                SemanticParagraph paragraph = new SemanticParagraph(box, List.of(column(chunks)));
                if (type.equals("P")) {
                    return paragraph;
                }
                SemanticHeading heading = new SemanticHeading(paragraph);
                heading.setHeadingLevel(e.path("level").asInt(1));
                return heading;
            }
            case "Table": {
                if (e.path("cells").size() > 0) {
                    return buildTable(e, page, box, pool, index);
                }
                // Legacy path: no cells in the contract, reuse Accessure's own table.
                TableBorder table = bestOverlap(pool.tables, box);
                if (table == null) {
                    report.add("WARNING " + nr(index) + " Table: no cells given and Accessure found no table here, skipped");
                    return null;
                }
                report.add("WARNING " + nr(index) + " Table: no cells given, reused Accessure's own table");
                int headerRows = e.path("header_rows").asInt(1);
                for (TableBorderRow row : table.getRows()) {
                    for (TableBorderCell cell : row.getCells()) {
                        if (cell != null) {
                            cell.setSemanticType(row.getRowNumber() < headerRows
                                ? SemanticType.TABLE_HEADER : SemanticType.TABLE_CELL);
                        }
                    }
                }
                claimAllInside(pool.texts, table.getBoundingBox());
                return table;
            }
            case "L":
                return buildList(e, page, box, pool, index);
            default:
                report.add(nr(index) + ": unsupported type " + type);
                return null;
        }
    }

    /**
     * Builds a table from the reviewed grid. Every grid slot must point at its cell; a spanned cell fills
     * several slots with the same object (that is how the engine recognises spans). Each cell claims the
     * chunks whose centre lies in its bbox; text inside the table bbox but in no cell goes to the nearest
     * cell and is reported, so no table text silently becomes an Artifact.
     */
    private IObject buildTable(JsonNode e, int page, BoundingBox box, PagePool pool, int index) {
        boolean continues = e.path("continues").asBoolean(false);
        List<JsonNode> nodes = new ArrayList<>();
        List<TableGrid.Cell> specs = new ArrayList<>();
        for (JsonNode c : e.get("cells")) {
            nodes.add(c);
            specs.add(new TableGrid.Cell(c.get("row").asInt(), c.get("col").asInt(),
                c.path("row_span").asInt(1), c.path("col_span").asInt(1)));
        }
        TableGrid grid = TableGrid.plan(e.path("rows").asInt(), e.path("cols").asInt(),
            continues ? e.path("repeat_header_rows").asInt(0) : 0, specs);
        for (TableGrid.Message m : grid.messages) {
            report.add((m.warning() ? "WARNING " : "") + nr(index) + " Table: " + m.text());
        }
        if (!grid.valid) {
            return null;
        }
        int nRows = grid.rows;
        int nCols = grid.cols;
        int repeat = grid.repeat;
        TableBorderRow[] rows = new TableBorderRow[nRows];
        for (int r = 0; r < nRows; r++) {
            rows[r] = new TableBorderRow(r, nCols, nextId++);
        }
        // Cells claim their text in contract order, as the plan was made: a cell's bbox that overlaps an
        // earlier cell's gets only what the earlier one left.
        List<TableBorderCell> cells = new ArrayList<>();
        TableBorderCell[] built = new TableBorderCell[nodes.size()];
        Map<TableBorderCell, List<TextChunk>> cellChunks = new IdentityHashMap<>();
        int repeatedChunks = 0;
        for (int i = 0; i < nodes.size(); i++) {
            JsonNode c = nodes.get(i);
            TableGrid.Outcome o = grid.outcomes[i];
            BoundingBox cellBox = c.hasNonNull("bbox") ? bbox(c, page) : null;
            switch (o.fate()) {
                case REPEATED -> {
                    // A header row repeated on this continuation page: the first part's header row
                    // already labels these columns, so its text here is a pagination Artifact.
                    if (cellBox != null) {
                        List<TextChunk> repeated = take(pool.texts, cellBox);
                        pagination.addAll(repeated);
                        repeatedChunks += repeated.size();
                    }
                }
                case MERGED -> {
                    if (cellBox != null) {
                        cellChunks.get(built[o.owner()]).addAll(take(pool.texts, cellBox));
                    }
                }
                case PLACED -> {
                    TableBorderCell cell = new TableBorderCell(o.row(), o.col(), o.rowSpan(), o.colSpan(), nextId++);
                    String header = c.path("header").asText("");
                    cell.setSemanticType(header.isEmpty() || header.equals("null")
                        ? SemanticType.TABLE_CELL : SemanticType.TABLE_HEADER);
                    if (cellBox != null) {
                        cell.setBoundingBox(cellBox);
                    }
                    built[i] = cell;
                    cells.add(cell);
                    cellChunks.put(cell, cellBox == null ? new ArrayList<>() : take(pool.texts, cellBox));
                }
                case OUTSIDE -> {
                    // Skipped; its text is picked up below as stray table text.
                }
            }
        }
        // Every grid slot points at its cell (a spanned cell fills several slots with the same object);
        // slots nobody covered get an empty data cell, so every row is complete.
        for (int r = 0; r < nRows; r++) {
            for (int c = 0; c < nCols; c++) {
                int owner = grid.slots[r][c];
                if (owner >= 0) {
                    rows[r].getCells()[c] = built[owner];
                    continue;
                }
                TableBorderCell empty = new TableBorderCell(r, c, 1, 1, nextId++);
                empty.setSemanticType(SemanticType.TABLE_CELL);
                empty.setBoundingBox(new BoundingBox(page, box.getLeftX(), box.getBottomY(), box.getLeftX(), box.getBottomY()));
                empty.setContents(new ArrayList<>());
                rows[r].getCells()[c] = empty;
            }
        }
        int filled = grid.emptySlots();
        if (filled > 0) {
            report.add(nr(index) + " Table: " + count(filled, "empty grid slot") + " filled with empty TD");
        }
        // Stray text inside the table but in no cell goes to the nearest cell, and is reported. This runs
        // after pass 1, so text of later elements that lies inside the table bbox is not taken from them.
        postPass1.add(() -> {
            building = index;  // so claimedBy points at this table
            List<TextChunk> stray = take(pool.texts, box);
            stray.removeIf(t -> t.getValue().isBlank());  // whitespace chunks carry no content; not worth a warning
            for (TextChunk t : stray) {
                TableBorderCell nearest = null;
                double best = Double.MAX_VALUE;
                for (TableBorderCell cell : cells) {
                    if (cell.getBoundingBox() == null) {
                        continue;
                    }
                    double d = distance(t.getBoundingBox(), cell.getBoundingBox());
                    if (d < best) {
                        best = d;
                        nearest = cell;
                    }
                }
                if (nearest == null) {
                    // No cell has a bbox (e.g. a 1x1 proposal without geometry): the first cell takes it,
                    // so table text is never dropped.
                    nearest = cells.isEmpty() ? rows[0].getCells()[0] : cells.get(0);
                }
                cellChunks.computeIfAbsent(nearest, k -> new ArrayList<>()).add(t);
            }
            if (!stray.isEmpty()) {
                report.add("WARNING " + nr(index) + " Table: " + count(stray.size(), "text chunk")
                    + " inside the table but in no cell, assigned to the nearest cell: "
                    + preview(stray));
            }
            for (TableBorderCell cell : cellChunks.keySet()) {
                List<TextChunk> chunks = cellChunks.get(cell);
                List<IObject> contents = new ArrayList<>();
                if (!chunks.isEmpty()) {
                    contents.add(new SemanticParagraph(cell.getBoundingBox(), List.of(column(chunks))));
                }
                cell.setContents(contents);
            }
        });
        for (TableBorderRow row : rows) {
            BoundingBox rowBox = null;
            for (TableBorderCell cell : row.getCells()) {
                if (cell.getBoundingBox() != null && cell.getBoundingBox().getWidth() > 0) {
                    rowBox = rowBox == null ? new BoundingBox(cell.getBoundingBox()) : rowBox.union(cell.getBoundingBox());
                }
            }
            row.setBoundingBox(rowBox != null ? rowBox : new BoundingBox(box));
        }
        int headers = 0;
        for (TableBorderCell cell : cells) {
            headers += cell.isHeaderCell() ? 1 : 0;
        }
        if (repeat > 0) {
            report.add(nr(index) + " Table: " + count(repeat, "repeated header row") + " left as Artifact (pagination), "
                + count(repeatedChunks, "text chunk"));
        }
        if (headers == 0 && !continues) {
            report.add("WARNING " + nr(index) + " Table: no header cells (a reviewer must confirm this is a layout table or mark headers)");
        }
        report.add(nr(index) + " Table: " + nRows + "x" + nCols + ", " + cells.size() + " cells, " + headers + " header cells");
        return new TableBorder(box, rows, nRows, nCols);
    }

    /**
     * Builds a list from the reviewed items. Each item claims the chunks inside its bbox. The label
     * ("1.", "a)", a bullet) is found at the start of the item's first line and becomes Lbl; the engine
     * derives ListNumbering from the labels.
     */
    private IObject buildList(JsonNode e, int page, BoundingBox box, PagePool pool, int index) {
        JsonNode items = e.path("items");
        if (items.size() == 0 || !items.get(0).isObject()) {
            report.add("WARNING " + nr(index) + " L: no item bboxes given, skipped");
            return null;
        }
        PDFList list = new PDFList(nextId++);
        list.setBoundingBox(new BoundingBox(box));
        int labelled = 0;
        List<Integer> levels = new ArrayList<>();
        List<String> labels = new ArrayList<>();
        for (JsonNode it : items) {
            BoundingBox itemBox = bbox(it, page);
            List<TextChunk> chunks = take(pool.texts, itemBox);
            if (chunks.isEmpty()) {
                report.add("WARNING " + nr(index) + " L: item with no text inside its bbox, skipped: " + it.path("text").asText(""));
                continue;
            }
            ListItem item = new ListItem(itemBox, nextId++);
            for (TextLine line : column(chunks).getLines()) {
                item.add(line);
            }
            item.setContents(new ArrayList<>());
            String firstLine = item.getFirstLine().getValue();
            int labelLength = labelLength(firstLine);
            if (labelLength > 0) {
                item.setLabelLength(labelLength);
                labelled++;
            }
            list.add(item);
            levels.add(Math.max(0, it.path("level").asInt(0)));
            labels.add(labelLength > 0 ? firstLine.substring(0, labelLength).trim() : "");
        }
        listLevels.put(index, levels);
        listLabels.put(index, labels);
        // Stray text in the list bbox is checked after all elements are built: a list's bbox can span
        // columns and cover text that belongs to later elements, so it must not claim anything here.
        listChecks.add(new Object[] {index, page, box});
        if (list.getNumberOfListItems() == 0) {
            report.add("WARNING " + nr(index) + " L: no items left, skipped");
            return null;
        }
        report.add(nr(index) + " L: " + list.getNumberOfListItems() + " items, " + labelled + " with a label");
        return list;
    }

    /**
     * Leading bullet or enumerator plus following spaces, e.g. "• ", "1. ", "(a) ", "iv) ", "A.1. ", "2.1.0 ".
     * Enumerators and the ASCII-looking bullets (- * − – —) need whitespace after them, so "1.5 million",
     * "e.g. this" and "-5 °C" are text, not labels; typographic bullets (•, ◦, ▪ …) may touch the text.
     * Word's sub-bullet "o" (a Courier letter) needs whitespace after it. Word's Symbol and Wingdings
     * bullets often extract as private-use characters (U+F0B7 for the Symbol bullet, U+F0A7, U+F0D8 …):
     * those count as bullets too.
     * Levels after the first are digits ("A.1.", not "e.g."). A multi-level number without closing punctuation needs at least three levels ("2.1.0"), since
     * "1.5" is more likely a decimal than a section number.
     */
    private static final String ENUM = "(?:\\d{1,3}|[A-Za-z]|[ivxlcIVXLC]{1,6})";
    private static final java.util.regex.Pattern LABEL = java.util.regex.Pattern.compile(
        "^\\s*(?:[\\u2022\\u2023\\u25CF\\u25CB\\u25E6\\u25AA\\u25A0\\u2043\\u00B7"
            + "\\uF0A7\\uF0A8\\uF0B7\\uF06E\\uF071\\uF076\\uF0D8\\uF0E0\\uF0FC]"
            + "|(?:[\\u2013\\u2014\\u2212\\-o]|\\*+)(?=\\s)"
            + "|\\(?" + ENUM + "(?:\\.\\d{1,3})*[.)](?=\\s)"
            + "|\\d{1,3}(?:\\.\\d{1,3}){2,}(?=\\s))\\s*");

    static int labelLength(String firstLine) {
        java.util.regex.Matcher m = LABEL.matcher(firstLine);
        // A label must be followed by the item's text: "1." alone is not a labelled item.
        return m.find() && m.end() < firstLine.length() ? m.end() : 0;
    }

    private static double distance(BoundingBox a, BoundingBox b) {
        double dx = Math.max(0, Math.max(b.getLeftX() - a.getRightX(), a.getLeftX() - b.getRightX()));
        double dy = Math.max(0, Math.max(b.getBottomY() - a.getTopY(), a.getBottomY() - b.getTopY()));
        return Math.hypot(dx, dy);
    }

    /** An element as the review screen numbers it: from 1, where `elements` counts from 0. */
    private static String nr(int index) {
        return "#" + (index + 1);
    }

    private static String count(int n, String one) {
        return n + " " + one + (n == 1 ? "" : "s");
    }

    private static String preview(List<TextChunk> chunks) {
        StringBuilder sb = new StringBuilder();
        for (TextChunk t : chunks) {
            if (sb.length() > 60) {
                sb.append("...");
                break;
            }
            sb.append('"').append(t.getValue().strip()).append("\" ");
        }
        return sb.toString().strip();
    }

    private IObject buildFigure(JsonNode e, int index) {
        int page = e.get("page").asInt() - 1;
        BoundingBox box = bbox(e, page);
        PagePool pool = pools.get(page);

        List<StreamInfo> infos = new ArrayList<>();
        for (ImageChunk img : pool.images) {
            if (centreInside(img.getBoundingBox(), box)) {
                infos.addAll(img.getStreamInfos());
            }
        }
        for (TextChunk t : take(pool.texts, box)) { // e.g. axis labels of a chart: part of the figure
            infos.addAll(t.getStreamInfos());
            figureChunks.add(t);
        }
        PagePaints pagePaints = paints.computeIfAbsent(page, PagePaints::new);
        pagePaints.markTaken(claimedStreamInfos(page));
        infos.addAll(pagePaints.takeInside(box, TOL));

        ImageChunk figure = new ImageChunk(box);
        figure.getStreamInfos().addAll(infos);
        String alt = e.path("alt").asText("");
        report.add(nr(index) + " Figure: " + infos.size() + " content operators, alt " + (alt.isEmpty() ? "MISSING" : "set"));
        return alt.isEmpty() ? figure : new EnrichedImageChunk(figure, alt);
    }

    // ---- helpers -------------------------------------------------------------------------------------------

    private static BoundingBox bbox(JsonNode e, int page) {
        JsonNode b = e.get("bbox");
        return new BoundingBox(page, b.get(0).asDouble(), b.get(1).asDouble(), b.get(2).asDouble(), b.get(3).asDouble());
    }

    static boolean centreInside(BoundingBox inner, BoundingBox outer) {
        double cx = (inner.getLeftX() + inner.getRightX()) / 2;
        double cy = (inner.getBottomY() + inner.getTopY()) / 2;
        return cx >= outer.getLeftX() - TOL && cx <= outer.getRightX() + TOL
            && cy >= outer.getBottomY() - TOL && cy <= outer.getTopY() + TOL;
    }

    /**
     * Why an H/P found no unclaimed text in its bbox. Only a real loss is a WARNING: the reviewed element
     * has text but none is on the page there (e.g. the engine hid it, as it once did with footers).
     * Text already claimed by an earlier element (Docling proposed overlapping blocks) is tagged there.
     */
    private String emptyElement(JsonNode e, String type, int index, PagePool pool, BoundingBox box) {
        Set<Integer> owners = new java.util.TreeSet<>();
        for (TextChunk t : pool.texts) {
            if (claimed.contains(t) && !t.getValue().isBlank() && centreInside(t.getBoundingBox(), box)) {
                Integer owner = claimedBy.get(t);
                owners.add(owner == null ? -1 : owner);
            }
        }
        if (!owners.isEmpty()) {
            return nr(index) + " " + type + ": its text is already in "
                + String.join(", ", owners.stream().map(o -> o < 0 ? "another element" : nr(o)).toList()) + ", skipped";
        }
        if (e.path("text").asText("").isBlank()) {
            return nr(index) + " " + type + ": no text (none proposed, none in bbox), skipped";
        }
        return "WARNING " + nr(index) + " " + type + ": no text inside bbox, skipped: " + e.path("text").asText("");
    }

    /** Unclaimed, non-blank chunks whose centre is inside the box; marks them claimed. */
    private List<TextChunk> take(List<TextChunk> texts, BoundingBox box) {
        List<TextChunk> out = new ArrayList<>();
        for (TextChunk t : texts) {
            if (!claimed.contains(t) && centreInside(t.getBoundingBox(), box)) {
                claimed.add(t);
                claimedBy.put(t, building);
                out.add(t);
            }
        }
        return out;
    }

    private void claimAllInside(List<TextChunk> texts, BoundingBox box) {
        take(texts, box);
    }

    private List<StreamInfo> claimedStreamInfos(int page) {
        List<StreamInfo> out = new ArrayList<>();
        for (TextChunk t : pools.get(page).texts) {
            if (claimed.contains(t)) {
                out.addAll(t.getStreamInfos());
            }
        }
        return out;
    }

    /** Groups chunks into lines (top to bottom, left to right) inside one column. */
    /**
     * The chunks as lines, top to bottom. Lines are found from the chunks' heights, which puts a
     * bullet drawn a little lower than its text (another font) after the text: such a chunk, wholly
     * left of the rest of its line, is moved to the front so it is found as the item's label.
     * Nothing else moves: the tags' order becomes the content stream's order, and reordering other
     * chunks (a trailing space) changes the extracted text.
     */
    static TextColumn column(List<TextChunk> chunks) {
        List<TextChunk> sorted = new ArrayList<>(chunks);
        sorted.sort(Comparator.comparingDouble((TextChunk c) -> -centreY(c)).thenComparingDouble(c -> c.getBoundingBox().getLeftX()));
        TextColumn column = new TextColumn();
        List<TextChunk> line = null;
        double lineY = 0;
        for (TextChunk c : sorted) {
            double h = c.getBoundingBox().getHeight();
            if (line == null || Math.abs(centreY(c) - lineY) > h / 2) {
                if (line != null) {
                    column.add(lineOf(line));
                }
                line = new ArrayList<>();
                lineY = centreY(c);
            }
            line.add(c);
        }
        if (line != null) {
            column.add(lineOf(line));
        }
        return column;
    }

    private static TextLine lineOf(List<TextChunk> chunks) {
        TextChunk first = null;
        for (TextChunk c : chunks) {
            if (!c.getValue().isBlank() && (first == null || c.getBoundingBox().getLeftX() < first.getBoundingBox().getLeftX())) {
                first = c;
            }
        }
        if (first != null && first != chunks.get(0)) {
            double right = first.getBoundingBox().getRightX();
            boolean apart = true;
            for (TextChunk c : chunks) {
                if (c != first && !c.getValue().isBlank() && c.getBoundingBox().getLeftX() < right) {
                    apart = false;
                }
            }
            if (apart) {
                chunks.remove(first);
                chunks.add(0, first);
            }
        }
        TextLine line = new TextLine();
        chunks.forEach(line::add);
        return line;
    }

    private static double centreY(TextChunk c) {
        return (c.getBoundingBox().getBottomY() + c.getBoundingBox().getTopY()) / 2;
    }

    private static <T extends IObject> T bestOverlap(List<T> candidates, BoundingBox box) {
        T best = null;
        double bestArea = 0;
        for (T c : candidates) {
            BoundingBox cross = BoundingBox.cross(c.getBoundingBox(), box);
            double area = cross == null ? 0 : Math.max(0, cross.getWidth()) * Math.max(0, cross.getHeight());
            if (area > bestArea) {
                bestArea = area;
                best = c;
            }
        }
        return best;
    }
}
