import pytest

from app.execution import forward_api


@pytest.mark.parametrize(
    "command, expected",
    [
        (
            b"python\x00-u\x00-m\x00app.execution.forward_worker\x00",
            True,
        ),
        (
            b"python\x00-m\x00app.execution.worker\x00",
            False,
        ),
        (
            b"python\x00-m\x00uvicorn\x00",
            False,
        ),
        (
            b"python\x00-m\x00app.execution.forward_worker_fake\x00",
            False,
        ),
        (
            b"",
            False,
        ),
    ],
)
def test_process_identity(monkeypatch, command, expected):
    monkeypatch.setattr(
        forward_api.os,
        "kill",
        lambda pid, sig: None,
    )

    monkeypatch.setattr(
        forward_api.Path,
        "read_bytes",
        lambda self: command,
    )

    assert forward_api.worker_process_alive(12345) is expected
