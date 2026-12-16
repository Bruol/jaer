"""Build a self-contained Apple Silicon wheel from an Ant checkout."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import tomllib

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent
MODULES = ("java.desktop,java.management,java.naming,java.sql,java.net.http,"
           "jdk.unsupported,jdk.zipfs,jdk.charsets,jdk.crypto.ec")
# USBTransferThread 0.9.6 and commons-lang3 3.8 are legacy copies in jars/.
JARS = ("USBTransferThread-0.9.9", "jogamp-fat", "usb4java-1.3.1",
        "libusb4java-1.3.1-darwin-aarch64")
LIBS = ("bag-reader-java", "commons-lang3", "commons-io", "commons-math3", "commons-text",
        "commons-compress", "flatbuffers-java", "gson", "lz4-java", "zstd-jni",
        "slf4j-api", "slf4j-simple", "swing-layout", "beansbinding")


def build(stage):
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("The bundled wheel currently targets Apple Silicon macOS")
    java = Path(os.environ["JAVA_HOME"]) / "bin"
    subprocess.run(["ant", "compile"], cwd=ROOT, check=True)
    package = stage / "jaer"
    package.mkdir()
    shutil.copy2(PROJECT / "src/pyjaer/headless.py", package)
    (package / "__init__.py").write_text(
        "from .headless import Camera, EVENT_DTYPE, devices, replay\n"
    )
    native = package / "_native"
    native.mkdir()
    runtime = native / "runtime"
    subprocess.run([java / "jlink", "--add-modules", MODULES, "--strip-debug",
                    "--no-header-files", "--no-man-pages", "--compress=zip-6",
                    "--output", runtime], check=True)
    for dylib in runtime.rglob("*.dylib"):
        deps = subprocess.check_output(["otool", "-L", dylib], text=True)
        for dep in deps.splitlines()[1:]:
            if not dep.strip().startswith(("@", "/usr/lib/", "/System/Library/")):
                raise SystemExit(f"Nonportable runtime dependency {dep}. Use Temurin 25.")
    subprocess.run([java / "jar", "--create", "--file", native / "jaer.jar",
                    "-C", ROOT / "build/classes", "."], check=True)
    for name in JARS:
        shutil.copy2(ROOT / "jars" / f"{name}.jar", native)
    for name in LIBS:
        jar, = (ROOT / "lib").glob(f"{name}-[0-9]*.jar")
        shutil.copy2(jar, native)
    shutil.copy2(ROOT / "COPYING", stage)
    shutil.copy2(PROJECT / "HEADLESS.md", stage)
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text())["project"]
    deps = project["dependencies"] + project["optional-dependencies"]["headless"]
    # Build in isolation. Keep the normal lightweight desktop wheel unchanged.
    (stage / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "setuptools.build_meta"\n'
    )
    (stage / "setup.py").write_text(f"""
from pathlib import Path
from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel

class NativeWheel(bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        # The bundled usb4java dylib targets macOS 26.
        return "py3", "none", "macosx_26_0_arm64"

setup(name="jaer", version="{project['version']}",
      url="https://github.com/Bruol/jaer/tree/headless-python",
      project_urls={{"Upstream": "https://github.com/SensorsINI/jaer"}},
      description="Headless jAER with a private Java runtime for Apple Silicon",
      long_description=Path("HEADLESS.md").read_text(), long_description_content_type="text/markdown",
      packages=["jaer"], package_data={{"jaer": ["_native/**/*", "_native/*"]}},
      install_requires={deps!r}, python_requires={project['requires-python']!r},
      entry_points={{"console_scripts": ["jaer=jaer.headless:main"]}},
      cmdclass={{"bdist_wheel": NativeWheel}})
""")
    subprocess.run(["uv", "build", "--wheel", "--out-dir", PROJECT / "dist"],
                   cwd=stage, check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp))
