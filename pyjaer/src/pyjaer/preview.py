"""Zero-dependency browser live preview for headless DVXplorer capture and AEDAT4 replay."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import struct
import threading
import time
import webbrowser

import numpy as np

WIDTH = 640
HEIGHT = 480
HEADER_STRUCT = struct.Struct("<4sIIIQQd")
HEADER_MAGIC = b"JAER"

_HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>jAER Preview</title>
<style>
  :root {
    --bg: #0f1115;
    --panel: #171a21;
    --border: #2a2f3a;
    --text: #e6e9ef;
    --muted: #8b95a7;
    --accent: #4c8dff;
    --danger: #e5534b;
    --ok: #3fb950;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    background: var(--bg);
    color: var(--text);
    font: 14px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex;
    flex-direction: column;
  }
  header, footer {
    background: var(--panel);
    border-bottom: 1px solid var(--border);
    padding: 10px 16px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    justify-content: space-between;
  }
  footer {
    border-bottom: 0;
    border-top: 1px solid var(--border);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    font-weight: 600;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--muted);
    display: inline-block;
  }
  .dot.live { background: var(--ok); }
  .dot.err { background: var(--danger); }
  .pill {
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    background: #101318;
    border: 1px solid var(--border);
    padding: 2px 8px;
    border-radius: 999px;
  }
  .pill.rec {
    color: #ff9492;
    border-color: rgba(229, 83, 75, 0.5);
  }
  .stats {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    font-size: 13px;
  }
  .stats strong { color: var(--text); font-weight: 600; }
  main {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 16px;
    gap: 12px;
  }
  .stage {
    position: relative;
    max-width: min(96vw, 1120px);
    width: 100%;
    aspect-ratio: 4 / 3;
    max-height: calc(100vh - 140px);
    background: #000;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  canvas {
    width: 100%;
    height: 100%;
    object-fit: contain;
    image-rendering: pixelated;
    display: block;
  }
  .banner {
    display: none;
    padding: 8px 12px;
    border-radius: 6px;
    background: rgba(229, 83, 75, 0.14);
    border: 1px solid rgba(229, 83, 75, 0.45);
    color: #ffb3b0;
    max-width: min(96vw, 1120px);
    width: 100%;
  }
  .banner.show { display: block; }
  .controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  button, select {
    background: #101318;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font: inherit;
    font-size: 13px;
    cursor: pointer;
  }
  button:hover, select:hover { border-color: #424b5d; }
  button.active {
    border-color: var(--accent);
    background: rgba(76, 141, 255, 0.16);
  }
  .hint { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <span id="dot" class="dot"></span>
    <span>jAER Preview</span>
    <span id="source" class="pill">connecting…</span>
    <span id="rec" class="pill rec" style="display:none">REC</span>
  </div>
  <div class="stats">
    <span>Rate <strong id="rate">0 ev/s</strong></span>
    <span>Slice <strong id="slice">0</strong></span>
    <span>Total <strong id="total">0</strong></span>
    <span>FPS <strong id="fps">0.0</strong></span>
  </div>
</header>

<main>
  <div id="banner" class="banner"></div>
  <div class="stage">
    <canvas id="view" width="640" height="480"></canvas>
  </div>
</main>

<footer>
  <div class="controls">
    <select id="palette" aria-label="Color palette">
      <option value="classic">Classic (Gray / White / Black)</option>
      <option value="rb">Red / Blue</option>
      <option value="gm">Green / Magenta</option>
      <option value="phosphor">Phosphor</option>
    </select>
    <button id="flipX" type="button">Flip X</button>
    <button id="flipY" type="button">Flip Y</button>
    <button id="pause" type="button">Pause</button>
    <button id="snap" type="button">Snapshot PNG</button>
  </div>
  <span class="hint">Space: pause/resume · Ctrl+C in terminal to stop</span>
</footer>

<script>
const canvas = document.getElementById("view");
const ctx = canvas.getContext("2d", { alpha: false });
const dotEl = document.getElementById("dot");
const sourceEl = document.getElementById("source");
const recEl = document.getElementById("rec");
const bannerEl = document.getElementById("banner");
const rateEl = document.getElementById("rate");
const sliceEl = document.getElementById("slice");
const totalEl = document.getElementById("total");
const fpsEl = document.getElementById("fps");
const paletteEl = document.getElementById("palette");
const flipXBtn = document.getElementById("flipX");
const flipYBtn = document.getElementById("flipY");
const pauseBtn = document.getElementById("pause");
const snapBtn = document.getElementById("snap");

let paused = false;
let flipX = false;
let flipY = false;
let imgData = ctx.createImageData(canvas.width, canvas.height);
let rgba32 = new Uint32Array(imgData.data.buffer);
let lastPixels = null;
let lut = buildLUT("classic");

function packRGBA(r, g, b) {
  return (255 << 24) | ((b & 255) << 16) | ((g & 255) << 8) | (r & 255);
}

function lerp(a, b, t) {
  return Math.round(a + (b - a) * t);
}

function buildLUT(name) {
  const table = new Uint32Array(256);
  const presets = {
    classic:  { bg: [128, 128, 128], on: [255, 255, 255], off: [0, 0, 0] },
    rb:       { bg: [18, 20, 26],    on: [82, 168, 255],  off: [255, 86, 86] },
    gm:       { bg: [16, 18, 22],    on: [64, 235, 130],  off: [235, 76, 195] },
    phosphor: { bg: [8, 12, 10],     on: [120, 255, 160], off: [255, 170, 50] },
  };
  const p = presets[name] || presets.classic;
  for (let i = 0; i < 256; i++) {
    if (i >= 128) {
      const t = (i - 128) / 127;
      table[i] = packRGBA(lerp(p.bg[0], p.on[0], t), lerp(p.bg[1], p.on[1], t), lerp(p.bg[2], p.on[2], t));
    } else {
      const t = (128 - i) / 128;
      table[i] = packRGBA(lerp(p.bg[0], p.off[0], t), lerp(p.bg[1], p.off[1], t), lerp(p.bg[2], p.off[2], t));
    }
  }
  return table;
}

function updateTransform() {
  canvas.style.transform = `scale(${flipX ? -1 : 1}, ${flipY ? -1 : 1})`;
  flipXBtn.classList.toggle("active", flipX);
  flipYBtn.classList.toggle("active", flipY);
}

function formatRate(r) {
  if (r >= 1e6) return (r / 1e6).toFixed(2) + " Mev/s";
  if (r >= 1e3) return (r / 1e3).toFixed(1) + " kev/s";
  return Math.round(r) + " ev/s";
}

function renderPixels(pixels, width, height) {
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
    imgData = ctx.createImageData(width, height);
    rgba32 = new Uint32Array(imgData.data.buffer);
  }
  const n = width * height;
  for (let i = 0; i < n; i++) {
    rgba32[i] = lut[pixels[i]];
  }
  ctx.putImageData(imgData, 0, 0);
}

paletteEl.addEventListener("change", () => {
  lut = buildLUT(paletteEl.value);
  if (lastPixels) renderPixels(lastPixels, canvas.width, canvas.height);
});
flipXBtn.addEventListener("click", () => { flipX = !flipX; updateTransform(); });
flipYBtn.addEventListener("click", () => { flipY = !flipY; updateTransform(); });
function togglePause() {
  paused = !paused;
  pauseBtn.textContent = paused ? "Resume" : "Pause";
  pauseBtn.classList.toggle("active", paused);
}
pauseBtn.addEventListener("click", togglePause);
window.addEventListener("keydown", (e) => {
  if (e.code === "Space" && document.activeElement?.tagName !== "SELECT") {
    e.preventDefault();
    togglePause();
  }
});
snapBtn.addEventListener("click", () => {
  const link = document.createElement("a");
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  link.download = `jaer-snapshot-${stamp}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
});

async function refreshHealth() {
  try {
    const res = await fetch("/health", { cache: "no-store" });
    if (!res.ok) return;
    const info = await res.json();
    sourceEl.textContent = info.source || "DVXplorer";
    if (info.recording) {
      recEl.style.display = "inline-block";
      recEl.title = info.recording;
    }
    if (info.error) {
      bannerEl.textContent = info.error;
      bannerEl.classList.add("show");
      dotEl.className = "dot err";
    }
  } catch (_) {}
}

let frameTimes = [];

async function connectStream() {
  await refreshHealth();
  while (true) {
    try {
      const res = await fetch("/stream", { cache: "no-store" });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      dotEl.className = "dot live";
      bannerEl.classList.remove("show");

      const reader = res.body.getReader();
      let buf = new Uint8Array(0);

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        if (value && value.byteLength) {
          const merged = new Uint8Array(buf.byteLength + value.byteLength);
          merged.set(buf, 0);
          merged.set(value, buf.byteLength);
          buf = merged;
        }

        while (buf.byteLength >= 40) {
          const dv = new DataView(buf.buffer, buf.byteOffset, 40);
          if (buf[0] !== 74 || buf[1] !== 65 || buf[2] !== 69 || buf[3] !== 82) {
            throw new Error("Stream desynchronized");
          }
          const w = dv.getUint32(4, true);
          const h = dv.getUint32(8, true);
          const frameBytes = w * h;
          const packetBytes = 40 + frameBytes;
          if (buf.byteLength < packetBytes) break;

          const sliceEvents = Number(dv.getBigUint64(16, true));
          const totalEvents = Number(dv.getBigUint64(24, true));
          const evRate = dv.getFloat64(32, true);
          const pixels = buf.slice(40, packetBytes);
          buf = buf.subarray(packetBytes);

          if (!paused) {
            lastPixels = pixels;
            renderPixels(pixels, w, h);
            rateEl.textContent = formatRate(evRate);
            sliceEl.textContent = sliceEvents.toLocaleString();
            totalEl.textContent = totalEvents.toLocaleString();
            const now = performance.now();
            frameTimes.push(now);
            while (frameTimes.length > 1 && now - frameTimes[0] > 1000) frameTimes.shift();
            if (frameTimes.length > 1) {
              const dt = (frameTimes[frameTimes.length - 1] - frameTimes[0]) / 1000;
              fpsEl.textContent = ((frameTimes.length - 1) / dt).toFixed(1);
            }
          }
        }
      }
      await refreshHealth();
    } catch (err) {
      dotEl.className = "dot err";
      await refreshHealth();
      if (!bannerEl.classList.contains("show")) {
        bannerEl.textContent = "Stream disconnected — retrying…";
        bannerEl.classList.add("show");
      }
    }
    await new Promise((r) => setTimeout(r, 500));
  }
}

connectStream();
</script>
</body>
</html>
"""


class EventFrameRenderer:
    """Accumulate polarity event batches into 8-bit grayscale frames centered at 128."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT,
                 decay: float = 0.0, contrast: float = 1.0):
        if not math.isfinite(decay) or not (0.0 <= decay < 1.0):
            raise ValueError("decay must be finite and in [0, 1)")
        if not math.isfinite(contrast) or contrast <= 0.0:
            raise ValueError("contrast must be finite and positive")
        self.width = width
        self.height = height
        self.decay = decay
        self.contrast = contrast
        self._acc = np.zeros((height, width), dtype=np.float32)

    def render(self, events: np.ndarray | None) -> np.ndarray:
        if self.decay > 0.0:
            self._acc *= self.decay
        else:
            self._acc.fill(0.0)

        if events is not None and events.size:
            x = events["x"]
            y = events["y"]
            valid = (x < self.width) & (y < self.height)
            if not np.all(valid):
                x = x[valid]
                y = y[valid]
                p = events["p"][valid]
            else:
                p = events["p"]
            if x.size:
                # jAER uses bottom-left origin; image rows increase top-to-bottom.
                row = (self.height - 1) - y.astype(np.int32)
                idx = row * self.width + x.astype(np.int32)
                weights = np.where(p == 1, 1.0, -1.0)
                delta = np.bincount(idx, weights=weights, minlength=self.width * self.height)
                delta = delta.reshape((self.height, self.width))
                self._acc = np.clip(self._acc + delta / self.contrast, -1.0, 1.0)

        return np.clip(np.rint(self._acc * 127.5 + 127.5), 0, 255).astype(np.uint8)


class _FrameHub:
    """Thread-safe latest-frame broadcaster for HTTP streaming clients."""

    def __init__(self, source: str, width: int = WIDTH, height: int = HEIGHT,
                 recording: str | None = None):
        self.source = source
        self.width = width
        self.height = height
        self.recording = recording
        self._cond = threading.Condition()
        self._frame = bytes([128]) * (width * height)
        self._seq = 0
        self._slice_events = 0
        self._total_events = 0
        self._events_per_sec = 0.0
        self._error: str | None = None
        self._closed = False

    def publish(self, frame_bytes: bytes, slice_events: int, total_events: int,
                events_per_sec: float):
        with self._cond:
            self._frame = frame_bytes
            self._seq += 1
            self._slice_events = int(slice_events)
            self._total_events = int(total_events)
            self._events_per_sec = float(events_per_sec)
            self._cond.notify_all()

    def close(self, error: str | None = None):
        with self._cond:
            if error and self._error is None:
                self._error = error
            self._closed = True
            self._cond.notify_all()

    def snapshot(self) -> tuple[int, bytes, int, int, float, bool]:
        with self._cond:
            return (self._seq, self._frame, self._slice_events,
                    self._total_events, self._events_per_sec, self._closed)

    def wait_next(self, last_seq: int, timeout: float = 1.0):
        with self._cond:
            if self._seq == last_seq and not self._closed:
                self._cond.wait(timeout)
            return (self._seq, self._frame, self._slice_events,
                    self._total_events, self._events_per_sec, self._closed)

    def health(self) -> dict:
        with self._cond:
            return {
                "ok": self._error is None,
                "source": self.source,
                "recording": self.recording,
                "width": self.width,
                "height": self.height,
                "frames": self._seq,
                "slice_events": self._slice_events,
                "total_events": self._total_events,
                "events_per_sec": round(self._events_per_sec, 1),
                "closed": self._closed,
                "error": self._error,
            }

    @property
    def error(self) -> str | None:
        with self._cond:
            return self._error


def pack_frame_packet(width: int, height: int, seq: int, slice_events: int,
                      total_events: int, events_per_sec: float, pixels: bytes) -> bytes:
    header = HEADER_STRUCT.pack(
        HEADER_MAGIC, width, height, seq, slice_events, total_events, events_per_sec
    )
    return header + pixels


def _make_handler(hub: _FrameHub):
    html_bytes = _HTML_PAGE.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html_bytes)
            elif path == "/health":
                payload = json.dumps(hub.health()).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
            elif path == "/frame":
                seq, frame, slice_ev, total_ev, rate, _ = hub.snapshot()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(frame)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Seq", str(seq))
                self.send_header("X-Width", str(hub.width))
                self.send_header("X-Height", str(hub.height))
                self.send_header("X-Slice-Events", str(slice_ev))
                self.send_header("X-Total-Events", str(total_ev))
                self.send_header("X-Events-Per-Sec", f"{rate:.1f}")
                self.end_headers()
                self.wfile.write(frame)
            elif path == "/stream":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                last_seq = -1
                try:
                    while True:
                        seq, frame, slice_ev, total_ev, rate, closed = hub.wait_next(last_seq)
                        if seq != last_seq:
                            packet = pack_frame_packet(
                                hub.width, hub.height, seq, slice_ev, total_ev, rate, frame
                            )
                            self.wfile.write(packet)
                            self.wfile.flush()
                            last_seq = seq
                        if closed:
                            break
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _run_live(camera, renderer: EventFrameRenderer, hub: _FrameHub,
              stop: threading.Event, fps: float):
    frame_dt = 1.0 / fps
    pending = []
    pending_count = 0
    total_events = 0
    smoothed_rate = 0.0
    last_publish = time.monotonic()
    next_publish = last_publish + frame_dt

    try:
        while not stop.is_set():
            batch = camera.read()
            if batch.size:
                pending.append(batch)
                pending_count += int(batch.size)
            else:
                time.sleep(0.001)

            now = time.monotonic()
            if now >= next_publish:
                events = (
                    pending[0] if len(pending) == 1
                    else (np.concatenate(pending) if pending else None)
                )
                frame = renderer.render(events)
                dt = max(now - last_publish, 1e-6)
                inst_rate = pending_count / dt
                smoothed_rate = inst_rate if total_events == 0 else (
                    0.35 * inst_rate + 0.65 * smoothed_rate
                )
                total_events += pending_count
                hub.publish(frame.tobytes(), pending_count, total_events, smoothed_rate)
                pending.clear()
                pending_count = 0
                last_publish = now
                next_publish = max(now + 0.001, next_publish + frame_dt)
    except Exception as exc:
        hub.close(error=str(exc))
    finally:
        try:
            camera.close()
        finally:
            hub.close()


def _run_replay(replay_fn, path: Path, renderer: EventFrameRenderer, hub: _FrameHub,
                stop: threading.Event, fps: float, speed: float, loop: bool,
                initial_batch: np.ndarray | None = None, initial_iter=None):
    slice_us = max(1, int(round(1_000_000.0 / fps)))
    wall_dt = (slice_us / 1_000_000.0) / speed
    total_events = 0
    first_pass = True

    def _iter_batches():
        nonlocal first_pass, initial_batch, initial_iter
        if first_pass and initial_iter is not None:
            first_pass = False
            it = initial_iter
            batch0 = initial_batch
            initial_iter = None
            initial_batch = None
            try:
                if batch0 is not None:
                    yield batch0
                yield from it
            finally:
                if hasattr(it, "close"):
                    it.close()
            return
        first_pass = False
        it = iter(replay_fn(path))
        try:
            yield from it
        finally:
            if hasattr(it, "close"):
                it.close()

    try:
        while not stop.is_set():
            next_t = None
            pending = []
            pending_count = 0
            any_events = False
            next_wall = time.monotonic()

            for batch in _iter_batches():
                if stop.is_set():
                    return
                if not batch.size:
                    continue
                any_events = True
                if next_t is None:
                    next_t = int(batch["t"][0]) + slice_us

                i = 0
                n = len(batch)
                while i < n and not stop.is_set():
                    j = int(np.searchsorted(batch["t"], next_t, side="left"))
                    if j > i:
                        seg = batch[i:j]
                        pending.append(seg)
                        pending_count += int(seg.size)
                    if j < n:
                        events = (
                            pending[0] if len(pending) == 1
                            else (np.concatenate(pending) if pending else None)
                        )
                        frame = renderer.render(events)
                        total_events += pending_count
                        rate = pending_count / (slice_us / 1_000_000.0)
                        hub.publish(frame.tobytes(), pending_count, total_events, rate)
                        pending.clear()
                        pending_count = 0
                        next_t += slice_us
                        next_wall += wall_dt
                        wait = next_wall - time.monotonic()
                        if wait > 0:
                            stop.wait(wait)
                        elif wait < -0.25:
                            next_wall = time.monotonic()
                    i = j

            if pending_count and not stop.is_set():
                events = pending[0] if len(pending) == 1 else np.concatenate(pending)
                frame = renderer.render(events)
                total_events += pending_count
                rate = pending_count / (slice_us / 1_000_000.0)
                hub.publish(frame.tobytes(), pending_count, total_events, rate)
                if wall_dt > 0:
                    stop.wait(wall_dt)

            if not loop or not any_events:
                break
    except Exception as exc:
        hub.close(error=str(exc))
    finally:
        if initial_iter is not None and hasattr(initial_iter, "close"):
            initial_iter.close()
        hub.close()


class PreviewServer:
    """Context manager running the preview HTTP server and event producer thread."""

    def __init__(self, *, source: str, producer_target, producer_args: tuple,
                 host: str = "127.0.0.1", port: int = 0,
                 recording: str | None = None):
        self.hub = _FrameHub(source=source, recording=recording)
        self.stop_event = threading.Event()
        self._httpd = _ReusableThreadingHTTPServer((host, port), _make_handler(self.hub))
        bound_host, bound_port = self._httpd.server_address[:2]
        display_host = "127.0.0.1" if bound_host in ("0.0.0.0", "") else bound_host
        if ":" in display_host and not display_host.startswith("["):
            display_host = f"[{display_host}]"
        self.host = bound_host
        self.port = bound_port
        self.url = f"http://{display_host}:{bound_port}/"
        self._started = False
        self._server_thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
        )
        self._producer_thread = threading.Thread(
            target=producer_target,
            args=(*producer_args, self.hub, self.stop_event),
            daemon=True,
        )

    def start(self):
        if not self._started:
            self._started = True
            self._server_thread.start()
            self._producer_thread.start()
        return self

    def close(self):
        self.stop_event.set()
        self.hub.close()
        if self._started:
            self._httpd.shutdown()
            self._producer_thread.join(timeout=5.0)
            self._server_thread.join(timeout=5.0)
        self._httpd.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()


def start_preview(
    *,
    file: str | Path | None = None,
    device: int = 0,
    record: str | Path | None = None,
    fps: float = 30.0,
    decay: float = 0.0,
    contrast: float = 1.0,
    speed: float = 1.0,
    loop: bool = True,
    host: str = "127.0.0.1",
    port: int = 0,
    camera_cls=None,
    devices_fn=None,
    replay_fn=None,
) -> PreviewServer:
    """Create and start a PreviewServer for either a live camera or an AEDAT4 recording."""
    if not math.isfinite(fps) or fps <= 0.0 or fps > 240.0:
        raise ValueError("fps must be finite and in (0, 240]")
    if not math.isfinite(speed) or speed <= 0.0:
        raise ValueError("speed must be finite and positive")
    if file is not None and record is not None:
        raise ValueError("--record cannot be used with file replay")

    renderer = EventFrameRenderer(decay=decay, contrast=contrast)

    if file is not None:
        path = Path(file)
        if not path.is_file():
            raise FileNotFoundError(f"Recording not found: {path}")
        if replay_fn is None:
            from .headless import replay as replay_fn
        # Open the first replay pass on the calling (main) thread so macOS JVM/AWT
        # initialization never blocks waiting for the main runloop from a worker thread,
        # and invalid recordings fail immediately before opening the browser.
        initial_iter = iter(replay_fn(path))
        try:
            initial_batch = next(initial_iter, None)
            server = PreviewServer(
                source=path.name,
                producer_target=lambda rfn, p, rend, b0, it0, h, s: _run_replay(
                    rfn, p, rend, h, s, fps=fps, speed=speed, loop=loop,
                    initial_batch=b0, initial_iter=it0,
                ),
                producer_args=(replay_fn, path, renderer, initial_batch, initial_iter),
                host=host,
                port=port,
            )
            return server.start()
        except Exception:
            if hasattr(initial_iter, "close"):
                initial_iter.close()
            raise

    if camera_cls is None or devices_fn is None:
        from .headless import Camera as default_camera_cls, devices as default_devices_fn
        camera_cls = camera_cls or default_camera_cls
        devices_fn = devices_fn or default_devices_fn

    names = devices_fn()
    source = names[device] if 0 <= device < len(names) else f"DVXplorer #{device}"
    camera = camera_cls(device)
    rec_label = None
    try:
        if record is not None:
            camera.start_recording(record)
            rec_label = str(Path(record))
        server = PreviewServer(
            source=source,
            producer_target=lambda cam, rend, h, s: _run_live(cam, rend, h, s, fps=fps),
            producer_args=(camera, renderer),
            host=host,
            port=port,
            recording=rec_label,
        )
        return server.start()
    except Exception:
        camera.close()
        raise


def preview(
    file: str | Path | None = None,
    *,
    device: int = 0,
    record: str | Path | None = None,
    fps: float = 30.0,
    decay: float = 0.0,
    contrast: float = 1.0,
    speed: float = 1.0,
    loop: bool = True,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
    seconds: float | None = None,
) -> None:
    """Serve live or recorded DVXplorer events in a local browser window until interrupted."""
    if seconds is not None and (not math.isfinite(seconds) or seconds <= 0.0):
        raise ValueError("seconds must be finite and positive")

    with start_preview(
        file=file,
        device=device,
        record=record,
        fps=fps,
        decay=decay,
        contrast=contrast,
        speed=speed,
        loop=loop,
        host=host,
        port=port,
    ) as server:
        print(f"Previewing {server.hub.source} at {server.url} (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(server.url)
        deadline = time.monotonic() + seconds if seconds is not None else math.inf
        try:
            while time.monotonic() < deadline:
                if not server._producer_thread.is_alive():
                    break
                time.sleep(0.05)
        except KeyboardInterrupt:
            pass
        if server.hub.error:
            raise RuntimeError(server.hub.error)
