"""In-process Java bindings for headless DVXplorer capture."""

import argparse
import math
import os
from pathlib import Path
import sys
import time

import numpy as np

EVENT_DTYPE = np.dtype([("t", "<u4"), ("x", "<u2"), ("y", "<u2"), ("p", "u1")])


def _backend():
    try:
        import jpype
    except ImportError as exc:
        raise RuntimeError("Install pyjaer[headless] to enable Java bindings") from exc

    if not jpype.isJVMStarted():
        bundle = Path(__file__).resolve().parent / "_native"
        jvm = None
        if bundle.is_dir():
            from jdk4py import JAVA_HOME

            if sys.platform == "win32":
                jvm = str(JAVA_HOME / "bin/server/jvm.dll")
            else:
                library = "libjvm.dylib" if sys.platform == "darwin" else "libjvm.so"
                jvm = str(JAVA_HOME / "lib/server" / library)
            classpath = sorted(bundle.glob("*.jar"))
        else:
            root = Path(os.environ.get("JAER_HOME", Path(__file__).resolve().parents[3]))
            classes = root / "build/classes"
            if not (classes / "net/sf/jaer/headless/DvxCamera.class").is_file():
                raise RuntimeError("Set JAER_HOME to the jAER checkout and run ant compile there")
            jars = sorted((root / "jars").glob("*.jar"))
            classpath = [classes, *sorted((root / "lib").glob("*.jar")),
                         *(p for p in jars if p.name != "USBTransferThread-0.9.6.jar")]
        jpype.startJVM("-Djava.awt.headless=true", "--enable-native-access=ALL-UNNAMED",
                       jvmpath=jvm, classpath=[str(p.resolve()) for p in classpath])
        # Keep Java diagnostics on stderr without a line for each USB transfer.
        logger = jpype.JClass("java.util.logging.Logger").getLogger("")
        logger.setLevel(jpype.JClass("java.util.logging.Level").WARNING)
    if not jpype.JClass("java.awt.GraphicsEnvironment").isHeadless():
        raise RuntimeError("Existing JVM must use -Djava.awt.headless=true")
    return jpype.JClass("net.sf.jaer.headless.DvxCamera")


def devices() -> list[str]:
    """Return supported cameras in current USB enumeration order."""
    return list(map(str, _backend().devices()))


def replay(path: str | Path, batch_size: int = 65536):
    """Yield polarity batches from a single DVXplorer AEDAT4 recording."""
    with _backend().Replay(str(Path(path).resolve())) as reader:
        while data := bytes(reader.read(batch_size)):
            yield np.frombuffer(data, dtype=EVENT_DTYPE)


class Camera:
    """Use as a context manager. Each read owns a snapshot of pending events."""

    def __init__(self, index: int = 0):
        self._camera = _backend()(index)

    def read(self) -> np.ndarray:
        """Return available polarity events, possibly empty, with uint32 microsecond ticks."""
        return np.frombuffer(bytes(self._camera.read()), dtype=EVENT_DTYPE)

    def stream(self, seconds: float | None = None):
        """Yield nonempty batches until the duration expires or the caller stops."""
        yield from self._poll(self.read, seconds)

    @staticmethod
    def _poll(read, seconds):
        if seconds is not None and (not math.isfinite(seconds) or seconds <= 0):
            raise ValueError("Duration must be finite and positive")
        end = time.monotonic() + seconds if seconds is not None else math.inf
        while time.monotonic() < end:
            batch = read()
            if (batch.size if isinstance(batch, np.ndarray) else batch):
                yield batch
            else:
                time.sleep(0.001)

    def count(self, seconds: float) -> int:
        """Drain events for the given interval, keeping event data on the Java side."""
        return sum(self._poll(self._camera.pollCount, seconds))

    def start_recording(self, path: str | Path):
        """Save subsequent reads to a new AEDAT4 file. Close to finalize it."""
        self._camera.startRecording(str(Path(path).resolve()))

    def close(self):
        self._camera.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _setup():
    """Print device-specific guidance without modifying host USB permissions."""
    if sys.platform.startswith("linux"):
        print('Save the following rule in /etc/udev/rules.d/70-jaer.rules for a local desktop session:')
        print('SUBSYSTEM=="usb", ATTR{idVendor}=="152a", ATTR{idProduct}=="8419", TAG+="uaccess"')
        print("Run sudo udevadm control --reload-rules and reconnect the camera. "
              "On a server use a dedicated group and MODE=\"0660\" instead of uaccess.")
    elif sys.platform == "win32":
        print("In Device Manager, check that the DVXplorer (USB 152A:8419) uses WinUSB. "
              "If it has no driver, use Zadig to install WinUSB for that device only.")
    else:
        print("No USB driver installation is needed on macOS.")
    print("Close other camera applications, then run jaer devices and jaer stats.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="show USB permission and driver instructions")
    commands.add_parser("devices", help="list DVXplorer devices")
    info = commands.add_parser("info", help="decode and count DVXplorer AEDAT4 events")
    info.add_argument("path", type=Path)
    for name in ("stats", "record"):
        sub = commands.add_parser(name)
        sub.add_argument("--device", type=int, default=0)
        sub.add_argument("--seconds", type=float, default=5)
        if name == "record":
            sub.add_argument("output", type=Path, help="new AEDAT4 file")
    view = commands.add_parser("preview", help="live browser preview for a camera or AEDAT4 file")
    view.add_argument("file", nargs="?", type=Path, help="optional AEDAT4 file to replay")
    view.add_argument("--device", type=int, default=0, help="DVXplorer camera index")
    view.add_argument("--record", type=Path, help="also save live capture to a new AEDAT4 file")
    view.add_argument("--fps", type=float, default=30.0, help="target display frame rate")
    view.add_argument("--decay", type=float, default=0.0, help="per-frame trail decay in [0, 1)")
    view.add_argument("--contrast", type=float, default=1.0, help="events for full intensity")
    view.add_argument("--speed", type=float, default=1.0, help="file replay speed multiplier")
    view.add_argument("--once", action="store_true", help="stop after one pass on file replay")
    view.add_argument("--host", default="127.0.0.1", help="bind address")
    view.add_argument("--port", type=int, default=0, help="bind port (0 picks a free port)")
    view.add_argument("--no-open", action="store_true", help="do not open a browser automatically")
    view.add_argument("--seconds", type=float, help="optional duration limit before exiting")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            return _setup()
        if args.command == "info":
            print(f"{sum(batch.size for batch in replay(args.path))} events")
            return
        if args.command == "devices":
            for index, name in enumerate(devices()):
                print(index, name)
            return
        if args.command == "preview":
            from .preview import preview as run_preview

            run_preview(
                args.file,
                device=args.device,
                record=args.record,
                fps=args.fps,
                decay=args.decay,
                contrast=args.contrast,
                speed=args.speed,
                loop=not args.once,
                host=args.host,
                port=args.port,
                open_browser=not args.no_open,
                seconds=args.seconds,
            )
            return
        if not math.isfinite(args.seconds) or args.seconds <= 0:
            parser.error("--seconds must be finite and positive")
        with Camera(args.device) as camera:
            if args.command == "record":
                camera.start_recording(args.output)
            start = time.monotonic()
            count = camera.count(args.seconds)
            elapsed = time.monotonic() - start
        print(f"{count} events in {elapsed:.3f}s ({count / elapsed:.0f} events/s)")
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # Includes Java hardware and I/O exceptions from JPype.
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
