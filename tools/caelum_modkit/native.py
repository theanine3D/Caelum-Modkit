"""Names of the native helpers, which differ by operating system."""
import os
from pathlib import Path

BUILD_HINT = "Run tools/build_modkit.ps1 on Windows or tools/build_modkit.sh on Linux"


def bridge_path(name):
    return Path(__file__).parent/"bin"/(name+(".exe" if os.name == "nt" else ""))


def library_name():
    return "nod.dll" if os.name == "nt" else "libnod.so"
