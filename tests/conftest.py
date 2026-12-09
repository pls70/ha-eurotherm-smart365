"""Fixtures for the Eurotherm Smart365 tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import logging

import pytest

from .fake_device import FakeSmart365


@pytest.fixture
async def device(socket_enabled) -> AsyncGenerator[FakeSmart365]:
    """A running fake panel."""
    fake = FakeSmart365()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture(autouse=True)
def no_deprecated_api(caplog: pytest.LogCaptureFixture):
    """Fail when Home Assistant reports this integration using a deprecated API.

    HA only logs these, so a test would pass anyway. Two formats: "Detected that custom
    integration ..." on use, "<module>::<class> provides the deprecated ..." on import.
    """
    yield
    reports = [
        message
        for when in ("setup", "call")
        for r in caplog.get_records(when)
        if r.levelno >= logging.WARNING
        and "eurotherm_smart365" in (message := r.getMessage())
        and ("deprecated" in message.lower() or message.startswith("Detected "))
    ]
    assert not reports, reports
