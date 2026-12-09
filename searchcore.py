"""SQLite document storage and bounded FTS5 queries."""

from collections.abc import Iterable
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

MAX_DOCUMENTS = 256
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_CORPUS_BYTES = 8 * 1024 * 1024
MAX_ENTRIES = 4096
APP_ID = 0x4F534543
TOKEN = re.compile(r"[^\W_]+")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
START = "\x01"
END = "\x02"

SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    rowid INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    fingerprint TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS document_fts USING fts5(
    title, body, content='documents', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS document_insert AFTER INSERT ON documents BEGIN
    INSERT INTO document_fts (rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS document_update AFTER UPDATE ON documents BEGIN
    INSERT INTO document_fts (document_fts, rowid, title, body)
        VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO document_fts (rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS document_delete AFTER DELETE ON documents BEGIN
    INSERT INTO document_fts (document_fts, rowid, title, body)
        VALUES ('delete', old.rowid, old.title, old.body);
END;
PRAGMA application_id = 1330857283;
PRAGMA user_version = 1;
COMMIT;
"""


@dataclass(frozen=True)
class Document:
    slug: str
    title: str
    body: str
    fingerprint: str


def connect(path: str | Path, read_only: bool = False, *, must_exist: bool = False) -> sqlite3.Connection:
    existing = read_only or must_exist
    if existing and path == ":memory:":
        raise ValueError("Opening an existing index needs a database file.")
    mode = "ro" if read_only else "rw"
    location = Path(path).resolve().as_uri() + f"?mode={mode}" if existing else str(path)
    connection = sqlite3.connect(location, uri=existing, timeout=3)
    connection.row_factory = sqlite3.Row
    try:
        stored_id = connection.execute("PRAGMA application_id").fetchone()[0]
        if stored_id == APP_ID:
            if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("This index was created with a different schema version.")
        elif existing or stored_id != 0 or connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
        ).fetchone():
            raise ValueError("The database is not an OfficeSearch index.")
        else:
            connection.executescript(SCHEMA)
    except BaseException:
        connection.close()
        raise
    return connection


def text_document(slug: str, raw: bytes) -> Document:
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"{slug} exceeds the 64 KiB document limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{slug} is not UTF-8.") from error
    text = CONTROL.sub("\ufffd", text)
    title = Path(slug).stem.replace("-", " ").replace("_", " ")
    for line in text.splitlines():
        if line.strip():
            if line.startswith("# ") and line[2:].strip():
                title = line[2:].strip()[:160]
            break
    return Document(slug, title, text, hashlib.sha256(raw).hexdigest())


def source_documents(source: Path) -> Iterable[Document]:
    def raise_walk_error(error: OSError) -> None:
        raise error

    count, total_bytes, scanned = 0, 0, 0
    for parent, directories, names in os.walk(source, onerror=raise_walk_error, followlinks=False):
        scanned += len(directories) + len(names)
        if scanned > MAX_ENTRIES:
            raise ValueError("The source tree exceeds 4,096 entries.")
        directory = Path(parent)
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(".") and not (directory / name).is_symlink()
            and not (directory / name).is_junction()
        )
        for name in sorted(names):
            path = directory / name
            if (
                name.startswith(".")
                or path.suffix.lower() not in {".md", ".txt"}
                or path.is_symlink()
                or not path.is_file()
            ):
                continue
            slug = path.relative_to(source).as_posix()
            if len(slug) > 240 or CONTROL.search(slug) or any(c in slug for c in "\r\n\t"):
                raise ValueError("Document paths must fit in 240 characters and contain no control characters.")
            count += 1
            if count > MAX_DOCUMENTS:
                raise ValueError("Index at most 256 Markdown or text documents.")
            with path.open("rb") as stream:
                raw = stream.read(MAX_DOCUMENT_BYTES + 1)
            total_bytes += len(raw)
            if total_bytes > MAX_CORPUS_BYTES:
                raise ValueError("The source exceeds the 8 MiB document limit.")
            yield text_document(slug, raw)


def replace_documents(
    connection: sqlite3.Connection, source: str, documents: Iterable[Document]
) -> dict[str, int]:
    incoming = {doc.slug: doc for doc in documents}
    result = dict(added=0, updated=0, unchanged=0, removed=0, documents=len(incoming))
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        previous_source = connection.execute(
            "SELECT value FROM settings WHERE key = 'source'"
        ).fetchone()
        if previous_source is not None and previous_source[0] != source:
            raise ValueError("Use a separate database for a different source directory.")
        old = dict(connection.execute("SELECT slug, fingerprint FROM documents"))
        for doc in incoming.values():
            previous = old.get(doc.slug)
            if previous == doc.fingerprint:
                result["unchanged"] += 1
                continue
            result["updated" if previous is not None else "added"] += 1
            connection.execute(
                """
                INSERT INTO documents (slug, title, body, fingerprint) VALUES (?, ?, ?, ?)
                ON CONFLICT (slug) DO UPDATE SET
                    title = excluded.title, body = excluded.body, fingerprint = excluded.fingerprint
                """,
                (doc.slug, doc.title, doc.body, doc.fingerprint),
            )
        missing = old.keys() - incoming.keys()
        connection.executemany("DELETE FROM documents WHERE slug = ?", [(slug,) for slug in missing])
        result["removed"] = len(missing)
        connection.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('source', ?)", (source,)
        )
    return result


def index_directory(connection: sqlite3.Connection, source: str | Path) -> dict[str, int]:
    directory = Path(source).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("Choose a directory containing Markdown or text documents.")
    return replace_documents(connection, str(directory), source_documents(directory))


def document_count(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT count(*) FROM documents").fetchone()[0]


def verify_index(connection: sqlite3.Connection) -> dict[str, int | bool]:
    """Cross-check FTS posting lists with their authoritative content."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        result = connection.execute("PRAGMA quick_check(1)").fetchone()[0]
        if result != "ok":
            raise ValueError("SQLite page integrity check failed.")
        connection.execute("INSERT INTO document_fts(document_fts, rank) VALUES ('integrity-check', 1)")
        return {"documents": document_count(connection), "consistent": True}
    finally:
        connection.rollback()


def get_document(connection: sqlite3.Connection, id: str) -> dict[str, str] | None:
    if not 1 <= len(id) <= 240 or CONTROL.search(id):
        raise ValueError("Provide a valid document ID.")
    row = connection.execute(
        "SELECT slug AS id, title, body FROM documents WHERE slug = ?", (id,)
    ).fetchone()
    return dict(row) if row else None


def match_expression(query: str) -> str:
    if not 1 <= len(query.strip()) <= 180 or CONTROL.search(query):
        raise ValueError("Enter a search from 1 to 180 characters.")
    groups = unicodedata.normalize("NFC", query).split('"')
    if len(groups) % 2 == 0:
        raise ValueError("Close the quoted phrase before searching.")
    clauses = []
    for position, group in enumerate(groups):
        words = TOKEN.findall(group)
        if position % 2:
            if not words:
                raise ValueError("A quoted phrase needs at least one word.")
            clauses.append('"' + " ".join(words) + '"')
        else:
            clauses.extend('"' + word + '"' for word in words)
    if not 1 <= len(clauses) <= 24:
        raise ValueError("Use 1 to 24 terms or phrases.")
    return " AND ".join(clauses)


def snippet_segments(text: str) -> list[dict[str, str | bool]]:
    parts = []
    cursor = 0
    for match in re.finditer(START + r"(.*?)" + END, text, re.DOTALL):
        if match.start() > cursor:
            parts.append({"text": text[cursor:match.start()], "marked": False})
        parts.append({"text": match[1], "marked": True})
        cursor = match.end()
    if cursor < len(text):
        parts.append({"text": text[cursor:], "marked": False})
    return parts


def search(connection: sqlite3.Connection, query: str, limit: int = 12) -> dict:
    if type(limit) is not int or not 1 <= limit <= 24:
        raise ValueError("Return between 1 and 24 documents.")
    match = match_expression(query)
    rows = connection.execute(
        """
        SELECT documents.slug AS id, documents.title,
               bm25(document_fts, 6.0, 1.0) AS score,
               snippet(document_fts, -1, ?, ?, ' … ', 28) AS excerpt
        FROM document_fts JOIN documents ON documents.rowid = document_fts.rowid
        WHERE document_fts MATCH ? ORDER BY score, id LIMIT ?
        """,
        (START, END, match, MAX_DOCUMENTS),
    ).fetchall()
    results = [
        {"id": row["id"], "title": row["title"], "score": row["score"],
         "snippet": snippet_segments(row["excerpt"])}
        for row in rows[:limit]
    ]
    return {"query": query, "count": len(rows), "results": results}
