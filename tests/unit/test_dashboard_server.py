import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pentestdag.dashboard.server import create_app, tail_lines


@pytest.mark.asyncio
async def test_tail_lines_yields_existing_then_new_lines(tmp_path: Path) -> None:
    path = tmp_path / "log.jsonl"
    path.write_text('{"event": "a"}\n')

    gen = tail_lines(path)
    first = await gen.__anext__()
    assert json.loads(first)["event"] == "a"

    # Append a new line while the generator is mid-poll-loop.
    with path.open("a") as f:
        f.write('{"event": "b"}\n')

    second = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
    assert json.loads(second)["event"] == "b"


@pytest.mark.asyncio
async def test_tail_lines_handles_missing_file_until_created(tmp_path: Path) -> None:
    path = tmp_path / "not-yet.jsonl"
    gen = tail_lines(path)

    async def write_later():
        await asyncio.sleep(0.2)
        path.write_text('{"event": "hello"}\n')

    asyncio.create_task(write_later())
    line = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
    assert json.loads(line)["event"] == "hello"


def test_index_page_renders(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert str(tmp_path) in resp.text


def test_manifest_endpoint_reads_file(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"target": "https://example.com", "node_ids": ["a"]}))
    client = TestClient(create_app(tmp_path))
    resp = client.get("/api/manifest")
    assert resp.status_code == 200
    assert resp.json() == {"target": "https://example.com", "node_ids": ["a"]}


def test_manifest_endpoint_defaults_when_missing(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path))
    resp = client.get("/api/manifest")
    assert resp.status_code == 200
    assert resp.json() == {}


def test_snapshot_endpoint_reads_file(tmp_path: Path) -> None:
    (tmp_path / "context_snapshot.json").write_text(
        json.dumps({"node_results": {"a": {"status": "completed"}}, "findings": [{"title": "x"}]})
    )
    client = TestClient(create_app(tmp_path))
    resp = client.get("/api/snapshot")
    assert resp.json()["findings"] == [{"title": "x"}]


def test_snapshot_endpoint_defaults_when_missing(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path))
    resp = client.get("/api/snapshot")
    assert resp.json() == {"node_results": {}, "findings": []}


def test_malformed_json_falls_back_to_default(tmp_path: Path) -> None:
    # Simulates reading mid-write from a concurrent process.
    (tmp_path / "context_snapshot.json").write_text("{not valid json")
    client = TestClient(create_app(tmp_path))
    resp = client.get("/api/snapshot")
    assert resp.json() == {"node_results": {}, "findings": []}


def test_events_endpoint_streams_log_lines(tmp_path: Path, monkeypatch) -> None:
    # tail_lines() itself never terminates (it polls forever, like `tail
    # -f`) — exercised directly above instead. Here we only need to check
    # the endpoint wires it up correctly, so swap in a finite fake so the
    # response actually completes rather than relying on stream-cancellation
    # semantics from the test client.
    import pentestdag.dashboard.server as server_module

    async def fake_tail_lines(path):
        yield '{"event": "run_started"}'

    monkeypatch.setattr(server_module, "tail_lines", fake_tail_lines)
    client = TestClient(create_app(tmp_path))
    resp = client.get("/events")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert 'data: {"event": "run_started"}' in resp.text
