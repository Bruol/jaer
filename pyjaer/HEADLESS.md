# Headless DVXplorer capture

An independent headless package based on [SensorsINI/jAER](https://github.com/SensorsINI/jaer).
Use the Java USB driver and AEDAT4 codec from Python or the shell.
Supported platforms are Windows 10 and 11 x64, Linux x86-64 and ARM64
(glibc 2.34+), and macOS 26+ on Apple Silicon and Intel. Windows ARM and
Alpine Linux are unsupported. uv installs a Java 25 runtime via jdk4py,
NumPy and JPype automatically. No viewer, system Java or checkout required.

## Run with uvx

```sh
uvx jaer setup
uvx jaer devices
uvx jaer preview
uvx jaer preview capture.aedat4
uvx jaer stats --seconds 2
uvx jaer record capture.aedat4 --seconds 10
uvx jaer info capture.aedat4
```

`uvx jaer preview` starts a local browser viewer for the live camera (or an
`.aedat4` recording when a file path is given) using only Python's standard
library and NumPy. Pass `--record session.aedat4` to save while previewing,
`--decay 0.6` for motion trails, or `--host 0.0.0.0 --port 8765 --no-open` when
running on a remote machine or VM.

Install with `uv add jaer` or `python -m pip install jaer`. The standalone
package imports as `jaer` and can coexist with upstream `pyjaer`.

The setup command prints instructions without changing the system. On Windows
check the camera's WinUSB driver. On Linux grant the user access to USB
152a:8419 using udev. Containers also need the device passed through.
Playback needs no USB hardware.

### Build and release

Use JDK 25, Ant, uv and Python 3.11+ on the build machine. From the repository
root run `uv run --no-project --python 3.12 pyjaer/packaging/bundle.py`.
This compiles Java once and builds five platform wheels in `pyjaer/dist/`.
Use `--target win_amd64` to build just one. The Python package version is
independent of the desktop control package.

GitHub Actions tests installed wheels on Windows Server 2022 and 2025,
Linux x64 and ARM64, and both Mac architectures. To publish, update
`VERSION` in the builder and push a matching `jaer-vX.Y.Z` tag.
Only the publish job uses the project-scoped `JAER_PYPI_TOKEN` secret.
Do not commit credentials or wheel files.

## Development with the upstream Python package

For the editable checkout only, import from `pyjaer.headless` instead of `jaer`.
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
from jaer import Camera, devices, replay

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
