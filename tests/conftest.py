"""Shared test helpers. No test here touches the network or needs an API key."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import make_samples  # noqa: E402
import sample_data  # noqa: E402


def tool_response(payload: dict, name: str = "emit_page", stop_reason: str = "tool_use") -> Any:
    block = SimpleNamespace(type="tool_use", id="toolu_test", name=name, input=payload)
    return SimpleNamespace(content=[block], stop_reason=stop_reason)


class ScriptedClient:
    """Stands in for the Anthropic client. Plays back a list of steps in order.

    A step is a response object, an exception to raise, or a function that
    receives the request and returns a response.
    """

    def __init__(self, steps: list[Any]):
        self.steps = list(steps)
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self.steps:
            raise AssertionError("model was called more times than the test scripted")
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, Callable):  # type: ignore[arg-type]
            return step(kwargs)
        return step


@pytest.fixture(scope="session")
def samples(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("samples")
    make_samples.main(str(folder))
    return folder


@pytest.fixture
def data():
    return sample_data
