"""OTel extra'sı kuruluysa enstrümantasyon gerçekten devreye girer."""

from __future__ import annotations

import pytest

pytest.importorskip("opentelemetry.instrumentation.fastapi")

from fastapi import FastAPI  # noqa: E402

from agent_registry.observability import setup_telemetry  # noqa: E402


def test_setup_telemetry_instruments_a_fresh_app():
    assert setup_telemetry(FastAPI()) is True
