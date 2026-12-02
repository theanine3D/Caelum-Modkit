"""Caelum Modkit: standalone asset discovery, projects and mod authoring."""
from pathlib import Path

# The Modkit's version: edit VERSION.txt (one line, e.g. 1.0.0). The window title, About, the MCP server, project and
# modpack metadata and the release builder (tools/caelum_release/modkit_release.py) all read it from there.
VERSION = Path(__file__).with_name("VERSION.txt").read_text(encoding="utf-8").strip()
