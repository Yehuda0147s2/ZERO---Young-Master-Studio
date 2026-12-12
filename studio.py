"""ZERO — Young Master 3D Studio entry point.

Usage:
    python studio.py doctor
    python studio.py project create "My Short"
    python studio.py run --project <id> --kind short "A vertical short..."
    python studio.py web

See `python studio.py --help`.
"""
from __future__ import annotations

from zero.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
