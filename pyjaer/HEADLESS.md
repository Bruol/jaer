# Headless DVXplorer capture

Use the jAER USB driver and AEDAT4 codec from Python or the shell. JPype starts
one JVM in the Python process. No viewer, display server, UDP commands or
separate Java process. The existing desktop control API stays available in
a separate process.

## Run the bundled wheel with uvx

On Apple Silicon with macOS 26 or newer, run these commands from the
directory containing the wheel. The bundled usb4java driver sets the minimum
macOS version. The wheel includes jAER, its headless Java dependencies, USB
support and a private Java runtime. uv resolves NumPy and JPype automatically.

```sh
wheel=./pyjaer-0.1.0+dvx.1-py3-none-macosx_26_0_arm64.whl
uvx --from "$wheel" jaer devices
uvx --from "$wheel" jaer stats --seconds 2
uvx --from "$wheel" jaer record capture.aedat4 --seconds 10
uvx --from "$wheel" jaer info capture.aedat4
uv run --no-project --with "$wheel" python -c 'from pyjaer.headless import devices; print(devices())'
```

For a project, install the same wheel with `uv add "$wheel"`. It provides the
`pyjaer` import and replaces the lightweight desktop package in that environment.

### Build the wheel

From the repository root on Apple Silicon, set `JAVA_HOME` to a Temurin 25
JDK. With Ant, uv and the Xcode command line tools installed, run
`uv run --no-project --python 3.12 pyjaer/packaging/bundle.py`.
The builder runs Ant, creates a runtime with jlink, checks native dependencies
and writes one platform wheel to `pyjaer/dist/`. The build needs network
access for Java and Python dependencies. No JDK or checkout is needed to run it.

## Install from source without bundling

Use JDK 25 or newer, Ant, Python 3.11+ and libusb. On macOS install libusb
with `brew install libusb`. On Linux the user needs USB device permissions.
Close any other application using the camera. From the checkout root run

```sh
ant compile
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e 'pyjaer[headless]'
jaer devices
jaer stats --device 0 --seconds 2
jaer record capture.aedat4 --seconds 10
jaer info capture.aedat4
```

Keep the compiled checkout. The editable installation locates it automatically.
For a noneditable install set `JAER_HOME` to the checkout root. The lightweight
source install relies on local Java classes and a JVM. If embedding in an existing JVM,
start it with the same classpath and `-Djava.awt.headless=true`.

## Python

```python
from pyjaer.headless import Camera, devices, replay

print(devices())
with Camera(0) as camera:
    camera.start_recording("session.aedat4")  # optional, requires a new file
    for events in camera.stream(seconds=5):
        print(len(events), events["t"][0], events["p"].sum())

for events in replay("session.aedat4"):
    print(events[:3])
```

Each batch is an independent read-only NumPy snapshot. Fields are `t`
(unsigned 32-bit jAER microsecond ticks), `x`, `y` (unsigned 16-bit pixel
coordinates), and `p` (0 off, 1 on). Live ticks can wrap. Playback rebases
time to the first event. The Python interface returns polarity events only.
The Java writer saves complete bundles, including available IMU data.

`read()` returns pending events or an empty array. `stream()` skips empty
batches. `count(seconds)` drains without copying events to Python. Recording
advances only as you read, stream or count. Keep up with acquisition to
avoid overruns. Exiting the context stops USB and finalizes the file.

This path targets one DVXplorer at a time. Indices follow USB enumeration
order. The Micro discards about 200 ms at open to flush stale USB packets
from a previous session. Replay assumes a single DVXplorer event stream.
The Micro was tested on Apple Silicon. Classic DVXplorer hardware, other
platforms, long recordings and desktop filter chains are unverified.

## Verify

Install pytest and run `python -m pytest pyjaer/tests`. To include live
capture, AEDAT4 round-trip and reopen checks, connect a DVXplorer with
activity in view and run `JAER_TEST_DVX=1 python -m pytest pyjaer/tests`.
