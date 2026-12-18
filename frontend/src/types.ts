// The reviewed-document contract, as docs/architecture.md describes it. Boxes are
// [x0, y0, x1, y1] in points in *displayed page space*: the page as shown (its /Rotate applied),
// origin at the bottom-left of the visible page, y up. Pages are 1-based.

export type BBox = [number, number, number, number];

export type ElementType = "H" | "P" | "L" | "Table" | "Figure";

export interface ReviewFlag {
  code: string;
  level: "confirm" | "decide";
  message: string;
}

export interface ListItem {
  bbox: BBox;
  text: string;
}

export interface TableCell {
  row: number;
  col: number;
  row_span: number;
  col_span: number;
  bbox: BBox | null;
  header: "column" | "row" | null;
  text: string;
}

export interface Element {
  type: ElementType;
  page: number;
  bbox: BBox;
  text?: string;
  level?: number;
  alt?: string;
  items?: ListItem[];
  rows?: number;
  cols?: number;
  cells?: TableCell[];
  continues?: boolean;
  repeat_header_rows?: number;
  review?: ReviewFlag[];
  /** A reviewer checked this element (attestation; the writer ignores it). */
  confirmed?: boolean;
  /** The formula in this box as LaTeX, accepted by the reviewer (the writer ignores it). */
  latex?: string;
}

/** A model's reading of a formula box: a suggestion until the reviewer accepts it. */
export interface FormulaSuggestion {
  latex: string;
  model: string;
  /** The crop the model read, as a data: URL, for the side-by-side check. */
  image: string;
}

export interface Artifact {
  kind: string;
  page: number;
  bbox: BBox;
  text: string;
  group?: string;
  pages?: number[];
  review?: ReviewFlag[];
}

export interface Reviewed {
  source: string;
  title: string;
  lang: string;
  /** Where `lang` came from: the PDF itself, a default nobody has checked yet, or a person. */
  lang_from?: "pdf" | "default" | "set";
  edits: string[];
  dropped: { type: string; page: number; text: string }[];
  elements: Element[];
  artifacts: Artifact[];
}

export type Status = "queued" | "detecting" | "proposing" | "fonts" | "ready" | "failed";
export type ExportStatus = "none" | "exporting" | "exported" | "export_failed";

export interface ExportResult {
  machine_checks_passed?: boolean;
  ua1_failed?: Record<string, string>;
  fidelity_problems?: string[];
  fidelity_notes?: string[];
  writer_warnings?: string[];
  text_left_as_artifact?: number | null;
  merged?: string[];
  /** The reviewer's attestation at export: counts, not a verdict. */
  review?: { elements: number; checked: number; figures_without_alt: number; tables_without_headers: number };
  /** Whether those counts were written into the PDF's XMP metadata, or why not. */
  attestation_embedded?: boolean;
  attestation_skipped?: string | null;
  report?: string[];
  error?: string;
}

export interface DocumentInfo {
  id: string;
  name: string;
  pages: number | null;
  status: Status;
  error: string | null;
  export_status: ExportStatus;
  export_result: ExportResult | null;
  created: number;
  updated: number;
}
