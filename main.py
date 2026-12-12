#!/usr/bin/env python3
"""ZERO — authorized-footage vertical shorts automation.

Commands:
  python main.py --check
  python main.py --list
  python main.py --download
  python main.py --edit
  python main.py --compile
  python main.py --all
  python main.py --all --dry-run

Draft output only. Nothing is uploaded or published.
"""

from __future__ import annotations

import argparse
import logging
import sys
import traceback
from pathlib import Path

from processing import PROJECT_NAME, __version__
from processing.config import Config, load_clips, load_config
from processing.pipeline import Pipeline
from processing.utils import CommandError, ZeroError, ensure_dir

LOG = logging.getLogger("zero")
BASE_DIR = Path(__file__).resolve().parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zero",
        description=(
            "ZERO turns authorized footage segments into vertical shorts, a compilation, "
            "and draft metadata. It never publishes automatically."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python main.py --check\n"
            "  python main.py --list\n"
            "  python main.py --all --dry-run\n"
            "  python main.py --all\n"
            "  python main.py --all --clips sources/clips.sample.yaml\n"
        ),
    )
    parser.add_argument("--config", default=str(BASE_DIR / "config.yaml"),
                        help="config file (default: config.yaml)")
    parser.add_argument("--clips", default=str(BASE_DIR / "sources" / "clips.yaml"),
                        help="clip list (default: sources/clips.yaml)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", dest="action", action="store_const", const="check",
                        help="check environment and dependencies")
    action.add_argument("--list", dest="action", action="store_const", const="list",
                        help="list and validate configured clips")
    action.add_argument("--download", dest="action", action="store_const", const="download",
                        help="acquire authorized footage segments")
    action.add_argument("--edit", dest="action", action="store_const", const="edit",
                        help="acquire and render vertical shorts")
    action.add_argument("--compile", dest="action", action="store_const", const="compile",
                        help="compile previously rendered shorts")
    action.add_argument("--all", dest="action", action="store_const", const="all",
                        help="download, edit, compile, and write draft metadata")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate the pipeline without downloading, writing, or rendering")
    parser.add_argument("--force", action="store_true",
                        help="re-download and re-render even when cached outputs exist")
    parser.add_argument("--no-dashboard", action="store_true",
                        help="suppress the terminal dashboard (logs and summaries still print)")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="version", version=f"{PROJECT_NAME} {__version__}")
    return parser


def setup_logging(config: Config, *, verbose: bool, file_logging: bool) -> None:
    LOG.setLevel(logging.DEBUG if verbose else logging.INFO)
    LOG.handlers.clear()
    console = logging.StreamHandler(stream=sys.stdout)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", datefmt="%H:%M:%S"))
    LOG.addHandler(console)
    LOG.propagate = False
    if file_logging:
        try:
            log_dir = ensure_dir(config.path("paths.logs"))
            handler = logging.FileHandler(log_dir / "zero.log", encoding="utf-8")
            handler.setLevel(logging.DEBUG)
            handler.setFormatter(logging.Formatter(
                "%(asctime)s  %(levelname)-7s  %(name)s  %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            ))
            LOG.addHandler(handler)
        except OSError as exc:
            LOG.warning("file logging disabled: %s", exc)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ZeroError as exc:
        print(f"[{PROJECT_NAME}] {exc}", file=sys.stderr)
        return 2

    action = args.action
    if action is None and args.dry_run:
        action = "all"
    setup_logging(config, verbose=args.verbose, file_logging=not args.dry_run)

    if action is None:
        parser.print_help()
        print(f"\n[{PROJECT_NAME}] draft-only: publish manually after human review.")
        print("Start with: python main.py --check")
        return 0

    raw_clips: list[dict] | None = None
    if action == "check":
        try:
            raw_clips = load_clips(args.clips)
        except ZeroError as exc:
            LOG.warning("%s", exc)
            raw_clips = []
    elif action in {"list", "download", "edit", "compile", "all"}:
        try:
            raw_clips = load_clips(args.clips)
        except ZeroError as exc:
            print(f"[{PROJECT_NAME}] {exc}", file=sys.stderr)
            return 2

    try:
        pipeline = Pipeline(
            config, args.clips, force=args.force,
            dashboard=not args.no_dashboard, raw_clips=raw_clips,
        )
    except ZeroError as exc:
        print(f"[{PROJECT_NAME}] {exc}", file=sys.stderr)
        return 2

    try:
        if action == "check":
            return pipeline.check()
        if action == "list":
            return pipeline.list_clips()
        if args.dry_run:
            return pipeline.dry_run(action, dashboard=not args.no_dashboard)
        return pipeline.production(action)
    except KeyboardInterrupt:
        LOG.error("interrupted by user")
        return 130
    except CommandError as exc:
        LOG.error("external command failed: %s", exc)
        if args.verbose:
            traceback.print_exc()
        return 1
    except ZeroError as exc:
        LOG.error("%s", exc)
        if args.verbose:
            traceback.print_exc()
        return 1
    except Exception as exc:  # noqa: BLE001 - top-level guard for a clear CLI failure
        LOG.error("unexpected failure: %s", exc)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
