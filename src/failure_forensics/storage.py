from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from .models import StrictModel
from .tracing import Trace, TraceStatus


class TraceStoreError(RuntimeError):
    pass


class DuplicateTraceError(TraceStoreError):
    pass


class TraceNotFoundError(TraceStoreError):
    pass


class MissingArtifactError(TraceStoreError):
    pass


class MalformedArtifactError(TraceStoreError):
    pass


class TraceIndexEntry(StrictModel):
    trace_id: UUID
    created_at: datetime
    status: TraceStatus
    final_score: int
    artifact_path: str


def canonical_trace_json(trace: Trace) -> str:
    return json.dumps(
        trace.model_dump(mode="json"),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    final_score INTEGER NOT NULL,
    artifact_path TEXT NOT NULL UNIQUE
)
"""


class TraceStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.trace_dir = root / "traces"
        self.index_path = root / "trace-index.sqlite3"
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self._initialize_index(self.index_path)

    @staticmethod
    def _initialize_index(path: Path) -> None:
        with sqlite3.connect(path) as connection:
            connection.execute(_SCHEMA)

    def _artifact_path(self, trace_id: UUID) -> Path:
        return self.trace_dir / f"{trace_id}.json"

    @staticmethod
    def _relative_artifact_path(trace_id: UUID) -> str:
        return f"traces/{trace_id}.json"

    def save(self, trace: Trace) -> Path:
        artifact_path = self._artifact_path(trace.trace_id)
        relative_artifact_path = self._relative_artifact_path(trace.trace_id)
        canonical = canonical_trace_json(trace)
        payload = trace.model_dump(mode="json")
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.trace_dir,
                prefix=f".{trace.trace_id}-",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(canonical)
                temporary.flush()
                os.fsync(temporary.fileno())

            with sqlite3.connect(self.index_path) as connection:
                connection.execute("BEGIN IMMEDIATE")
                if artifact_path.exists():
                    raise DuplicateTraceError(
                        f"Trace already exists: {trace.trace_id}"
                    )
                try:
                    connection.execute(
                        """
                        INSERT INTO traces (
                            trace_id,
                            created_at,
                            status,
                            final_score,
                            artifact_path
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            str(trace.trace_id),
                            payload["created_at"],
                            trace.status.value,
                            trace.final_score,
                            relative_artifact_path,
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    raise DuplicateTraceError(
                        f"Trace already indexed: {trace.trace_id}"
                    ) from exc

                try:
                    os.link(temporary_path, artifact_path)
                except FileExistsError as exc:
                    raise DuplicateTraceError(
                        f"Trace already exists: {trace.trace_id}"
                    ) from exc
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

        return artifact_path

    def load(self, trace_id: UUID | str) -> Trace:
        parsed_trace_id = UUID(str(trace_id))
        with sqlite3.connect(self.index_path) as connection:
            row = connection.execute(
                "SELECT 1 FROM traces WHERE trace_id = ?",
                (str(parsed_trace_id),),
            ).fetchone()

        artifact_path = self._artifact_path(parsed_trace_id)
        if not artifact_path.is_file():
            if row is None:
                raise TraceNotFoundError(
                    f"Trace does not exist: {parsed_trace_id}"
                )
            raise MissingArtifactError(
                f"Canonical trace artifact is missing: {artifact_path}"
            )
        trace = self._read_canonical_artifact(
            artifact_path,
            expected_trace_id=parsed_trace_id,
        )
        self._recover_index_entry(trace)
        return trace

    def _recover_index_entry(self, trace: Trace) -> None:
        payload = trace.model_dump(mode="json")
        with sqlite3.connect(self.index_path) as connection:
            connection.execute(
                """
                INSERT INTO traces (
                    trace_id,
                    created_at,
                    status,
                    final_score,
                    artifact_path
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    created_at = excluded.created_at,
                    status = excluded.status,
                    final_score = excluded.final_score,
                    artifact_path = excluded.artifact_path
                """,
                (
                    str(trace.trace_id),
                    payload["created_at"],
                    trace.status.value,
                    trace.final_score,
                    self._relative_artifact_path(trace.trace_id),
                ),
            )

    def list(
        self,
        *,
        status: TraceStatus | None = None,
        min_score: int | None = None,
        max_score: int | None = None,
    ) -> list[TraceIndexEntry]:
        clauses: list[str] = []
        parameters: list[str | int] = []
        if status is not None:
            clauses.append("status = ?")
            parameters.append(status.value)
        if min_score is not None:
            clauses.append("final_score >= ?")
            parameters.append(min_score)
        if max_score is not None:
            clauses.append("final_score <= ?")
            parameters.append(max_score)

        query = """
            SELECT trace_id, created_at, status, final_score, artifact_path
            FROM traces
        """
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at, trace_id"

        with sqlite3.connect(self.index_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [
            TraceIndexEntry(
                trace_id=row[0],
                created_at=row[1],
                status=row[2],
                final_score=row[3],
                artifact_path=row[4],
            )
            for row in rows
        ]

    def rebuild_index(self) -> int:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=self.root,
            prefix=".trace-index-",
            suffix=".sqlite3",
        )
        os.close(descriptor)
        temporary_index = Path(temporary_name)
        try:
            self._initialize_index(temporary_index)
            with sqlite3.connect(temporary_index) as connection:
                for artifact_path in sorted(self.trace_dir.glob("*.json")):
                    trace = self._read_canonical_artifact(artifact_path)
                    if artifact_path.stem != str(trace.trace_id):
                        raise MalformedArtifactError(
                            "Artifact filename does not match trace ID: "
                            f"{artifact_path}"
                        )
                    payload = trace.model_dump(mode="json")
                    connection.execute(
                        """
                        INSERT INTO traces (
                            trace_id,
                            created_at,
                            status,
                            final_score,
                            artifact_path
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            str(trace.trace_id),
                            payload["created_at"],
                            trace.status.value,
                            trace.final_score,
                            self._relative_artifact_path(trace.trace_id),
                        ),
                    )
            os.replace(temporary_index, self.index_path)
        except (sqlite3.Error, MalformedArtifactError) as exc:
            if isinstance(exc, MalformedArtifactError):
                raise
            raise MalformedArtifactError(
                f"Could not rebuild trace index: {exc}"
            ) from exc
        finally:
            if temporary_index.exists():
                temporary_index.unlink()

        return len(self.list())

    @staticmethod
    def _read_canonical_artifact(
        artifact_path: Path,
        *,
        expected_trace_id: UUID | None = None,
    ) -> Trace:
        try:
            serialized = artifact_path.read_text(encoding="utf-8")
            trace = Trace.model_validate_json(serialized)
        except (OSError, ValidationError, ValueError) as exc:
            raise MalformedArtifactError(
                f"Invalid trace artifact: {artifact_path}"
            ) from exc

        if expected_trace_id is not None and trace.trace_id != expected_trace_id:
            raise MalformedArtifactError(
                f"Trace ID does not match index: {artifact_path}"
            )
        if serialized != canonical_trace_json(trace):
            raise MalformedArtifactError(
                f"Trace artifact is not canonical JSON: {artifact_path}"
            )
        return trace
