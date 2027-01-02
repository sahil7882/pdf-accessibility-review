"""Document and job state for the local server: SQLite for status, one folder per document.

    DATA/
      jobs.sqlite
      documents/<id>/original.pdf     the upload, never modified
                     with-text.pdf    the same pages with recognised text, if any were scanned
                     blocks.json      Docling proposals (detect), and the recognised lines
                     fonts.json       font report on the original, if veraPDF is available
                     reviewed.json    the contract; the reviewer's edits are saved here
                     export/          writer work files and final.pdf
                     processing.lock  held by the process that is processing it

Every process (API threads, the model worker) opens its own connection; SQLite serialises writes.

Windows refuses to replace or remove a file while another program has it open (a download, a virus
scanner). A save waits a moment for it. A deleted document leaves the list at once; files that can't be
removed yet are removed later, at the latest at the next start. Only documents that were deleted are
ever cleaned up, not every folder the database doesn't know: a lost database must not cost the files.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from pdf_accessibility_review import logs
from pdf_accessibility_review.overview import Row

log = logs.get("store")

MAX_UPLOAD = 200 * 1024 * 1024  # bytes

# Processing: queued (-> recognising, for scanned pages) -> detecting -> proposing -> fonts -> ready | failed
PROCESSING_DONE = {"ready", "failed"}
# Export: none -> exporting -> exported | export_failed
EXPORT_DONE = {"none", "exported", "export_failed"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    pages INTEGER,
    status TEXT NOT NULL,
    error TEXT,
    export_status TEXT NOT NULL DEFAULT 'none',
    export_result TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
)
"""
# Deleted documents whose files are not all gone yet.
_DELETED = "CREATE TABLE IF NOT EXISTS deleted (id TEXT PRIMARY KEY)"

# While another program has a file open: at most so many seconds between tries (short, to meet the gap
# between two reads; irregular, not to keep step with a program that reads at a steady rhythm), and how
# long to go on.
_STEP = 0.02
_PATIENCE = 2.0
_LATER = 5.0  # seconds between tries to remove what is left of a deleted document
_LATER_FOR = 600.0


_UPDATABLE = {"name", "pages", "status", "error", "export_status", "export_result"}


@dataclass
class Document:
    id: str
    name: str
    pages: int | None
    status: str
    error: str | None
    export_status: str
    export_result: dict | None
    created: float
    updated: float

    def to_dict(self) -> dict:
        return asdict(self)


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "jobs.sqlite"
        (self.data_dir / "documents").mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute(_SCHEMA)
            db.execute(_DELETED)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def folder(self, doc_id: str) -> Path:
        return self.data_dir / "documents" / doc_id

    def original(self, doc_id: str) -> Path:
        return self.folder(doc_id) / "original.pdf"

    def pages(self, doc_id: str) -> Path:
        """The PDF to read the pages' text from: the original, or for scanned pages a copy with
        the recognised text on them."""
        with_text = self.folder(doc_id) / "with-text.pdf"
        return with_text if with_text.exists() else self.original(doc_id)

    def create(self, name: str, pdf_bytes: bytes) -> Document:
        doc_id = uuid.uuid4().hex
        self.folder(doc_id).mkdir(parents=True)
        self.original(doc_id).write_bytes(pdf_bytes)
        now = time.time()
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO documents (id, name, status, created, updated) VALUES (?, ?, ?, ?, ?)",
                (doc_id, name, "queued", now, now),
            )
        return self.get(doc_id)

    def get(self, doc_id: str) -> Document | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
        return _row(row) if row else None

    def list(self) -> list[Document]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM documents ORDER BY created DESC"
            ).fetchall()
        return [_row(r) for r in rows]

    def update(self, doc_id: str, **fields) -> None:
        unknown = set(fields) - _UPDATABLE
        if unknown:
            raise ValueError(f"not updatable: {sorted(unknown)}")
        if "export_result" in fields and fields["export_result"] is not None:
            fields["export_result"] = json.dumps(fields["export_result"])
        fields["updated"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in fields)
        with closing(self._connect()) as db, db:
            db.execute(
                f"UPDATE documents SET {cols} WHERE id = ?", (*fields.values(), doc_id)
            )

    def find_same(self, pdf_bytes: bytes) -> Document | None:
        """The newest document made from exactly this file, if there is one."""
        for doc in self.list():
            path = self.original(doc.id)
            if (
                path.exists()
                and path.stat().st_size == len(pdf_bytes)
                and path.read_bytes() == pdf_bytes
            ):
                return doc
        return None

    def claim(self, doc_id: str) -> bool:
        """Take a queued document for processing. False when it is gone or already taken."""
        with closing(self._connect()) as db, db:
            changed = db.execute(
                "UPDATE documents SET status = 'detecting', updated = ? "
                "WHERE id = ? AND status = 'queued'",
                (time.time(), doc_id),
            )
        return changed.rowcount == 1

    def claim_export(self, doc_id: str) -> bool:
        """Mark a document as being exported. False when it is already: of two requests at the same
        moment, one gets it."""
        with closing(self._connect()) as db, db:
            changed = db.execute(
                "UPDATE documents SET export_status = 'exporting', export_result = NULL, "
                "updated = ? WHERE id = ? AND status = 'ready' "
                "AND export_status != 'exporting'",
                (time.time(), doc_id),
            )
        return changed.rowcount == 1

    def drop_queued(self, doc_id: str) -> bool:
        """Delete a document nobody has started to process. False when someone has."""
        with closing(self._connect()) as db, db:
            gone = db.execute(
                "DELETE FROM documents WHERE id = ? AND status = 'queued'", (doc_id,)
            )
            if gone.rowcount == 1:
                db.execute("INSERT OR IGNORE INTO deleted VALUES (?)", (doc_id,))
        if gone.rowcount == 1:
            self._remove_files(doc_id)
        return gone.rowcount == 1

    @contextmanager
    def processing(self, doc_id: str) -> Iterator[bool]:
        """Hold the document while it is processed. Yields False when another process holds it.
        The operating system lets go when the holder ends, however it ends."""
        with (self.folder(doc_id) / "processing.lock").open("a+b") as f:
            if not _lock(f):
                yield False
                return
            try:
                yield True
            finally:
                _unlock(f)

    def overview_row(self, doc: Document) -> Row:
        return Row(
            name=doc.name,
            status=doc.status,
            pages=doc.pages,
            error=doc.error,
            export_status=doc.export_status,
            export_result=doc.export_result or {},
            changed=doc.updated,
            reviewed=self.read_json(doc.id, "reviewed.json")
            if doc.status == "ready"
            else None,
        )

    def delete(self, doc_id: str) -> None:
        """Remove the document and every file it has (privacy: nothing is left behind). Files that
        another program has open go as soon as it lets go of them."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            db.execute("INSERT OR IGNORE INTO deleted VALUES (?)", (doc_id,))
        self._remove_files(doc_id)

    def _remove_files(self, doc_id: str) -> None:
        end = time.monotonic() + _PATIENCE
        while not self._removed(doc_id):
            if time.monotonic() > end:
                break
            time.sleep(random.uniform(0.001, _STEP))
        else:
            return
        log.warning("%s: deleted, but a file is still open: removed later", doc_id)
        threading.Thread(
            target=self._remove_later,
            args=(doc_id,),
            name="pdf-review-delete",
            daemon=True,
        ).start()

    def _remove_later(self, doc_id: str) -> None:
        end = time.monotonic() + _LATER_FOR
        while time.monotonic() < end:
            time.sleep(_LATER)
            if self._removed(doc_id):
                log.info("%s: the files left are removed now", doc_id)
                return

    def _removed(self, doc_id: str) -> bool:
        """Remove what is left of a deleted document. Whether nothing is."""
        folder = self.folder(doc_id)
        shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            return False
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM deleted WHERE id = ?", (doc_id,))
        return True

    def remove_deleted(self) -> None:
        """Files of deleted documents that were still open when the app was closed."""
        with closing(self._connect()) as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM deleted")]
        for doc_id in ids:
            if not self._removed(doc_id):
                log.warning("%s: deleted, but its files can't be removed", doc_id)

    def read_json(self, doc_id: str, name: str) -> dict | None:
        path = self.folder(doc_id) / name
        if not path.exists():
            return None
        return json.loads(_patiently(lambda: path.read_text(encoding="utf-8")))

    def version(self, doc_id: str, name: str) -> str | None:
        """A tag for the file's content (an HTTP ETag): it changes when the content does, so
        a save can tell whether someone else saved in between."""
        path = self.folder(doc_id) / name
        if not path.exists():
            return None
        return f'"{hashlib.sha256(_patiently(path.read_bytes)).hexdigest()[:32]}"'

    def write_json(self, doc_id: str, name: str, data: dict) -> None:
        path = self.folder(doc_id) / name
        # A name of its own: two threads may save the same file.
        tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(
                json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8"
            )
            # Readers never see a half-written file.
            _patiently(lambda: tmp.replace(path))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise


def without_folder(message: str, folder: Path) -> str:
    """An error message without the document's folder: the file's name says enough, and the path
    holds the user's name, which must not be in a file people share."""
    for path in {str(folder), str(folder.resolve())}:
        # Python quotes a path in some errors, with every backslash twice.
        for said in (path.replace("\\", "\\\\"), path, path.replace("\\", "/")):
            for end in ("\\\\", "\\", "/", ""):
                message = message.replace(said + end, "")
    return message


_files = threading.Lock()  # reading a file and replacing one: one at a time


def _patiently[T](do: Callable[[], T]) -> T:
    """`do`, which opens or replaces a file, not at the same time as another thread's, and tried
    again for a moment while another program has the file open."""
    end = time.monotonic() + _PATIENCE
    while True:
        try:
            with _files:
                return do()
        except PermissionError:
            if time.monotonic() > end:
                raise
        time.sleep(random.uniform(0.001, _STEP))


if sys.platform == "win32":
    import msvcrt

    def _lock(f) -> bool:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(f) -> bool:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_UN)


def _row(row: sqlite3.Row) -> Document:
    d = dict(row)
    d["export_result"] = json.loads(d["export_result"]) if d["export_result"] else None
    return Document(**d)
