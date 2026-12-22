"""Document and job state for the local server: SQLite for status, one folder per document.

    DATA/
      jobs.sqlite
      documents/<id>/original.pdf     the upload, never modified
                     blocks.json      Docling proposals (detect)
                     fonts.json       font report on the original, if veraPDF is available
                     reviewed.json    the contract; the reviewer's edits are saved here
                     export/          writer work files and final.pdf

Every process (API threads, the model worker) opens its own connection; SQLite serialises writes.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

# Processing: queued -> detecting -> proposing -> fonts -> ready | failed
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

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def folder(self, doc_id: str) -> Path:
        return self.data_dir / "documents" / doc_id

    def original(self, doc_id: str) -> Path:
        return self.folder(doc_id) / "original.pdf"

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

    def delete(self, doc_id: str) -> None:
        """Remove the document and every file it has (privacy: nothing is left behind)."""
        shutil.rmtree(self.folder(doc_id), ignore_errors=True)
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

    def read_json(self, doc_id: str, name: str) -> dict | None:
        path = self.folder(doc_id) / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def version(self, doc_id: str, name: str) -> str | None:
        """A tag for the file's content (an HTTP ETag): it changes when the content does, so
        a save can tell whether someone else saved in between."""
        path = self.folder(doc_id) / name
        if not path.exists():
            return None
        return f'"{hashlib.sha256(path.read_bytes()).hexdigest()[:32]}"'

    def write_json(self, doc_id: str, name: str, data: dict) -> None:
        path = self.folder(doc_id) / name
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # readers never see a half-written file


def _row(row: sqlite3.Row) -> Document:
    d = dict(row)
    d["export_result"] = json.loads(d["export_result"]) if d["export_result"] else None
    return Document(**d)
