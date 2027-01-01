// The reviewed-document contract, as docs/architecture.md describes it. Boxes are
// [x0, y0, x1, y1] in points in *displayed page space*: the page as shown (its /Rotate applied),
// origin at the bottom-left of the visible page, y up. Pages are 1-based.

export type BBox = [number, number, number, number];

export type ElementType = "H" | "P" | "L" | "Table" | "Figure";

/** What a paragraph, a figure (Formula) or a list (TOC) is exported as when it is more than that. */
export type Role = "Caption" | "Note" | "BlockQuote" | "Code" | "Formula" | "TOC";
/** The tags one box can be changed between. */
export type BoxTag = "H" | "P" | "Figure" | Exclude<Role, "TOC">;

export interface ReviewFlag {
  code: string;
  level: "confirm" | "decide";
  message: string;
}

export interface ListItem {
  bbox: BBox;
  text: string;
  /** Depth in a nested list: 0 (or absent) is the outer list, 1 a list inside the item before. */
  level?: number;
}

export interface TableCell {
  row: number;
  col: number;
  row_span: number;
  col_span: number;
  bbox: BBox | null;
  header: "column" | "row" | null;
  text: string;
  /** For a header cell with nothing in it: the header it stands for (written as alt text). */
  header_text?: string;
}

export interface Element {
  type: ElementType;
  /** Only on a P (Caption, Note, BlockQuote, Code), a Figure (Formula) or an L (TOC, a table of
   * contents): the tag it gets. */
  role?: Role;
  /** Its language, only when that is not the document's (a language tag: "fr", "de-DE"). */
  lang?: string;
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
  /** A P or Table that belongs to the list item before it (the last item of the list before it,
   * past other such blocks): read inside that item. */
  in_item?: boolean;
  repeat_header_rows?: number;
  /** Form fields the reviewer put here, by their position in the page's annotations. */
  fields?: number[];
  review?: ReviewFlag[];
  /** A reviewer checked this element (attestation; the writer ignores it). */
  confirmed?: boolean;
  /** The formula in this box as LaTeX, accepted by the reviewer (the writer ignores it). */
  latex?: string;
}

/** A model's reading of a formula box: a suggestion until the reviewer accepts it. */
/** The AI provider's suggestion for a figure's alt text. Nothing is stored until the reviewer uses it. */
export interface AltSuggestion {
  alt: string;
  /** A chart's or diagram's longer description; "" for other figures. */
  details: string;
  /** The model thinks the figure conveys nothing. */
  decorative: boolean;
  model: string;
  /** The crop the model saw, as a data: URL. */
  image: string;
}

export interface FormulaSuggestion {
  latex: string;
  model: string;
  /** The crop the model read, as a data: URL, for the side-by-side check. */
  image: string;
}

export interface Artifact {
  /** "decorative": an image the reviewer marked as conveying nothing; otherwise furniture. */
  kind: string;
  page: number;
  bbox: BBox;
  text: string;
  /** A decorative image's alt text, if it had any when it was marked. */
  alt?: string;
  group?: string;
  pages?: number[];
  review?: ReviewFlag[];
}

export interface Reviewed {
  source: string;
  title: string;
  lang: string;
  /** Where `lang` came from: the PDF itself, a default or the document's own words (nobody has
   * checked either yet), or a person. */
  lang_from?: "pdf" | "default" | "text" | "set";
  /** Only for an original that is already tagged: tag it again from the elements, keep its own
   * tags, or null while nobody has decided. Absent for an untagged original. */
  tags_choice?: TagsChoice | null;
  /** Where the elements came from: the layout model, or the original's own tags (repair). */
  elements_from?: ElementSource;
  /** An original's own bookmarks: kept (null/absent, "keep") or replaced by ones built from the
   * headings ("headings"). Without any, bookmarks are always built from the headings. */
  bookmarks?: BookmarksChoice | null;
  /** The reviewer's descriptions of links, by page and position in the page's annotations. The
   * others are described by their own words at export. */
  links?: LinkText[];
  /** The reviewer's names for form fields, and questions for groups of buttons (on the first one).
   * The others get the suggested name at export, counted as not checked. */
  fields?: FieldText[];
  /** Lines of text a model read on scanned pages. They go into the export as invisible text. */
  recognised?: RecognisedLine[];
  /** For formulas whose characters don't read as text, decided for all at once. */
  formulas_choice?: FormulasChoice | null;
  /** How many such formulas the reviewer left out as decoration. */
  formulas_left_out?: number;
  /** Text the reviewer gave characters with no Unicode meaning, written into their fonts'
   * Unicode maps at export. */
  characters?: CharacterText[];
  edits: string[];
  dropped: { type: string; page: number; text: string }[];
  elements: Element[];
  artifacts: Artifact[];
}

export interface RecognisedLine {
  page: number;
  bbox: BBox;
  text: string;
  score?: number;
  /** Marks that are hardly text: not in the export. */
  left_out?: boolean;
  /** A person compared it with the page. */
  checked?: boolean;
  /** What the model had read, once a person changed the text. */
  read?: string;
  /** What the model read the second time, where that differs: look here first. */
  other?: string;
}

export type TagsChoice = "retag" | "repair" | "keep";
export type BookmarksChoice = "keep" | "headings";

export interface LinkText {
  page: number;
  index: number;
  text: string;
}

export interface FieldText {
  page: number;
  index: number;
  name?: string;
  question?: string;
}

/** A field of a fillable form, with the name and place export gives it by itself. */
export interface FormField {
  page: number;
  index: number;
  kind: "text" | "checkbox" | "radio" | "dropdown" | "list" | "button" | "signature";
  name: string;
  /** Where the name comes from: the PDF, its text for screen readers, a button's caption, or the
   * words next to it. */
  name_from: "pdf" | "spoken" | "caption" | "page" | "";
  required: boolean;
  read_only: boolean;
  flag: "no-name" | "same-name" | null;
  /** For buttons that answer one question: the first of them, and the question. */
  group: { page: number; index: number; question: string; question_from: string } | null;
  /** Every box it is shown in, and the element of the saved review it is read with. */
  places: {
    page: number;
    index: number;
    bbox: BBox;
    element: number | null;
    cell: [number, number] | null;
    item: number | null;
    inside: boolean;
  }[];
}

export interface DocumentFields {
  fields: FormField[];
  /** Digital signatures: any change to the file makes them invalid. */
  signed: number;
  /** A second copy of the form that some viewers use: removed at export, or kept ("partial"). */
  xfa: "copy" | "partial" | null;
}

/** A link of the original: the words it covers, how export describes it, and where it leads. */
export interface DocumentLink {
  page: number;
  index: number;
  /** Displayed page space; a link that wraps has one box per line. */
  bboxes: BBox[];
  text: string;
  description: string;
  kind: "web" | "email" | "page" | "other";
  target: string;
  /** Why the description deserves a look. */
  flag: "no-text" | "generic" | "address" | "differs" | null;
}

export interface DocumentLinks {
  links: DocumentLink[];
  /** Web and email addresses in the text that are not links. */
  plain: { page: number; text: string }[];
}

export type CheckResult = "ok" | "problem" | "na";

/** Something only a person can judge, and what the reviewer recorded for it. */
export interface PersonCheck {
  key: string;
  title: string;
  about: string;
  result: CheckResult | null;
  note: string;
  at: number | null;
  /** Recorded before the review last changed. */
  outdated: boolean;
}

export interface DocumentChecks {
  reviewer: string;
  checks: PersonCheck[];
}

/** The original's bookmarks (outline items at every level) and its page count. */
export interface OriginalBookmarks {
  original: number;
  pages: number;
}

/** A character (font, character code) and the text the reviewer says it stands for. */
export interface CharacterText {
  font: string;
  code: number;
  text: string;
}
export type ElementSource = "detected" | "tags";
export type FormulasChoice = "manual" | "model" | "leave_out";

/** One formula read in a background pass: LaTeX, or why the model could not be shown the box. */
export interface FormulaRead {
  page: number;
  bbox: BBox;
  latex?: string;
  error?: string;
}

/** A background pass of the formula model over many boxes (backend formula_reads.py). */
export type FormulaReader = "local" | "ai";

export interface FormulaPass {
  state: "running" | "done" | "cancelled" | "failed" | "stopped";
  total: number;
  done: number;
  failed: number;
  model: string;
  /** "local": the formula model on this computer; "ai": the provider turned on in Settings. */
  reader?: FormulaReader;
  error: string | null;
  seconds_per_formula: number | null;
  since: number;
  results: FormulaRead[];
}

/** What a review can start from (backend GET …/proposal/{source}). */
export interface Proposal {
  elements: Element[];
  artifacts: Artifact[];
  /** What could not be carried over from the original's tags, in plain words. */
  notes: string[];
}

/** What the original's own tags look like (backend existing_tags.py), checked before review. */
export interface ExistingTags {
  tagged: boolean;
  marked: boolean;
  claims_pdfua: string | null;
  creator: string | null;
  producer: string | null;
  pages: number;
  /** Characters on the pages: in tagged content, marked as decoration, or neither. */
  coverage: {
    tagged: number;
    artifact: number;
    untagged: number;
    tagged_percent: number;
    artifact_percent: number;
    untagged_percent: number;
  };
  elements: number;
  types: Record<string, number>;
  headings: number;
  figures: number;
  figures_without_alt: number;
  tables: number;
  lists: number;
  custom_types: string[];
  truncated: boolean;
  /** PDF/UA-1 rules the original fails, {rule: description}; null when not checked. */
  ua1_failed: Record<string, string> | null;
}

export type Status = "queued" | "recognising" | "detecting" | "proposing" | "fonts" | "ready" | "failed";
export type ExportStatus = "none" | "exporting" | "exported" | "export_failed";

/** One kind of font problem in the original PDF (backend fonts.py). Tagging cannot fix these. */
export interface FontProblem {
  kind: "unicode" | "not_embedded" | "font_data" | "auto_fixed";
  severity: string; // "blocks reading", "fails PDF/UA", "fixed at export"
  title: string;
  fonts: string[]; // names as in the file, subset prefix included
  font_info: Record<string, string>; // name -> what the font is
  rules: string[];
  pages: number[];
  where: string;
  occurrences: number;
  glyphs: number; // characters affected (unicode problems only)
  explanation: string;
  action: string;
}

/** A character with no Unicode meaning, drawn in page content (backend fonts.Character). */
export interface FontCharacter {
  font: string;
  code: number;
  pages: number[];
  uses: number;
  /** The glyph drawn on its own (PNG data URL); null when it is blank or could not be drawn. */
  image: string | null;
  /** It was drawn, and nothing is visible. */
  blank?: boolean;
  /** False when this tool can't address the font's character codes; `reason` says why. */
  fixable: boolean;
  reason: string | null;
}

/** The font report, checked by veraPDF on the original before review. */
export type FontReport =
  | { available: false; reason: string }
  | {
      available: true;
      problems: FontProblem[];
      expected_rules: string[];
      truncated: boolean;
      /** Absent in reports made before characters were listed. */
      characters?: FontCharacter[];
    };

export interface ExportResult {
  machine_checks_passed?: boolean;
  ua1_failed?: Record<string, string>;
  fidelity_problems?: string[];
  fidelity_notes?: string[];
  writer_warnings?: string[];
  text_left_as_artifact?: number | null;
  merged?: string[];
  /** The reviewer's attestation at export: counts, not a verdict. */
  review?: {
    elements: number;
    checked: number;
    figures_without_alt: number;
    tables_without_headers: number;
    /** Formulas whose alt text a model wrote in a bulk pass and no person checked. */
    formulas_model_unchecked?: number;
    formulas_left_out?: number;
    /** Images the reviewer marked as decorative. */
    figures_decorative?: number;
    characters_given_text?: number;
    /** Lines read from scanned pages, and those nobody compared with the page. */
    recognised_lines?: number;
    recognised_unchecked?: number;
    empty_header_cells?: number;
  };
  /** Header texts written for empty header cells, and those that could not be. */
  header_texts_written?: number;
  header_texts_skipped?: string[];
  /** The reviewer's character texts written into fonts' Unicode maps, and those that weren't. */
  characters_mapped?: number;
  characters_skipped?: string[];
  /** Lists given nested lists from their items' levels (one line each), and lists left flat. */
  lists_nested?: string[];
  lists_nested_skipped?: string[];
  /** Complex tables whose cells were linked to their header cells (Headers/IDs), one line each. */
  headers_linked?: string[];
  /** Captions, notes, quotes, code and formulas given their tag, a line per kind; and those not. */
  semantic_tags?: string[];
  semantic_tags_skipped?: string[];
  /** Elements marked as in another language than the document, a line per language; and those not. */
  languages?: string[];
  languages_skipped?: string[];
  /** What was done with the bookmarks: built from the headings or the original's kept. */
  bookmarks?: string[];
  /** How the links are described, and descriptions that could not be written. */
  links?: string[];
  links_skipped?: string[];
  /** How the fields of a form are named and placed, and what could not be done. */
  fields?: string[];
  fields_skipped?: string[];
  /** Paragraphs and tables put into the list item before them, and those left where they were. */
  blocks_in_items?: string[];
  blocks_in_items_skipped?: string[];
  /** The original's replacement texts (ActualText) put back after re-tagging. */
  actualtext_restored?: number;
  actualtext_skipped?: string[];
  /** Whether those counts were written into the PDF's XMP metadata. */
  attestation_embedded?: boolean;
  /** In a file that claims PDF/A: the XMP schemas given the description PDF/A requires. */
  xmp_schemas_described?: string[];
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
  /** How much of the review is done; null until the document is ready. */
  review?: { elements: number; checked: number } | null;
  created: number;
  updated: number;
}

export type AiProviderId = "anthropic" | "openai" | "gemini" | "openai_compatible";

/** One provider in the AI settings. `has_key` says whether a key is in the keychain; the key itself
 * never comes back from the server. */
export interface AiProvider {
  id: AiProviderId;
  name: string;
  model: string;
  default_model: string;
  base_url: string;
  /** Requests sent at a time in a pass (set for the OpenAI-compatible endpoint). */
  parallel: number;
  needs_base_url: boolean;
  key_optional: boolean;
  has_key: boolean;
  /** Where requests go, in plain words ("Anthropic", "the endpoint you enter"). */
  destination: string;
  leaves_machine: boolean;
  /** A key and page crops would go over plain http to another machine. */
  unencrypted: boolean;
}

export interface AiSettings {
  enabled: boolean;
  enabled_at: number | null;
  provider: AiProviderId | null;
  /** AI is on and its provider is not on this computer. */
  leaves_machine: boolean;
  keychain: { available: boolean; name: string };
  providers: AiProvider[];
}

/** What the tool knows about an open model served by an endpoint. */
export interface ModelPreset {
  family: string;
  /** The licence of the model's weights. */
  licence: string;
  /** A licence restriction to know before using it. */
  warning: string | null;
  /** False: it transcribes text and formulas but can't describe figures. */
  figures: boolean;
}

export interface AiModel {
  id: string;
  label: string;
  /** Whether the model reads images, when the provider says. */
  images: boolean | null;
  preset: ModelPreset | null;
}

export type AiModels = { ok: true; models: AiModel[] } | { ok: false; message: string };

export interface AiSettingsChange {
  enabled?: boolean;
  provider?: AiProviderId | null;
  providers?: Partial<Record<AiProviderId, { model?: string; base_url?: string; parallel?: number }>>;
}

/** Whether a document's proposals were made by an older version and a refresh would change them. */
export interface RefreshCheck {
  outdated: boolean;
  reasons: string[];
  /** Saved edit lines a refresh would replace. */
  edits: number;
  /** After a refresh: blocks given the page's text. */
  filled?: number;
}
