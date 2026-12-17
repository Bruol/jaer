import json
import os
import sys
import time
import urllib.request

import numpy as np
import pytest

from pyjaer import headless, preview


def _read_exact(stream, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        assert chunk, f"unexpected EOF after {len(buf)}/{size} bytes"
        buf.extend(chunk)
    return bytes(buf)


def _wait_for_frames(url: str, minimum: int = 1, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        with urllib.request.urlopen(url + "health") as resp:
            last = json.loads(resp.read())
        if last["frames"] >= minimum or last["closed"]:
            return last
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {minimum} frames: {last}")


def test_renderer_polarity_flip_and_decay():
    renderer = preview.EventFrameRenderer(width=4, height=3, decay=0.5, contrast=2.0)
    events = np.array(
        [
            (10, 0, 0, 1),  # bottom-left in jAER -> row 2, col 0 (+0.5)
            (11, 0, 0, 1),  # same pixel again -> +1.0 -> 255
            (12, 3, 2, 0),  # top-right in jAER -> row 0, col 3 (-0.5)
            (13, 9, 9, 1),  # out of bounds, ignored safely
        ],
        dtype=headless.EVENT_DTYPE,
    )
    frame = renderer.render(events)
    assert frame.shape == (3, 4)
    assert frame.dtype == np.uint8
    assert frame[2, 0] == 255
    assert frame[0, 3] < 128
    assert frame[1, 1] == 128

    decayed = renderer.render(None)
    assert 128 < decayed[2, 0] < 255
    assert frame[0, 3] < decayed[0, 3] < 128


def test_renderer_validation():
    with pytest.raises(ValueError):
        preview.EventFrameRenderer(decay=1.0)
    with pytest.raises(ValueError):
        preview.EventFrameRenderer(decay=-0.1)
    with pytest.raises(ValueError):
        preview.EventFrameRenderer(contrast=0.0)


def test_live_preview_server_http_endpoints(tmp_path):
    batch = np.array(
        [(100, 10, 20, 1), (200, 30, 40, 0)],
        dtype=headless.EVENT_DTYPE,
    )
    state = {"closed": False, "recorded": None}

    class FakeCamera:
        def __init__(self, index):
            self.index = index

        def start_recording(self, path):
            state["recorded"] = str(path)

        def read(self):
            return batch

        def close(self):
            state["closed"] = True

    rec_path = tmp_path / "out.aedat4"
    with preview.start_preview(
        device=0,
        record=rec_path,
        fps=60.0,
        camera_cls=FakeCamera,
        devices_fn=lambda: ["Fake DVXplorer"],
    ) as server:
        health = _wait_for_frames(server.url, minimum=1)
        assert health["ok"] is True
        assert health["source"] == "Fake DVXplorer"
        assert health["recording"] == str(rec_path)
        assert health["total_events"] >= 2

        with urllib.request.urlopen(server.url) as resp:
            html = resp.read().decode("utf-8")
        assert "<canvas" in html

        with urllib.request.urlopen(server.url + "frame") as resp:
            raw = resp.read()
        frame = np.frombuffer(raw, dtype=np.uint8).reshape((preview.HEIGHT, preview.WIDTH))
        assert frame[preview.HEIGHT - 1 - 20, 10] == 255
        assert frame[preview.HEIGHT - 1 - 40, 30] == 0
        assert frame[0, 0] == 128

        with urllib.request.urlopen(server.url + "stream") as resp:
            header = _read_exact(resp, preview.HEADER_STRUCT.size)
            magic, w, h, seq, slice_ev, total_ev, rate = preview.HEADER_STRUCT.unpack(header)
            pixels = _read_exact(resp, w * h)
        assert magic == preview.HEADER_MAGIC
        assert (w, h) == (preview.WIDTH, preview.HEIGHT)
        assert seq >= 1 and slice_ev >= 2 and total_ev >= 2 and rate > 0
        assert len(pixels) == preview.WIDTH * preview.HEIGHT

    assert state["closed"] is True
    assert state["recorded"] == str(rec_path)


def test_replay_preview_once(tmp_path):
    recording = tmp_path / "clip.aedat4"
    recording.write_bytes(b"placeholder")
    clip = np.array(
        [
            (0, 5, 6, 1),
            (5_000, 7, 8, 0),
            (40_000, 9, 10, 1),
        ],
        dtype=headless.EVENT_DTYPE,
    )

    def fake_replay(_path):
        yield clip

    with preview.start_preview(
        file=recording,
        fps=50.0,
        speed=10.0,
        loop=False,
        replay_fn=fake_replay,
    ) as server:
        deadline = time.monotonic() + 5.0
        health = None
        while time.monotonic() < deadline:
            with urllib.request.urlopen(server.url + "health") as resp:
                health = json.loads(resp.read())
            if health["closed"]:
                break
            time.sleep(0.02)
        assert health and health["ok"] is True
        assert health["closed"] is True
        assert health["source"] == "clip.aedat4"
        assert health["frames"] >= 2
        assert health["total_events"] == 3


def test_preview_cli_validation(monkeypatch, tmp_path):
    missing = tmp_path / "does-not-exist.aedat4"
    monkeypatch.setattr(sys, "argv", ["jaer", "preview", str(missing), "--no-open"])
    with pytest.raises(SystemExit) as err:
        headless.main()
    assert err.value.code == 2

    existing = tmp_path / "clip.aedat4"
    existing.write_bytes(b"x")
    monkeypatch.setattr(
        sys, "argv", ["jaer", "preview", str(existing), "--record", str(tmp_path / "r.aedat4")]
    )
    with pytest.raises(SystemExit) as err:
        headless.main()
    assert err.value.code == 2

    monkeypatch.setattr(sys, "argv", ["jaer", "preview", "--fps", "0", "--no-open"])
    with pytest.raises(SystemExit) as err:
        headless.main()
    assert err.value.code == 2


@pytest.mark.skipif(os.getenv("JAER_TEST_DVX") != "1", reason="requires a live DVXplorer")
def test_live_camera_preview():
    with preview.start_preview(device=0, fps=30.0) as server:
        health = _wait_for_frames(server.url, minimum=3, timeout=5.0)
        assert health["ok"] is True
        assert health["total_events"] > 0
        assert health["events_per_sec"] > 0
        with urllib.request.urlopen(server.url + "stream") as resp:
            header = _read_exact(resp, preview.HEADER_STRUCT.size)
            magic, w, h, seq, _slice_ev, total_ev, _rate = preview.HEADER_STRUCT.unpack(header)
            pixels = _read_exact(resp, w * h)
        assert magic == preview.HEADER_MAGIC
        assert (w, h) == (preview.WIDTH, preview.HEIGHT)
        assert seq >= 1 and total_ev > 0
        assert len(pixels) == preview.WIDTH * preview.HEIGHT
