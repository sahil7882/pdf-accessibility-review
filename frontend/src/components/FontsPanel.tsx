import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { pagesText } from "../review";
import { useReview } from "../store";
import type { CharacterText, FontCharacter, FontProblem, FontReport } from "../types";

/** Font problems in the original that tagging cannot fix, found by veraPDF before the review.
 * They are the author's to fix (re-export the source); the export will fail these rules. */
export function FontsPanel({ docId, report }: { docId: string; report: FontReport | null | "missing" }) {
  const problems = report && report !== "missing" && report.available ? report.problems : [];
  const blocking = problems.filter((p) => p.kind !== "auto_fixed");
  const [open, setOpen] = useState(blocking.length > 0);
  useEffect(() => setOpen(blocking.length > 0), [docId, blocking.length]);
  return (
    <section className="card" aria-labelledby="fonts-heading">
      <h2 id="fonts-heading" className="card-head-button">
        <button type="button" aria-expanded={open} aria-controls="fonts-body" onClick={() => setOpen(!open)}>
          <span className="section-title">
            Fonts{" "}
            {blocking.length > 0 && (
              <span className="count-pill">
                {blocking.length}
                <span className="visually-hidden"> problem{blocking.length === 1 ? "" : "s"}</span>
              </span>
            )}
          </span>
          <ChevronDown className={open ? "rotate" : ""} aria-hidden="true" />
        </button>
      </h2>
      <div id="fonts-body" className="card-body stack-sm fold" hidden={!open}>
        <FontsBody report={report} problems={problems} blocking={blocking.length} />
      </div>
    </section>
  );
}

function FontsBody(props: { report: FontReport | null | "missing"; problems: FontProblem[]; blocking: number }) {
  const { report, problems, blocking } = props;
  if (report === null) return <p className="empty-line">Loading the font report…</p>;
  if (report === "missing") return <p className="empty-line">No font report for this document.</p>;
  if (!report.available)
    return <p className="empty-line">Fonts were not checked: {report.reason}</p>;
  if (problems.length === 0) return <p className="empty-line">No font problems found.</p>;
  return (
    <>
      <p className="hint small">
        {blocking
          ? `${blocking === 1 ? "A problem" : `${blocking} problems`} in the original's fonts. Tags cannot fix ${blocking === 1 ? "it" : "them"}: the exported file will fail ${blocking === 1 ? "this PDF/UA rule" : "these PDF/UA rules"} until the source is exported again.${report.characters?.some((c) => c.fixable) ? " The exception: characters you give a text below." : ""}`
          : "Only font problems that the export fixes automatically."}
      </p>
      <ul className="font-list">
        {problems.map((p) => (
          <FontItem key={p.kind} problem={p} characters={p.kind === "unicode" ? (report.characters ?? []) : []} />
        ))}
      </ul>
      {report.truncated && <p className="small">veraPDF listed only part of the failures; counts are lower bounds.</p>}
    </>
  );
}

const TONE: Record<FontProblem["kind"], string> = {
  unicode: "pill-danger",
  not_embedded: "pill-warn",
  font_data: "pill-warn",
  auto_fixed: "pill-ok",
};

/** One line per typeface: subsets of the same face ("ABCDEF+Arial", "GHIJKL+Arial") read as one. */
function faces(p: FontProblem): { face: string; subsets: number; info: string }[] {
  const byFace = new Map<string, string[]>();
  for (const name of p.fonts) {
    const face = name.replace(/^[A-Z]{6}\+/, "");
    byFace.set(face, [...(byFace.get(face) ?? []), name]);
  }
  return [...byFace].map(([face, names]) => ({ face, subsets: names.length, info: p.font_info[names[0]] ?? "" }));
}

function FontItem({ problem: p, characters }: { problem: FontProblem; characters: FontCharacter[] }) {
  const count =
    p.kind === "unicode"
      ? `${p.glyphs} character${p.glyphs === 1 ? "" : "s"}`
      : `${p.occurrences} use${p.occurrences === 1 ? "" : "s"}`;
  return (
    <li className="font-item">
      <p className="font-title">
        <span className={`pill ${TONE[p.kind]}`}>{p.severity}</span> <strong>{p.title}</strong>
      </p>
      <ul className="font-faces">
        {faces(p).map((f) => (
          <li key={f.face}>
            <span className="mono-small strong">{f.face}</span>
            {f.subsets > 1 && <span className="mono-small"> ({f.subsets} subsets)</span>}
            {f.info && <span className="small"> · {f.info}</span>}
          </li>
        ))}
      </ul>
      <p className="mono-small">
        {p.pages.length ? pagesText(p.pages) : "pages unknown"} · {p.where} · {count}
      </p>
      <p className="small">{p.explanation}</p>
      {p.kind !== "auto_fixed" && (
        <p className="small">
          <strong>What to do:</strong> {p.action}
        </p>
      )}
      {characters.length > 0 && <CharacterTexts characters={characters} />}
    </li>
  );
}

const SHOWN = 40; // characters listed before "Show all"
const NONE: CharacterText[] = []; // stable, so the store selector does not re-render forever

/** One row per character with no Unicode meaning: how it is drawn, and the text the reviewer
 * says it stands for. Written into the font's Unicode map at export; empty means not given. */
function CharacterTexts({ characters }: { characters: FontCharacter[] }) {
  const given = useReview((s) => s.reviewed?.characters ?? NONE);
  const setText = useReview((s) => s.setCharacterText);
  const [all, setAll] = useState(false);
  const textOf = (c: FontCharacter) => given.find((g) => g.font === c.font && g.code === c.code)?.text ?? "";
  const fixable = characters.filter((c) => c.fixable);
  const done = fixable.filter((c) => textOf(c)).length;
  const shown = all ? characters : characters.slice(0, SHOWN);
  return (
    <div className="stack-sm">
      <h3 className="small strong" id="characters-heading">
        Give each character its text
      </h3>
      <p className="hint small" id="characters-hint">
        Type what each character stands for, as a reader should hear it: for example "fi" for a
        ligature, "⎡" for part of a tall bracket, "→" for an arrow, a space for a blank one. Leave it
        empty when you are not sure: the export then still fails this rule for that character.
      </p>
      <p className="mono-small" role="status">
        {done} of {fixable.length} character{fixable.length === 1 ? "" : "s"} given a text
      </p>
      <ul className="char-list" aria-labelledby="characters-heading">
        {shown.map((c, i) => (
          <CharacterRow key={`${c.font}|${c.code}`} index={i} character={c} text={textOf(c)} onCommit={setText} />
        ))}
      </ul>
      {characters.length > SHOWN && (
        <button type="button" className="btn btn-light btn-sm" onClick={() => setAll(!all)}>
          {all ? `Show the first ${SHOWN}` : `Show all ${characters.length} characters`}
        </button>
      )}
    </div>
  );
}

function CharacterRow(props: {
  index: number;
  character: FontCharacter;
  text: string;
  onCommit: (font: string, code: number, text: string) => void;
}) {
  const { character: c, text, onCommit } = props;
  const [draft, setDraft] = useState(text);
  useEffect(() => setDraft(text), [text]);
  const face = c.font.replace(/^[A-Z]{6}\+/, "");
  const id = `character-${props.index}`;
  // Trimmed, except that only spaces mean a space (for a character that draws nothing).
  const commit = () => onCommit(c.font, c.code, draft.trim() || (draft ? " " : ""));
  const where = `${c.pages.length ? pagesText(c.pages) : "pages unknown"} · ${c.uses} use${c.uses === 1 ? "" : "s"}`;
  return (
    <li className="char-row">
      <span className="char-glyph">
        {c.image ? (
          <img src={c.image} alt={`How character ${c.code} of ${face} is drawn`} />
        ) : c.blank ? (
          <span className="mono-small" title="This character draws nothing visible">
            blank
          </span>
        ) : (
          <span className="mono-small" title="This character could not be drawn here. Look at it on the page.">
            none
          </span>
        )}
      </span>
      <span className="char-field">
        <label htmlFor={id} className="mono-small">
          Character {c.code} of {face}
        </label>
        {c.fixable ? (
          <input
            id={id}
            className="char-input"
            value={draft}
            maxLength={32}
            aria-describedby={`${id}-where characters-hint`}
            onChange={(e) => setDraft(e.target.value.replace(/[\u0000\ufeff\ufffe]/g, ""))}
            onBlur={commit}
            onKeyDown={(e) => e.key === "Enter" && commit()}
          />
        ) : (
          <span className="small" id={id}>
            Can't be given a text here: {c.reason}.
          </span>
        )}
        <span className="mono-small" id={`${id}-where`}>
          {where}
        </span>
      </span>
    </li>
  );
}

/** Loads the report once per document; "missing" when the server has none (older documents). */
export function useFontReport(docId: string): FontReport | null | "missing" {
  const [report, setReport] = useState<FontReport | null | "missing">(null);
  useEffect(() => {
    let live = true;
    setReport(null);
    api.fonts(docId).then(
      (r) => live && setReport(r),
      () => live && setReport("missing"),
    );
    return () => {
      live = false;
    };
  }, [docId]);
  return report;
}
