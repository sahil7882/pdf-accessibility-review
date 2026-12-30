# PDF Accessibility Review

Free, open-source PDF accessibility remediation that runs on your own computer. It proposes the tags
for an untagged PDF (headings, reading order, lists, tables), and you review them in your browser. It
then saves a tagged copy that looks exactly like the original, and checks it against PDF/UA-1 with
veraPDF.

![The review workbench: reading order on the left, a course syllabus with numbered boxes in the middle, and on the right the selected chart, which still needs alternative text](https://raw.githubusercontent.com/sahil7882/pdf-accessibility-review/main/docs/screenshots/review-workbench.png)

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and nothing else: it brings its
own Python, and `setup` downloads veraPDF and, if your computer has none, Java.

```bash
uv tool install --python 3.12 --torch-backend cpu pdf-accessibility-review
pdf-accessibility-review setup
pdf-accessibility-review serve
```

`serve` opens the review in your browser. If something doesn't work, `pdf-accessibility-review doctor`
says what is missing. The first PDF takes longer, because the layout models are downloaded once.

Windows, Linux, or a Mac with Apple silicon and macOS 15 or later. Allow a few GB of disk space.

## More

- [Guide: how to tag a PDF without Acrobat](https://github.com/sahil7882/pdf-accessibility-review/blob/main/docs/guides/tag-a-pdf-without-acrobat.md)
- [Usage](https://github.com/sahil7882/pdf-accessibility-review#command-line-and-scripting)
- [Documentation](https://github.com/sahil7882/pdf-accessibility-review#documentation)
- [Report a problem](https://github.com/sahil7882/pdf-accessibility-review/issues)
