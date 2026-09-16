"""Local, traceable knowledge retrieval for the SAP MM-IV proof of concept.

The module intentionally keeps the retrieval surface small: Markdown documents
are loaded into SQLite FTS5, metadata is filtered before matching, and BM25 is
used only to rank the already eligible documents.  No embeddings or network
calls are involved.
"""

from __future__ import annotations

import ast
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KB_ROOT = PROJECT_ROOT / "kb"
UNKNOWN_VALUES = {
    "",
    "não determinado",
    "nao determinado",
    "não informado",
    "nao informado",
    "não confirmado",
    "nao confirmado",
    "not determined",
    "unknown",
    "none",
    "null",
}


def _normalise_part(value: Any) -> str:
    """Normalise a key part without changing its business meaning."""

    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value).strip().casefold()


def _is_unknown_part(value: Any) -> bool:
    normalized = _normalise_part(value)
    return normalized in UNKNOWN_VALUES or "[verificar" in normalized


def _parse_frontmatter_value(value: str) -> Any:
    value = value.strip()
    if not value:
        return ""

    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(value)
        except (ValueError, SyntaxError, TypeError, json.JSONDecodeError):
            continue
        if isinstance(parsed, (dict, list, tuple, int, float, bool)) or parsed is None:
            return parsed

    if value.startswith("[") and value.endswith("]"):
        items = [item.strip().strip("\"'") for item in value[1:-1].split(",") if item.strip()]
        return items
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def parse_markdown_document(path: Path) -> KnowledgeDocument:
    """Read one Markdown document with the project's compact frontmatter."""

    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"knowledge document has no frontmatter: {path}")

    end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
    if end is None:
        raise ValueError(f"knowledge document has unterminated frontmatter: {path}")

    metadata: dict[str, Any] = {}
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, raw_value = stripped.split(":", 1)
        metadata[key.strip()] = _parse_frontmatter_value(raw_value)

    document_id = str(metadata.get("id", "")).strip()
    if not document_id:
        raise ValueError(f"knowledge document has no id: {path}")
    body = "\n".join(lines[end + 1 :]).strip()
    return KnowledgeDocument(
        source_id=document_id,
        title=str(metadata.get("title") or _title_from_body(body, document_id)),
        body=body,
        metadata=metadata,
        path=path,
    )


def _title_from_body(body: str, fallback: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


@dataclass(frozen=True)
class KnowledgeDocument:
    source_id: str
    title: str
    body: str
    metadata: dict[str, Any]
    path: Path | None = None

    @property
    def id(self) -> str:
        return self.source_id

    @property
    def process(self) -> str:
        return str(self.metadata.get("process", ""))

    @property
    def status(self) -> str:
        return str(self.metadata.get("status", ""))

    @property
    def release(self) -> str:
        return str(self.metadata.get("release", ""))

    @property
    def layer(self) -> int | None:
        value = self.metadata.get("layer")
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None


def load_documents(kb_root: Path = DEFAULT_KB_ROOT) -> list[KnowledgeDocument]:
    """Load all Markdown knowledge sources in deterministic source order."""

    return [parse_markdown_document(path) for path in sorted(kb_root.glob("*.md"))]


@dataclass(frozen=True)
class KEDBKey:
    """The full equality key for a curated cause sheet."""

    transaction: str
    canonical_symptom: str
    release: str
    discriminators: tuple[tuple[str, str], ...]

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> KEDBKey:
        discriminators = payload.get("discriminators", {})
        if not isinstance(discriminators, Mapping):
            raise TypeError("KEDB discriminators must be a mapping")
        return cls(
            transaction=_normalise_part(payload.get("transaction", payload.get("transacao"))),
            canonical_symptom=_normalise_part(
                payload.get("canonical_symptom", payload.get("symptom", payload.get("sintoma")))
            ),
            release=_normalise_part(payload.get("release")),
            discriminators=tuple(
                sorted((_normalise_part(key), _normalise_part(value)) for key, value in discriminators.items())
            ),
        )

    @property
    def as_tuple(self) -> tuple[str, str, str, tuple[tuple[str, str], ...]]:
        return (self.transaction, self.canonical_symptom, self.release, self.discriminators)

    def is_complete(self) -> bool:
        return bool(
            all(not _is_unknown_part(part) for part in (self.transaction, self.canonical_symptom, self.release))
            and self.discriminators
            and all(not _is_unknown_part(key) and not _is_unknown_part(value) for key, value in self.discriminators)
        )


@dataclass(frozen=True)
class KEDBEntry:
    source_id: str
    key: KEDBKey
    document: KnowledgeDocument

    @property
    def id(self) -> str:
        return self.source_id


class KEDBMatcher:
    """Match active KEDB entries only by their complete equality tuple."""

    def __init__(self, kb_root: Path = DEFAULT_KB_ROOT, documents: Iterable[KnowledgeDocument] | None = None) -> None:
        self.documents = list(documents) if documents is not None else load_documents(kb_root)
        self.entries = tuple(
            KEDBEntry(source_id=document.source_id, key=KEDBKey.from_mapping(document.metadata["kedb_key"]), document=document)
            for document in self.documents
            if document.layer == 1
            and str(document.metadata.get("status", "")).casefold() in {"published", "active"}
            and isinstance(document.metadata.get("kedb_key"), Mapping)
        )

    def match(self, query: KEDBKey | Mapping[str, Any]) -> KEDBEntry | None:
        key = query if isinstance(query, KEDBKey) else KEDBKey.from_mapping(_query_payload(query))
        if not key.is_complete():
            return None
        for entry in self.entries:
            if entry.key.as_tuple == key.as_tuple:
                return entry
        return None

    def find(self, query: KEDBKey | Mapping[str, Any]) -> KEDBEntry | None:
        return self.match(query)


def _query_payload(query: Mapping[str, Any]) -> dict[str, Any]:
    """Accept either a key mapping or a ticket with an ``extraction`` block."""

    extraction = query.get("extraction")
    if not isinstance(extraction, Mapping):
        return dict(query)
    payload = dict(query)
    payload.update(extraction)
    if "release" not in payload and query.get("release") is not None:
        payload["release"] = query["release"]
    return payload


@dataclass(frozen=True)
class RetrievalResult:
    source_id: str
    title: str
    excerpt: str
    score: float
    bm25_score: float
    process: str
    status: str
    release: str
    layer: int | None
    metadata: dict[str, Any]
    chunk_id: str | None = None
    method: str = "fts5_bm25"
    path: str | None = None

    @property
    def id(self) -> str:
        return self.source_id

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.source_id,
            "source_id": self.source_id,
            "id": self.source_id,
            "title": self.title,
            "chunk_id": self.chunk_id,
            "excerpt": self.excerpt,
            "score": self.score,
            "bm25_score": self.bm25_score,
            "method": self.method,
            "process": self.process,
            "status": self.status,
            "release": self.release,
            "layer": self.layer,
            "path": self.path,
            "metadata": self.metadata,
        }


class SQLiteKnowledgeStore:
    """A rebuildable SQLite FTS5 index over the local Markdown corpus."""

    def __init__(
        self,
        kb_root: Path = DEFAULT_KB_ROOT,
        database: str | Path = ":memory:",
        documents: Iterable[KnowledgeDocument] | None = None,
    ) -> None:
        self.kb_root = Path(kb_root)
        self.connection = sqlite3.connect(str(database))
        self.connection.row_factory = sqlite3.Row
        self._create_schema()
        self.documents = list(documents) if documents is not None else load_documents(self.kb_root)
        self._index(self.documents)

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS knowledge_documents (
                source_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                process TEXT NOT NULL,
                status TEXT NOT NULL,
                release TEXT NOT NULL,
                layer INTEGER,
                metadata_json TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                source_id UNINDEXED,
                title,
                body,
                tags,
                process UNINDEXED,
                status UNINDEXED,
                release UNINDEXED,
                layer UNINDEXED
            );
            """
        )

    def _index(self, documents: Sequence[KnowledgeDocument]) -> None:
        with self.connection:
            for document in documents:
                metadata_json = json.dumps(document.metadata, ensure_ascii=False, sort_keys=True)
                self.connection.execute(
                    """
                    INSERT INTO knowledge_documents
                        (source_id, title, body, process, status, release, layer, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        title = excluded.title,
                        body = excluded.body,
                        process = excluded.process,
                        status = excluded.status,
                        release = excluded.release,
                        layer = excluded.layer,
                        metadata_json = excluded.metadata_json
                    """,
                    (
                        document.source_id,
                        document.title,
                        document.body,
                        document.process,
                        document.status,
                        document.release,
                        document.layer,
                        metadata_json,
                    ),
                )
                self.connection.execute("DELETE FROM knowledge_fts WHERE source_id = ?", (document.source_id,))
                tags = " ".join(
                    str(value)
                    for field in ("transactions", "symptoms", "discriminators")
                    for value in document.metadata.get(field, [])
                )
                self.connection.execute(
                    """
                    INSERT INTO knowledge_fts
                        (source_id, title, body, tags, process, status, release, layer)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document.source_id,
                        document.title,
                        document.body,
                        tags,
                        document.process,
                        document.status,
                        document.release,
                        document.layer,
                    ),
                )

    def search(
        self,
        query: str,
        *,
        process: str = "MM-IV",
        status: str | Sequence[str] | None = ("published", "active"),
        release: str | None = "S/4HANA [VERIFICAR]",
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Return eligible source IDs, excerpts and BM25 scores.

        ``score`` is the positive ranking value derived from SQLite's negative
        BM25 value; ``bm25_score`` preserves SQLite's raw value for auditability.
        Metadata filters are applied in SQL before the result is returned.
        """

        if limit <= 0:
            raise ValueError("limit must be positive")
        tokens = re.findall(r"[\wÀ-ÿ]+", query, flags=re.UNICODE)
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{token.replace(chr(34), "")}"' for token in tokens)

        statuses: tuple[str, ...]
        if status is None:
            statuses = ()
        elif isinstance(status, str):
            statuses = (status,)
        else:
            statuses = tuple(status)
        if status is not None and not statuses:
            return []

        clauses = ["knowledge_fts MATCH ?", "knowledge_fts.process = ?"]
        parameters: list[Any] = [fts_query, process]
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            clauses.append(f"knowledge_fts.status IN ({placeholders})")
            parameters.extend(statuses)
        if release is not None:
            release_values = [release]
            if not release.endswith("[VERIFICAR]"):
                release_values.append(f"{release} [VERIFICAR]")
            placeholders = ", ".join("?" for _ in release_values)
            clauses.append(f"knowledge_fts.release IN ({placeholders})")
            parameters.extend(release_values)
        parameters.append(limit)

        rows = self.connection.execute(
            f"""
            SELECT knowledge_fts.source_id,
                   knowledge_fts.title,
                   knowledge_fts.release,
                   knowledge_fts.process,
                   knowledge_fts.status,
                   knowledge_fts.layer,
                   bm25(knowledge_fts) AS raw_score,
                   snippet(knowledge_fts, 2, '【', '】', '…', 40) AS excerpt,
                   knowledge_documents.metadata_json
            FROM knowledge_fts
            JOIN knowledge_documents ON knowledge_documents.source_id = knowledge_fts.source_id
            WHERE {' AND '.join(clauses)}
            ORDER BY bm25(knowledge_fts), knowledge_fts.source_id
            LIMIT ?
            """,
            parameters,
        ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            raw_score = float(row["raw_score"])
            metadata = json.loads(row["metadata_json"])
            result = RetrievalResult(
                source_id=str(row["source_id"]),
                title=str(row["title"]),
                excerpt=str(row["excerpt"] or "").replace("【", "").replace("】", ""),
                score=max(0.0, -raw_score),
                bm25_score=raw_score,
                process=str(row["process"]),
                status=str(row["status"]),
                release=str(row["release"]),
                layer=int(row["layer"]) if row["layer"] is not None else None,
                metadata=metadata,
                chunk_id=None,
                method="fts5_bm25",
                path=str(next((document.path for document in self.documents if document.source_id == row["source_id"]), "")) or None,
            )
            results.append(result.as_dict())
        return results

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> SQLiteKnowledgeStore:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def match_kedb(query: KEDBKey | Mapping[str, Any], kb_root: Path = DEFAULT_KB_ROOT) -> KEDBEntry | None:
    """Convenience wrapper for one exact KEDB lookup."""

    return KEDBMatcher(kb_root).match(query)


def search_knowledge(
    query: str,
    *,
    kb_root: Path = DEFAULT_KB_ROOT,
    process: str = "MM-IV",
    status: str | Sequence[str] | None = ("published", "active"),
    release: str | None = "S/4HANA [VERIFICAR]",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Convenience wrapper for a one-shot local FTS5 search."""

    with SQLiteKnowledgeStore(kb_root) as store:
        return store.search(query, process=process, status=status, release=release, limit=limit)


__all__ = [
    "KEDBEntry",
    "KEDBKey",
    "KEDBMatcher",
    "KnowledgeDocument",
    "RetrievalResult",
    "SQLiteKnowledgeStore",
    "load_documents",
    "match_kedb",
    "parse_markdown_document",
    "search_knowledge",
]
