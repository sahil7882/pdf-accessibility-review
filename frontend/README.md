# Review UI

The browser interface of PDF Accessibility Review. It is built to static files that the local server
(`python -m pdf_accessibility_review serve`) serves on 127.0.0.1; it makes no third-party requests. Design
notes are in [`docs/architecture.md`](../docs/architecture.md#review-ui-frontend).

Requirements: Node 22 and pnpm (`corepack enable`; the version is pinned in `package.json`).

```bash
pnpm install --frozen-lockfile
pnpm build        # -> dist/, served by `serve`
```

## Developing

Run the API and the Vite dev server side by side. The dev server proxies `/api` and adds the
access token, so open the Vite URL rather than the server's link:

```bash
# terminal 1, from backend/: prints a link ending in ?token=<TOKEN>
uv run python -m pdf_accessibility_review serve --port 8765 --no-browser

# terminal 2, from frontend/
PDF_REVIEW_TOKEN=<TOKEN> pnpm dev          # PowerShell: $env:PDF_REVIEW_TOKEN="<TOKEN>"; pnpm dev
```

`PDF_REVIEW_API` changes the API address (default `http://127.0.0.1:8765`).

## Tests

```bash
pnpm typecheck
pnpm test         # Vitest: coordinates, store commands and undo, pdf.js cross-check on the fixture
pnpm exec playwright install chromium   # once
pnpm e2e          # Playwright on the production build with a mocked API (formula model included), axe, keyboard, 300 boxes
```

`pnpm screens` saves a screenshot of every UI state (documents, review, formulas, export, narrow screen) to
`screenshots/` (gitignored), from a mocked API and the public samples in `spikes/samples/`. Use it
to review visual changes.

Fonts (Archivo Black, Instrument Serif, Plus Jakarta Sans, JetBrains Mono; OFL-1.1, and KaTeX's
math fonts, MIT) are bundled as files, never inlined as `data:` URIs, because the CSP allows fonts
only from the app's own origin. KaTeX renders formula suggestions and is a separate chunk, loaded
only when a formula is shown.

The end-to-end tests attach the server's real Content-Security-Policy (read from
`backend/src/pdf_accessibility_review/server/app.py`) and fail on any CSP violation.

`tests/fixtures/layout.pdf` and `layout.reviewed.json` are synthetic: an ordinary page, a
`/Rotate 90` page and an offset-MediaBox page, with the structure the real pipeline proposed.
Regenerate them after a change to detection or the contract (from `backend/`):

```bash
uv run python ../frontend/tests/fixtures/make_fixtures.py
```

Their fonts are not embedded, so an export of the fixture reports veraPDF rule 7.21.4.1-1. That
is expected.

`tests/fixtures/formula-crop.png` is a synthetic formula (a² + b² = c²) cropped by the backend's
`formulas.crop`, for the screenshot harness.
