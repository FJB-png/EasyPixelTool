"""Copy licensing material from the releases used by the portable build."""

import argparse
import os
import platform
import shutil
import struct
import sys
from importlib.metadata import distribution, version
from pathlib import Path

PYTHON_VERSION = "3.14.0b1"
PACKAGE_VERSIONS = {
    "PySide6": "6.11.1",
    "PySide6-Essentials": "6.11.1",
    "PySide6-Addons": "6.11.1",
    "shiboken6": "6.11.1",
    "Pillow": "12.1.0",
    "PyInstaller": "6.16.0",
}


def check_versions():
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or struct.calcsize("P") != 8:
        raise RuntimeError("The portable package requires 64-bit Python for Windows x64.")
    if platform.python_version() != PYTHON_VERSION:
        raise RuntimeError(f"The bundled CPython notices cover Python {PYTHON_VERSION}.")
    for name, expected in PACKAGE_VERSIONS.items():
        if version(name) != expected:
            raise RuntimeError(f"The bundled notices cover {name} {expected}.")


def copy_package_license(package, name, destination):
    installed = distribution(package)
    suffix = f"/licenses/{name}"
    path = next(file for file in installed.files if file.as_posix().endswith(suffix))
    shutil.copyfile(installed.locate_file(path), destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, nargs="?")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    check_versions()
    if args.check:
        return
    if args.package is None:
        parser.error("the package directory is required")
    notices = args.package / "LICENSES"
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", notices / "Python-3.14.0b1.txt")
    copy_package_license("Pillow", "LICENSE", notices / "Pillow-12.1.0-and-dependencies.txt")
    copy_package_license("PyInstaller", "COPYING.txt", notices / "PyInstaller-6.16.0.txt")
    (notices / "Build-versions.txt").write_text(
        f"CPython {PYTHON_VERSION}\nQt 6.11.1\n"
        + "".join(f"{name} {number}\n" for name, number in PACKAGE_VERSIONS.items())
        + f"Microsoft Visual C++ runtime {os.environ['EASYPIXEL_CRT_VERSION']}\n",
        encoding="utf-8",
    )
    if args.archive:
        shutil.make_archive(str(args.archive.with_suffix("")), "zip",
                            root_dir=args.package.parent, base_dir=args.package.name)


if __name__ == "__main__":
    main()
