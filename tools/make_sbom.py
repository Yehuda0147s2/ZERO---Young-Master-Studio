"""Generate SBOM.json (CycloneDX 1.5) from the actually-installed packages.

Run from the repository root:

    python tools/make_sbom.py

Versions come from importlib.metadata of the active environment — the SBOM
never claims a version that is not installed. Declared-but-absent packages
are reported with an empty version and a note instead of being invented.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (PyPI name, display name)
PACKAGES = (
    ("Flask", "Flask"),
    ("numpy", "numpy"),
    ("Pillow", "Pillow"),
    ("PyYAML", "PyYAML"),
    ("yt-dlp", "yt-dlp"),
)


def main() -> int:
    import sys

    sys.path.insert(0, str(ROOT))
    from zero import VERSION

    components = []
    for dist_name, display in PACKAGES:
        try:
            version = metadata.version(dist_name)
            note = ""
        except metadata.PackageNotFoundError:
            version = ""
            note = "declared in requirements.txt; not installed in generation env"
        component = {
            "type": "library",
            "name": display,
            "version": version,
            "purl": f"pkg:pypi/{dist_name.lower()}@{version}" if version else f"pkg:pypi/{dist_name.lower()}",
        }
        if note:
            component["properties"] = [{"name": "zero:note", "value": note}]
        components.append(component)

    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'zero-young-master-studio/' + VERSION)}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": [{"vendor": "ZERO", "name": "tools/make_sbom.py", "version": VERSION}],
            "component": {
                "type": "application",
                "name": "ZERO — Young Master 3D Studio",
                "version": VERSION,
                "purl": f"pkg:generic/zero-young-master-studio@{VERSION}",
            },
        },
        "components": components,
    }
    out = ROOT / "SBOM.json"
    out.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} (ZERO {VERSION}, {len(components)} components)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
