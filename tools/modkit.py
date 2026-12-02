"""Caelum Modkit audit/preview entry point. Run without arguments for the GUI."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from caelum_modkit.catalog import atomic_json, export_corpus, scan
from caelum_modkit.expansion import export_probe


def main(argv=None):
    import sys
    from caelum_modkit import game_dir, user_data
    # portable: settings, caches and temporary files stay in modkit_data beside tools/ (user_data.py)
    user_data.use_private_temp()
    user_data.adopt_old_settings()
    # -gamedir PATH (or --gamedir): Caelum's folder, for a Modkit that does not run from it (game_dir.py)
    gamedir, argv = game_dir.split_argv(list(sys.argv[1:] if argv is None else argv))
    game_dir.set_explicit(gamedir)
    parser = argparse.ArgumentParser(description=__doc__ + " Option -gamedir PATH: the folder of Caelum.exe.")
    sub = parser.add_subparsers(dest="command")
    gui = sub.add_parser("gui")
    source = gui.add_mutually_exclusive_group()
    source.add_argument("--disc", type=Path)
    source.add_argument("--report", type=Path)
    source.add_argument("--project", type=Path)
    audit = sub.add_parser("scan")
    audit.add_argument("disc", type=Path)
    audit.add_argument("--out", type=Path, required=True)
    audit.add_argument("--corpus", type=Path)
    probe = sub.add_parser("probe")
    probe.add_argument("report", type=Path)
    probe.add_argument("--out", type=Path, required=True)
    sub.add_parser("mcp", help="MCP stdio bridge: an AI agent starts this to talk to the running Modkit (File > MCP Settings… > Help)")
    mesh = sub.add_parser("mesh-worker")
    mesh.add_argument("input", type=Path)
    mesh.add_argument("output", type=Path)
    mesh.add_argument("kind")
    args = parser.parse_args(argv)
    if args.command in (None, "gui"):
        from caelum_modkit.gui import launch
        launch(getattr(args, "disc", None), getattr(args, "report", None), getattr(args, "project", None))
    elif args.command == "mcp":
        from caelum_modkit import mcp_server
        return mcp_server.stdio_bridge()
    elif args.command == "scan":
        if args.out.resolve() == args.disc.resolve():
            parser.error("Audit output cannot be the source image")
        report = scan(args.disc, lambda i, n, name: print(f"{i}/{n} {name}", flush=True) if i % 250 == 0 else None)
        atomic_json(args.out, report)
        if args.corpus:
            export_corpus(report, args.corpus)
        print(json.dumps({k: report[k] for k in ("identity", "files_count", "assets_count", "categories", "formats", "elapsed_seconds")}, indent=2))
    elif args.command == "probe":
        print(json.dumps(export_probe(json.loads(args.report.read_text()), args.out), indent=2))
    elif args.command == "mesh-worker":
        from caelum_modkit.preview import decode_mesh
        atomic_json(args.output, decode_mesh(args.input.read_bytes(), args.kind))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
