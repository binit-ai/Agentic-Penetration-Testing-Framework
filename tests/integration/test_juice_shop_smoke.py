"""Opt-in integration smoke test: runs `quick_headers_and_tls_check.yaml`
against a local OWASP Juice Shop container and asserts a real report comes
out the other end.

Skipped unless `PENTESTDAG_INTEGRATION=1` is set — this starts a real
Docker container and makes real `ANTHROPIC_API_KEY`-billed LLM calls, so
it's deliberately not part of the default `pytest tests/` run (kept
manual/nightly per PLAN.md's Verification section, given cost and
flakiness). Needs Docker either way; needs a working API key to get past
the point this file can verify without one.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

import pentestdag.nodes  # noqa: F401 - registers built-in node types
from pentestdag.core.context import ExecutionContext
from pentestdag.core.dag import ExecutionDAG
from pentestdag.core.engine import Engine
from pentestdag.core.playbook import Playbook
from pentestdag.core.run_manager import RunManager, make_run_dir
from pentestdag.core.scope import AuthorizationScope
from pentestdag.llm.anthropic_client import AnthropicLLMClient

pytestmark = pytest.mark.skipif(
    os.environ.get("PENTESTDAG_INTEGRATION") != "1",
    reason="opt-in: set PENTESTDAG_INTEGRATION=1 (needs Docker + a real ANTHROPIC_API_KEY)",
)

_IMAGE = "bkimminich/juice-shop"
_CONTAINER_NAME = "pentestdag-integration-juiceshop"
_PORT = 13000
_PLAYBOOK_PATH = (
    Path(__file__).resolve().parent.parent.parent / "pentestdag" / "playbooks" / "quick_headers_and_tls_check.yaml"
)


def _wait_until_listening(port: int, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(1)
    return False


@pytest.fixture(scope="module")
def juice_shop_url():
    subprocess.run(["docker", "rm", "-f", _CONTAINER_NAME], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--name", _CONTAINER_NAME, "-p", f"{_PORT}:3000", _IMAGE],
        check=True,
        capture_output=True,
    )
    try:
        if not _wait_until_listening(_PORT):
            pytest.fail("Juice Shop container didn't come up in time")
        yield f"http://127.0.0.1:{_PORT}"
    finally:
        subprocess.run(["docker", "rm", "-f", _CONTAINER_NAME], capture_output=True)


def test_quick_headers_and_tls_check_against_juice_shop(juice_shop_url, tmp_path) -> None:
    url = juice_shop_url

    playbook = Playbook.from_yaml(_PLAYBOOK_PATH)
    dag = ExecutionDAG(playbook)

    # Juice Shop runs on 127.0.0.1 for this test, not the real "localhost"
    # hostname http_request would parse from the URL, so scope it directly.
    scope = AuthorizationScope.for_single_host("127.0.0.1", authorized_by="integration-test")

    run_dir = make_run_dir("juice-shop-integration", base_dir=tmp_path)
    run_manager = RunManager(run_dir)
    run_manager.write_manifest(target=url, playbook=playbook.name, node_ids=dag.node_ids())

    context = ExecutionContext(
        scope=scope,
        dag=dag,
        llm_client=AnthropicLLMClient(),  # real ANTHROPIC_API_KEY required past this point
        run_dir=run_dir,
        run_manager=run_manager,
        target_url=url,
    )
    engine = Engine(dag, context)

    result = asyncio.run(engine.run())

    assert not result.halted, f"run halted at {result.halted_at}"
    assert result.statuses["report"].value == "completed"
    assert (run_dir / "findings.json").exists()
    assert (run_dir / "report.md").exists()
    assert (run_dir / "report.md").read_text().strip()
