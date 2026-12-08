import sys

import pytest
import uvicorn

from look_here.app import main


@pytest.mark.parametrize("environment,arguments,expected_host,expected_port", [
    ({}, [], "127.0.0.1", 7860),
    ({}, ["--host", "0.0.0.0", "--port", "8000"], "0.0.0.0", 8000),
    ({"LOOK_HERE_HOST": "0.0.0.0", "LOOK_HERE_PORT": "8001"}, [], "0.0.0.0", 8001),
    ({"LOOK_HERE_HOST": "0.0.0.0", "LOOK_HERE_PORT": "8001"},
     ["--host", "192.168.1.10", "--port", "8002"], "192.168.1.10", 8002),
])
def test_user_controls_bind_address_and_port(monkeypatch, environment, arguments,
                                           expected_host, expected_port):
    monkeypatch.delenv("LOOK_HERE_HOST", raising=False)
    monkeypatch.delenv("LOOK_HERE_PORT", raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["look-here", *arguments])
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    main()
    assert calls == [("look_here.app:app", {"host": expected_host, "port": expected_port})]
