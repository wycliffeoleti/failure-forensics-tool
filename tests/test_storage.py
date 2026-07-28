from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import pytest

import failure_forensics.storage as storage_module
from failure_forensics.models import ClassificationOutput, DocumentType, RawDocument
from failure_forensics.pipeline import StepOverrides, run_pipeline
from failure_forensics.storage import (
    DuplicateTraceError,
    MalformedArtifactError,
    MissingArtifactError,
    TraceStore,
    canonical_trace_json,
)
from failure_forensics.tracing import Trace, TraceStatus


FIXTURES = Path(__file__).parents[1] / "fixtures" / "documents"


def load_document() -> RawDocument:
    return RawDocument.model_validate_json(
        (FIXTURES / "healthy_contract.json").read_text()
    )


def degraded_trace():
    def uncertain(*_args: object) -> ClassificationOutput:
        return ClassificationOutput(
            document_type=DocumentType.CONTRACT,
            confidence=2,
            rationale="Deterministic storage test.",
        )

    return run_pipeline(
        load_document(),
        StepOverrides(classification=uncertain),
    )


def failed_trace():
    def broken(*_args: object) -> None:
        raise ValueError("deterministic storage test")

    return run_pipeline(
        load_document(),
        StepOverrides(extraction=broken),
    )


def test_save_is_canonical_and_round_trips_authoritative_json(
    tmp_path: Path,
) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)

    artifact = store.save(trace)

    assert artifact == tmp_path / "traces" / f"{trace.trace_id}.json"
    serialized = artifact.read_text()
    assert serialized == canonical_trace_json(trace)
    assert serialized == json.dumps(
        json.loads(serialized),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    assert "\n" not in serialized
    assert store.load(trace.trace_id) == trace


def test_save_rejects_duplicate_trace_id_even_without_index_row(
    tmp_path: Path,
) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)
    store.save(trace)

    with pytest.raises(DuplicateTraceError):
        store.save(trace)

    store.index_path.unlink()
    with pytest.raises(DuplicateTraceError):
        store.save(trace)


def test_save_rejects_stale_index_before_publishing_missing_artifact(
    tmp_path: Path,
) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)
    artifact = store.save(trace)
    artifact.unlink()

    with pytest.raises(DuplicateTraceError):
        store.save(trace)

    assert not artifact.exists()
    assert [entry.trace_id for entry in store.list()] == [trace.trace_id]


def test_competing_save_reserves_trace_before_artifact_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    losing_trace = run_pipeline(load_document())
    winning_trace = losing_trace.model_copy(update={"final_score": 4})
    losing_store = TraceStore(tmp_path)
    winning_store = TraceStore(tmp_path)
    losing_writer_checked_index = threading.Event()
    winning_writer_finished = threading.Event()
    original_canonical_trace_json = canonical_trace_json

    def interleaved_canonical_trace_json(trace: Trace) -> str:
        if trace is losing_trace:
            losing_writer_checked_index.set()
            assert winning_writer_finished.wait(timeout=5)
        return original_canonical_trace_json(trace)

    monkeypatch.setattr(
        storage_module,
        "canonical_trace_json",
        interleaved_canonical_trace_json,
    )
    saved: dict[str, Path] = {}
    errors: dict[str, Exception] = {}

    def save(name: str, store: TraceStore, trace: Trace) -> None:
        try:
            saved[name] = store.save(trace)
        except Exception as exc:
            errors[name] = exc

    losing_writer = threading.Thread(
        target=save,
        args=("loser", losing_store, losing_trace),
    )
    winning_writer = threading.Thread(
        target=save,
        args=("winner", winning_store, winning_trace),
    )

    losing_writer.start()
    assert losing_writer_checked_index.wait(timeout=5)
    winning_writer.start()
    winning_writer.join(timeout=5)
    winning_writer_finished.set()
    losing_writer.join(timeout=5)

    assert not winning_writer.is_alive()
    assert not losing_writer.is_alive()
    assert set(saved) == {"winner"}
    assert isinstance(errors.get("loser"), DuplicateTraceError)
    artifact = winning_store._artifact_path(winning_trace.trace_id)
    assert artifact.read_text() == original_canonical_trace_json(winning_trace)
    assert winning_store.load(winning_trace.trace_id) == winning_trace


def test_artifact_race_rolls_back_reservation_without_overwriting_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contender = run_pipeline(load_document())
    owner = contender.model_copy(update={"final_score": 4})
    store = TraceStore(tmp_path)
    artifact = store._artifact_path(contender.trace_id)
    owner_json = canonical_trace_json(owner)
    original_link = storage_module.os.link

    def publish_competing_artifact(
        source: str | Path,
        destination: str | Path,
    ) -> None:
        artifact.write_text(owner_json)
        original_link(source, destination)

    monkeypatch.setattr(storage_module.os, "link", publish_competing_artifact)

    with pytest.raises(DuplicateTraceError):
        store.save(contender)

    assert artifact.read_text() == owner_json
    assert store.list() == []
    assert store.load(owner.trace_id) == owner
    assert [entry.final_score for entry in store.list()] == [owner.final_score]


def test_list_filters_disposable_index_with_query_parameters(
    tmp_path: Path,
) -> None:
    store = TraceStore(tmp_path)
    traces = [run_pipeline(load_document()), degraded_trace(), failed_trace()]
    for trace in traces:
        store.save(trace)

    assert [entry.trace_id for entry in store.list(status=TraceStatus.DEGRADED)] == [
        traces[1].trace_id
    ]
    assert {entry.trace_id for entry in store.list(min_score=2)} == {
        traces[0].trace_id,
        traces[1].trace_id,
    }
    assert [entry.trace_id for entry in store.list(max_score=1)] == [
        traces[2].trace_id
    ]


def test_index_rebuilds_entirely_from_canonical_artifacts(tmp_path: Path) -> None:
    store = TraceStore(tmp_path)
    traces = [run_pipeline(load_document()), degraded_trace()]
    for trace in traces:
        store.save(trace)
    store.index_path.unlink()

    rebuilt = store.rebuild_index()

    assert rebuilt == 2
    assert {entry.trace_id for entry in store.list()} == {
        trace.trace_id for trace in traces
    }
    assert all(entry.artifact_path.startswith("traces/") for entry in store.list())


def test_load_rejects_missing_authoritative_artifact(tmp_path: Path) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)
    artifact = store.save(trace)
    artifact.unlink()

    with pytest.raises(MissingArtifactError):
        store.load(trace.trace_id)


def test_load_ignores_tampered_index_artifact_path(tmp_path: Path) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path / "store")
    store.save(trace)
    tampered_trace = trace.model_copy(update={"final_score": 1})
    traversal_target = tmp_path / "outside.json"
    traversal_target.write_text(canonical_trace_json(tampered_trace))
    with sqlite3.connect(store.index_path) as connection:
        connection.execute(
            "UPDATE traces SET artifact_path = ? WHERE trace_id = ?",
            ("../outside.json", str(trace.trace_id)),
        )

    loaded = store.load(trace.trace_id)

    assert loaded == trace
    assert store.list()[0].artifact_path == f"traces/{trace.trace_id}.json"


def test_load_recovers_missing_index_row_from_authoritative_json(
    tmp_path: Path,
) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)
    store.save(trace)
    with sqlite3.connect(store.index_path) as connection:
        connection.execute(
            "DELETE FROM traces WHERE trace_id = ?",
            (str(trace.trace_id),),
        )

    assert store.load(trace.trace_id) == trace
    assert [entry.trace_id for entry in store.list()] == [trace.trace_id]


def test_load_and_rebuild_reject_malformed_artifact(tmp_path: Path) -> None:
    trace = run_pipeline(load_document())
    store = TraceStore(tmp_path)
    artifact = store.save(trace)
    artifact.write_text("{not canonical json")

    with pytest.raises(MalformedArtifactError):
        store.load(trace.trace_id)
    with pytest.raises(MalformedArtifactError):
        store.rebuild_index()

    assert [entry.trace_id for entry in store.list()] == [trace.trace_id]
