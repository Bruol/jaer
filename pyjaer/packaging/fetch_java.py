"""Restore the Ant compile-fast classpath without Ivy's transitive metadata requests."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
CENTRAL = "https://repo1.maven.org/maven2/"
MIRRORS = ("https://maven-central.storage-download.googleapis.com/maven2/",
           "https://repo.maven.apache.org/maven2/", CENTRAL)


def fetch(line):
    digest, url = line.split()
    path = LIB / url.rsplit("/", 1)[1]
    if path.exists() and sha256(path.read_bytes()).hexdigest() == digest:
        return
    urls = [url.replace(CENTRAL, mirror) for mirror in MIRRORS] if url.startswith(CENTRAL) else [url]
    for candidate in urls:
        result = subprocess.run(
            ["curl", "-fsSL", "--max-time", "120", "--retry", "2", candidate],
            stdout=subprocess.PIPE,
        )
        if result.returncode:
            continue
        data = result.stdout
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {candidate}")
        path.write_bytes(data)
        return
    raise RuntimeError(f"Could not download {url}")


if __name__ == "__main__":
    LIB.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(fetch, (HERE / "java.lock").read_text().splitlines()))
