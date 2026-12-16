import os
import sys

import numpy as np
import pytest

from pyjaer import headless


def test_snapshot_and_close(monkeypatch):
    class Driver:
        closed = False
        buffer = bytearray.fromhex("feffffff 7f02 df01 01")

        def read(self):
            return self.buffer

        def close(self):
            self.closed = True

    driver = Driver()
    monkeypatch.setattr(headless, "_backend", lambda: lambda index: driver)
    with headless.Camera() as camera:
        events = camera.read()
        driver.buffer[:] = bytes(9)
        assert events.tolist() == [(4294967294, 639, 479, 1)]
        assert camera.read().tolist() == [(0, 0, 0, 0)]
        with pytest.raises(ValueError):
            next(camera.stream(float("nan")))
    assert driver.closed


def test_invalid_duration_before_open(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["jaer", "stats", "--seconds", "-1"])
    with pytest.raises(SystemExit) as error:
        headless.main()
    assert error.value.code == 2


@pytest.mark.skipif(os.getenv("JAER_TEST_DVX") != "1", reason="requires a live DVXplorer")
def test_live_roundtrip(tmp_path):
    import jpype

    assert headless.devices()
    assert jpype.JClass("java.awt.GraphicsEnvironment").isHeadless()
    path = tmp_path / "camera.aedat4"
    with headless.Camera() as camera:
        camera.start_recording(path)
        live = np.concatenate(list(camera.stream(1)))
    assert live.size > 0
    assert live["x"].max() < 640 and live["y"].max() < 480
    assert live["p"].max() <= 1
    assert np.diff(live["t"]).max() < 2_000_000
    replayed = np.concatenate(list(headless.replay(path, 4096)))
    live["t"] -= live["t"][0]
    np.testing.assert_array_equal(replayed, live)
    with headless.Camera() as camera:
        assert sum(len(batch) for batch in camera.stream(0.5)) > 0
