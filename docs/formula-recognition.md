# Formula recognition: which models we can use

Status, December 2026: steps 1 and 2 of the plan below are built. The review UI suggests LaTeX with
TexTeller on this computer and shows it next to the page for the reviewer to accept, edit or discard
(`pdf_accessibility_review/formulas.py`, the "Formula" panel in the inspector). For documents with many
unreadable formulas the reviewer can also have the model read all of them in the background, or
leave them out (the "Unreadable formulas" card; see the rule below). The rest is analysis: what
we measured, which models and services we could use, what each would need on the user's computer,
and the design we propose.

## The problem

Born-digital PDFs of science and engineering material are full of display formulas. Today the
detector finds a formula's *box*. It often gets no usable *text* for it: the PDF stores math as
glyphs from symbol fonts, so the extracted text is empty or unreadable. The reviewer then has to turn
the formula into a figure and type a description by hand (the `formula-as-text` and `formula-unreadable` review notes in
[architecture.md](architecture.md)).

A formula-recognition model can read the formula image and suggest LaTeX. From LaTeX we can show
the reviewer a rendered preview next to the original, and derive the alternative text a screen
reader speaks (or MathML for PDF/UA-2 later).

**Rule:** the model only *suggests*. A person compares the suggestion with the page and accepts,
edits or rejects it. Wrong math read aloud is worse than no math, and "machine checks passed"
never means "accessible".

A book can have thousands of formulas, and checking each one is not always possible. So the
reviewer may choose, for all unreadable formulas at once, to use the model's readings without
checking each. That is a decision a person makes and the tool records: the edits log says so,
every such formula carries a "read by the model, not checked" note until someone checks it, and
the export (its report and the PDF's metadata) counts how many went out unchecked. The other bulk
choice is to leave them out as decoration, also counted. Nothing is ever applied silently.

## What we measured

We ran each model on CPU (Windows 11, Python 3.14, no GPU). The test set was a 690-page physics
textbook: 8 pages spread across the book, 54 display formulas. 18 of those were graded by hand
against the printed page. One crop (a matrix cut in half by the layout box) is a detection error,
not a recognition one, so 17 are scored.

| Model | Correct (of 17) | Nearly right | Wrong | CPU time per formula |
|---|---|---|---|---|
| **TexTeller** (0.3B) | **16** | 0 | 1 (`\vec` read as `\bar`) | about 4.0 s |
| pix2text-mfr 1.5 (ONNX) | 12 | 1 (correct math inside empty table cells) | 4 (two outputs were garbage; α read as *a*) | about 2.5 s |
| CodeFormulaV2 (Docling's built-in enrichment) | 11 | 2 (malformed `\hbar{^}{2}`) | 4 (ψ read as μ, matrix entries lost, neighbouring prose mixed in) | about 7.1 s |

What the numbers mean:

- **TexTeller was clearly the most accurate.** It also ignored stray prose that the layout box had
  caught around a formula, which the other two copied into their output. Every model also returns
  the equation number (for example `(4.97)`); we strip that.
- **CodeFormulaV2 is the easiest to switch on** (one Docling option), but it is the slowest. It runs
  inside detection, so it slows every page, and it mixes in neighbouring prose more often.
- **Speed matters at book scale.** The whole textbook has about 3,850 formulas: roughly 4.3 hours
  with TexTeller, 2.6 with pix2text-mfr and 7.5 with CodeFormulaV2 on this CPU. So recognition has
  to be **on demand** (the formula the reviewer is looking at, or one page at a time in the
  background), never a blocking step during upload.
- Eighteen formulas from one book is a small sample. It is enough to rank the models; it is not an
  accuracy claim.

## Open-source models

All of these run locally, so the document never leaves the computer.

| Model | Code / weights licence | Download | Runs on our stack (Python 3.14) | Verdict |
|---|---|---|---|---|
| [TexTeller](https://github.com/OleehyO/TexTeller) | Apache-2.0 / Apache-2.0 | about 1.2 GB | Yes. The weights load with our own `transformers`; see the note below | **Recommended** |
| [pix2text-mfr](https://huggingface.co/breezedeus/pix2text-mfr-1.5) | MIT / MIT | about 115 MB (ONNX) | Yes, with `onnxruntime` + `optimum` | **Lightweight option** for slow or small machines |
| [CodeFormulaV2](https://huggingface.co/docling-project/CodeFormulaV2) | MIT / CDLA-Permissive-2.0 | 0.3B parameters | Yes, already a Docling option | Fallback; slow, less accurate |
| [UniMERNet](https://github.com/opendatalab/UniMERNet) | Apache-2.0 / Apache-2.0 | 441 MB (tiny) to 1.3 GB (base) | Not tried | Strong published scores; worth a later bake-off |
| [PP-FormulaNet](https://www.paddleocr.ai/) (PaddleOCR) | Apache-2.0 / not confirmed | about 250 MB (S) | **No**: PaddlePaddle has no Python 3.14 wheels yet | Revisit when wheels exist |
| [granite-docling-258M](https://huggingface.co/ibm-granite/granite-docling-258M) | Apache-2.0 / Apache-2.0 | about 0.5 GB | Not tried | Whole-page model; no published formula accuracy found |
| [pix2tex / LaTeX-OCR](https://github.com/lukas-blecher/LaTeX-OCR) | MIT / MIT | about 100 MB | **No**: fails on current PyTorch | Not maintained enough |

Excluded because of their licence (permissive only): Texify and Surya (GPL family), and Nougat
(the weights are CC-BY-NC).

**Note on TexTeller.** Its pip package pins an old `transformers` (4.47) and pulls in a web UI and
a serving framework we don't need. We would not depend on the package. Its weights load directly with
the `transformers` version our backend already uses (we checked: 298 M parameters, loaded
offline), so we only need its short image preprocessing and decoding step, under its Apache-2.0
licence with attribution.

## Cloud APIs (Claude, Gemini, OpenAI, Mathpix)

Large vision models read formula images well. Mathpix is a commercial service built for exactly
this. We **did not test any of them**: testing means sending document images to a third party,
and we don't do that with real documents without the owner's consent.

They are offered only as an **opt-in, bring-your-own-key** option, because they break the tool's
main promise that documents stay on this computer. How it is built (Settings, then "Ask <model>"
in the inspector or "Which model reads them?" for a whole document):

- **Off until you turn it on.** You choose the provider, model and key in Settings and turn it on
  there, next to a notice saying what is sent where. That is the consent for every document. While
  it is on, the top bar says "AI on · page crops can go to …" instead of "Local only".
- **Send the least possible:** only the cropped image of the one formula being read, with a fixed
  instruction. Never the PDF, the page, or the surrounding text.
- **Your own key**, kept in the operating system's keychain. It is never written into the
  reviewed document, the exported PDF, the logs or the repository.
- **Same review rule as the local model:** one formula at a time is a suggestion with a
  side-by-side preview. A whole-document pass is applied as "read by the model, not checked", and
  the export counts it as unchecked until a person confirms it.
- **One reader behind a single interface** (`image -> LaTeX`), each provider through its official
  SDK. An OpenAI-compatible endpoint also covers a vision model you run yourself (Ollama,
  LM Studio, llama.cpp, vLLM), which keeps everything on your machine or network.

| Provider | What to use | Notes |
|---|---|---|
| Anthropic Claude | Messages API with an image block (base64 PNG of the crop), default model `claude-opus-5-5`; `claude-haiku-5-5` as a cheaper choice | *Built.* Asks for LaTeX only (`NONE` when there is no math), effort `low`, server-side refusal fallbacks where the model supports them |
| Google Gemini | Gemini API with image input | *Built.* The same instruction |
| OpenAI and OpenAI-compatible | Chat Completions with the crop as a `data:` URL | *Built.* The same instruction; for local servers too |
| Mathpix | Mathpix image-to-LaTeX API | Not built. Purpose-built and accurate. Paid; read its data-retention terms |

**Rough cost:** a formula crop is a small image. Roughly 100–300 input tokens of image, a short
instruction and 50–150 output tokens. At Anthropic's list prices in November 2026 that is about
$0.003 per formula with Claude Opus 5.5, or about $12 for the whole 3,850-formula textbook. With
Claude Haiku 5.5 it is well under $1. Check the provider's current pricing page before relying on
these figures.

Every institution must decide for itself whether sending content to a provider is allowed.
Accessibility offices often handle material under copyright, student data or exam content.

## What a user needs

### Local model (recommended)

| | Minimum | Recommended |
|---|---|---|
| CPU | 4 cores, x86-64 or ARM64 | 8 cores or more |
| RAM | 8 GB (pix2text-mfr) | 16 GB (TexTeller next to Docling) |
| Disk | +150 MB (pix2text-mfr) | +1.5 GB (TexTeller and its cache) |
| GPU | Not needed | Optional; a CUDA GPU makes recognition much faster |
| Time | about 2.5 s per formula | about 4 s per formula on CPU |

The models download once, from Hugging Face, the first time recognition is used. After that they
load from the local cache without contacting Hugging Face. They would ship as an
optional install extra (for example `uv sync --extra formulas`), so
users who never see math don't download them.

### Cloud API (opt-in)

- An account and an API key with the chosen provider, saved in Settings (or a vision model served
  by Ollama, LM Studio, llama.cpp or vLLM, which needs no key).
- Network access to the provider from the reviewer's computer.
- Permission from the document's owner, or under the institution's policy, to send formula
  images to that provider.

## Proposed plan

1. **A local recogniser behind one interface** (`image -> LaTeX suggestion`). *Built* for
   TexTeller, on demand from the inspector ("Suggest LaTeX"). Still to do: pix2text-mfr as the
   light choice, a background pass per page, and a cache so each formula is read only once.
2. *Built.* **Review UI:** the formula crop next to the rendered LaTeX (KaTeX, MIT), with an editable LaTeX
   field and accept / edit / reject buttons. An accepted formula keeps its LaTeX in the reviewed
   document.
3. **Spoken alternative text from LaTeX**, generated with a speech library (for example Speech
   Rule Engine, Apache-2.0). The reviewer sees and can edit the text before export. Later, PDF/UA-2
   can carry MathML.
4. *Built* for Claude, Gemini, OpenAI and OpenAI-compatible endpoints. **Cloud and self-hosted
   readers** follow the consent and key rules above. Mathpix is not built.
5. **A wider bake-off** (UniMERNet, granite-docling, PP-FormulaNet once Python 3.14 wheels exist)
   on a formula set we can publish, so anyone can re-run the comparison.
