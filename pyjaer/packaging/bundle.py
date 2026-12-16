"""Build jaer wheels from one Java compilation and the checked-in JNI libraries."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import sys

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent
VERSION = "0.3.0"
# The Linux JNI binaries require GLIBC_2.34. Both Mach-O binaries target macOS 26.
TARGETS = {
    "manylinux_2_34_x86_64": "linux-x86-64",
    "manylinux_2_34_aarch64": "linux-aarch64",
    "macosx_26_0_arm64": "darwin-aarch64",
    "macosx_26_0_x86_64": "darwin-x86-64",
    "win_amd64": "win32-x86-64",
}
JARS = ("USBTransferThread-0.9.9", "jogamp-fat", "usb4java-1.3.1")
LIBS = ("bag-reader-java", "commons-lang3", "commons-io", "commons-math3", "commons-text",
        "commons-compress", "flatbuffers-java", "gson", "lz4-java", "zstd-jni",
        "slf4j-api", "slf4j-simple", "swing-layout", "beansbinding")


def locked_jars():
    jars = {}
    for line in (PROJECT / "packaging/java.lock").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        _, url = line.split()
        filename = url.rsplit("/", 1)[1]
        for name in LIBS:
            if filename.startswith(f"{name}-") and filename[len(name) + 1].isdigit():
                if name in jars:
                    raise ValueError(f"Multiple entries for {name} in java.lock: {jars[name]}, {filename}")
                jars[name] = filename
    missing = [name for name in LIBS if name not in jars]
    if missing:
        raise ValueError(f"Missing entries in java.lock: {', '.join(missing)}")
    return jars


def prepare(stage):
    package = stage / "jaer"
    package.mkdir()
    shutil.copy2(PROJECT / "src/pyjaer/headless.py", package)
    shutil.copy2(PROJECT / "src/pyjaer/preview.py", package)
    (package / "__init__.py").write_text(
        "from .headless import Camera, EVENT_DTYPE, devices, replay\n"
        "from .preview import preview\n"
    )
    native = package / "_native"
    native.mkdir()
    subprocess.run(["jar", "--create", "--file", native / "jaer.jar",
                    "-C", ROOT / "build/classes", "."], check=True)
    for name in JARS:
        shutil.copy2(ROOT / "jars" / f"{name}.jar", native)
    for filename in locked_jars().values():
        shutil.copy2(ROOT / "lib" / filename, native)
    shutil.copy2(ROOT / "COPYING", stage)
    shutil.copy2(PROJECT / "HEADLESS.md", stage)
    shutil.copy2(PROJECT / "packaging/wheel_setup.py", stage / "setup.py")
    shutil.copy2(PROJECT / "pyproject.toml", stage / "desktop.toml")
    desktop = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    (stage / "pyproject.toml").write_text(
        '[build-system]\n'
        'requires = ["setuptools>=77"]\n'
        'build-backend = "setuptools.build_meta"\n\n'
        '[project]\n'
        'name = "jaer"\n'
        f'version = {json.dumps(VERSION)}\n'
        f'license = {json.dumps(desktop["license"])}\n'
        'license-files = ["COPYING"]\n'
        'dynamic = ["description", "readme", "authors", "keywords", "classifiers",'
        ' "dependencies", "requires-python", "scripts", "urls"]\n\n'
        '[tool.setuptools]\n'
        'include-package-data = false\n',
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=TARGETS, help="default: build every target")
    parser.add_argument("--tag", help="require the release tag to match the package version")
    args = parser.parse_args()
    if args.tag and args.tag != f"jaer-v{VERSION}":
        parser.error(f"expected jaer-v{VERSION}")
    subprocess.run([sys.executable, PROJECT / "packaging/fetch_java.py"], check=True)
    subprocess.run(["ant", "compile-fast"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        prepare(base)
        for tag in [args.target] if args.target else TARGETS:
            stage = Path(tmp) / tag
            shutil.copytree(base, stage)
            driver = ROOT / "jars" / f"libusb4java-1.3.1-{TARGETS[tag]}.jar"
            shutil.copy2(driver, stage / "jaer/_native")
            (stage / "target.txt").write_text(f"{VERSION} {tag}")
            subprocess.run(["uv", "build", "--wheel", "--out-dir", PROJECT / "dist"],
                           cwd=stage, check=True)


if __name__ == "__main__":
    main()
