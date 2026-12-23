# Contributing

Thanks for helping. For anything bigger than a small fix, please open an issue first.

You don't need to write code. Reports from people who use a screen reader, or who fix PDFs for a living,
are just as useful.

## Set up

You need [uv](https://docs.astral.sh/uv/), Node.js 22 and a Java 21 (or later) JDK.

```bash
cd backend && uv sync && uv run python -m pdf_accessibility_review setup
cd ../frontend && corepack enable && pnpm install && pnpm build
cd ../backend && uv run python -m pdf_accessibility_review serve
```

## Checks

```bash
cd backend && uv run python ../scripts/quality_gate.py --skip-pipeline   # lint, tests, Java writer
cd frontend && pnpm typecheck && pnpm test && pnpm e2e                   # the review UI
```

If you change how PDFs are read, tagged or exported, run the gate without `--skip-pipeline` too. It tags
the sample PDFs and checks the results with veraPDF. CI doesn't do that.

On a pull request, the check named `gate` has to pass. It sums up all the others.

## Rules

- **Never change what is on the page.** An exported PDF looks the same as the original and has the same text.
- **Say what could not be done.** Content that is skipped without a word is lost for someone who can't see it.
- **Don't call a PDF "accessible" or "compliant" because the machine checks passed.** A person has to judge
  the reading order, the alternative text and the headings.
- The review UI has to work with a keyboard and a screen reader. The browser tests check part of that.
- Use only documents you made or that anyone may share, in tests and in issues.
- New dependencies need a permissive licence (not GPL or AGPL) and a good reason. That includes AI models.

Contributions are released under the [Apache License 2.0](LICENSE).
