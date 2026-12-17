"""Exercise the installed release package with synthetic data and no camera."""

import json
from pathlib import Path
import tempfile
import time
import urllib.request

import jpype
import numpy as np

import jaer
from jaer.preview import HEADER_MAGIC, HEADER_STRUCT, HEIGHT, WIDTH, start_preview


def check_preview(path):
    with start_preview(file=path, fps=60.0, loop=True) as server:
        deadline = time.monotonic() + 5.0
        health = None
        while time.monotonic() < deadline:
            with urllib.request.urlopen(server.url + "health") as resp:
                health = json.loads(resp.read())
            if health["frames"] > 0:
                break
            time.sleep(0.02)
        assert health and health["ok"] and health["frames"] > 0, health
        assert health["total_events"] >= 3, health

        with urllib.request.urlopen(server.url) as resp:
            html = resp.read().decode("utf-8")
        assert "<canvas" in html

        with urllib.request.urlopen(server.url + "frame") as resp:
            frame = np.frombuffer(resp.read(), dtype=np.uint8).reshape((HEIGHT, WIDTH))
        # Synthetic events at (10,21,OFF), (128,127,ON), (639,479,OFF); y is flipped top-down.
        assert frame[HEIGHT - 1 - 21, 10] == 0
        assert frame[HEIGHT - 1 - 127, 128] == 255
        assert frame[HEIGHT - 1 - 479, 639] == 0
        assert frame[0, 0] == 128

        with urllib.request.urlopen(server.url + "stream") as resp:
            header = _read_exact(resp, HEADER_STRUCT.size)
            magic, w, h, seq, slice_ev, total_ev, _rate = HEADER_STRUCT.unpack(header)
            payload = _read_exact(resp, w * h)
        assert magic == HEADER_MAGIC and (w, h) == (WIDTH, HEIGHT)
        assert seq >= 1 and slice_ev >= 3 and total_ev >= 3
        assert len(payload) == WIDTH * HEIGHT


def _read_exact(stream, size):
    chunks = bytearray()
    while len(chunks) < size:
        part = stream.read(size - len(chunks))
        assert part, f"unexpected EOF after {len(chunks)}/{size} bytes"
        chunks.extend(part)
    return bytes(chunks)


def roundtrip(path):
    # Start the packaged JVM, including the platform's usb4java library.
    assert isinstance(jaer.devices(), list)
    cls = jpype.JClass
    assert cls("java.awt.GraphicsEnvironment").isHeadless()
    aechip = cls("net.sf.jaer.chip.AEChip")
    aechip.beginHeadlessMinimal()
    try:
        chip = cls("ch.unizh.ini.jaer.chip.retina.DVXplorerMicro")()
    finally:
        aechip.endHeadlessMinimal()
    assert chip.getCanvas() is None
    event = cls("net.sf.jaer.event.PolarityEvent")
    packet = cls("net.sf.jaer.event.EventPacket")(event.class_)
    output = packet.outputIterator()
    expected = [(0, 10, 21, 0), (1000, 128, 127, 1), (2000, 639, 479, 0)]
    for t, x, y, p in expected:
        e = output.nextOutput()
        e.timestamp, e.x, e.y = t + 500, x, y
        e.setPolarity(event.Polarity.On if p else event.Polarity.Off)
    bundle = cls("net.sf.jaer.event.PacketBundle")()
    bundle.add(packet)
    writer = cls("net.sf.jaer.eventio.aedat4.Aedat4FileOutputStream")
    with writer(cls("java.io.File")(str(path)), chip) as stream:
        stream.writeBundle(bundle)
    actual = np.concatenate(list(jaer.replay(path, 2)))
    assert actual.dtype == jaer.EVENT_DTYPE
    assert actual.tolist() == expected, actual
    check_preview(path)


with tempfile.TemporaryDirectory() as tmp:
    roundtrip(Path(tmp) / "synthetic.aedat4")
