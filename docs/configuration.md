# Configuration and logs

The UI sets each document's title and language. Everything else is set when you start `serve`:

| Setting | How | Default |
|---|---|---|
| Port | `--port N` | a random free port on 127.0.0.1 |
| Where documents and logs are kept | `--data-dir DIR` or `PDF_REVIEW_DATA_DIR` | `%LOCALAPPDATA%\pdf-accessibility-review` (Windows), `~/Library/Application Support/pdf-accessibility-review` (macOS), `$XDG_DATA_HOME/pdf-accessibility-review` (Linux) |
| Open the browser | `--no-browser` to only print the link | opens it |
| Show the log in the terminal | `--verbose` | log files only |
| Language of documents that don't state one | `--lang de-DE` or `PDF_REVIEW_LANG` | `en-US` |
| The built UI | `PDF_REVIEW_UI_DIR` | `frontend/dist` |
| veraPDF | `PDF_REVIEW_VERAPDF` (its launcher or its command-line jar) | the one `setup` downloaded, then `PATH` |
| Java 21 or later, for the tag writer and veraPDF | `PDF_REVIEW_JAVA` (the `java` program) | the one `setup` downloaded, then `PATH` |
| Accessure jar, compiled writer | `PDF_REVIEW_ACCESSURE`, `PDF_REVIEW_WRITER_CLASSES` | `tools/accessure/`, `writer/build` |
| Model cache (Docling, TexTeller) | Hugging Face's `HF_HOME`; `HF_HUB_OFFLINE=1` to never go online, not even to download a missing model | `~/.cache/huggingface` |

These are the defaults in a copy of the repository. An installed package has the UI and the compiled
writer inside, and keeps downloaded tools in `tools/` in the data folder.

`pdf-accessibility-review setup` downloads the tagging engine (Accessure) and veraPDF, and a Java
runtime (Eclipse Temurin) only when the computer has no Java 21 or later. Each comes from its own
publisher, at a fixed version, and is checked against a known checksum. Running it again keeps what
is already there. `pdf-accessibility-review doctor` says what works and what is missing.

A document's language comes from the PDF when it states one. Otherwise the default above is
used, and the review asks you to confirm it before export.

Fixed for now: uploads are limited to 200 MB, validation is PDF/UA-1, and scanned pages are
refused rather than OCRed.

**Logs** are written to `logs/` in the data folder: `server.log` (the API) and `worker.log`
(detection), each rotating at 2 MB with 3 old files kept. They record each document's stages
with timings, export results and full tracebacks for failures. Documents appear by id only:
file names, page text, alt text, LaTeX and the access token are never logged. When something
fails, these files are what to look at, and what to attach to a bug report.
