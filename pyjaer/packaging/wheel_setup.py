"""Setuptools entry point copied into each isolated wheel staging directory."""

from pathlib import Path
import tomllib

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel

_, platform_tag = Path("target.txt").read_text().split()
desktop = tomllib.loads(Path("desktop.toml").read_text(encoding="utf-8"))["project"]


class NativeWheel(bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        return "py3", "none", platform_tag


setup(
    url="https://github.com/Bruol/jaer",
    project_urls={"Upstream": "https://github.com/SensorsINI/jaer"},
    description="Headless DVXplorer capture and AEDAT4 replay with jAER",
    long_description=Path("HEADLESS.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown",
    author=", ".join(author["name"] for author in desktop["authors"]),
    keywords=desktop["keywords"],
    classifiers=[c for c in desktop["classifiers"] if not c.startswith("Operating System ::")],
    packages=["jaer"],
    package_data={"jaer": ["_native/*.jar"]},
    install_requires=desktop["dependencies"] + desktop["optional-dependencies"]["headless"]
                     + ["jdk4py>=25.0.5.1,<26"],
    python_requires=desktop["requires-python"],
    entry_points={"console_scripts": ["jaer=jaer.headless:main"]},
    cmdclass={"bdist_wheel": NativeWheel},
)
