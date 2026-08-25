import sys

import pytest

from pentestdag.tools.sandbox import build_docker_argv, run_in_docker, run_subprocess


@pytest.mark.asyncio
async def test_run_subprocess_captures_stdout() -> None:
    result = await run_subprocess([sys.executable, "-c", "print('hello')"])
    assert result.returncode == 0
    assert result.stdout.strip() == "hello"
    assert not result.timed_out


@pytest.mark.asyncio
async def test_argv_list_prevents_shell_injection(tmp_path) -> None:
    # PLAN.md's core safety claim for this module: argv-list-only, never
    # shell=True, so no tool's params (even attacker-controlled ones) can
    # inject a second command. Real subprocess execution, not mocked —
    # this is the one thing that must never regress.
    marker = tmp_path / "should_not_exist"
    payload = f"hello; touch {marker} #"

    result = await run_subprocess(["echo", payload])

    assert result.returncode == 0
    assert payload in result.stdout  # treated as one literal argument
    assert not marker.exists()  # the ";" never became a shell command separator


@pytest.mark.asyncio
async def test_run_subprocess_captures_nonzero_exit_and_stderr() -> None:
    result = await run_subprocess(
        [sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(3)"]
    )
    assert result.returncode == 3
    assert "boom" in result.stderr


@pytest.mark.asyncio
async def test_run_subprocess_times_out() -> None:
    result = await run_subprocess([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1)
    assert result.timed_out
    assert result.returncode == -1


@pytest.mark.asyncio
async def test_run_subprocess_rejects_empty_argv() -> None:
    with pytest.raises(ValueError):
        await run_subprocess([])


def test_build_docker_argv_basic() -> None:
    argv = build_docker_argv("alpine", ["echo", "hi"])
    assert argv == ["docker", "run", "--rm", "alpine", "echo", "hi"]


def test_build_docker_argv_with_network_and_extra_args() -> None:
    argv = build_docker_argv(
        "alpine",
        ["echo", "hi"],
        network="none",
        extra_docker_args=["--read-only"],
    )
    assert argv == [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "alpine",
        "echo",
        "hi",
    ]


@pytest.mark.asyncio
async def test_run_in_docker_uses_built_argv(monkeypatch) -> None:
    captured = {}

    async def fake_run_subprocess(argv, *, timeout=None, input=None):
        captured["argv"] = argv
        from pentestdag.tools.sandbox import ProcessResult

        return ProcessResult(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr("pentestdag.tools.sandbox.run_subprocess", fake_run_subprocess)
    result = await run_in_docker("alpine", ["echo", "hi"])
    assert captured["argv"] == ["docker", "run", "--rm", "alpine", "echo", "hi"]
    assert result.stdout == "ok"
