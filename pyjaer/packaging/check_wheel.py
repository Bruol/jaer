"""Exercise the installed release package with synthetic data and no camera."""

from pathlib import Path
import tempfile

import jpype
import numpy as np

import jaer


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


with tempfile.TemporaryDirectory() as tmp:
    roundtrip(Path(tmp) / "synthetic.aedat4")
