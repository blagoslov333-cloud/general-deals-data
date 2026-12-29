"""CI runner for General Deals daily GitHub Pages catalog sync ($0).

Enforces safety floor so a temporary outage never overwrites a healthy catalog.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "pipeline" / "src"
DATA_DIR = ROOT / "pipeline" / "data"
DOCS_DIR = ROOT / "docs"

sys.path.insert(0, str(SRC_DIR))

from blagoslov333.ingest import DB_PATH, run_full_ingest  # noqa: E402
from blagoslov333.mobile_bundle import export_mobile_bundle  # noqa: E402


def main() -> None:
    out_mobile = DATA_DIR / "mobile"
    ingest_res = run_full_ingest(fresh=True)
    manifest = export_mobile_bundle(source_db=DB_PATH, out_dir=out_mobile, city="Варна")
    counts = manifest["counts"]
    print("INGEST:", json.dumps(ingest_res, ensure_ascii=False, indent=2))
    print("MANIFEST COUNTS:", json.dumps(counts, ensure_ascii=False))

    # Safety floor: never publish a degraded or empty bundle
    if counts["offers_canonical"] < 1500 or counts["shops"] < 10:
        raise SystemExit(
            f"Safety floor failed: offers={counts['offers_canonical']}, shops={counts['shops']}. Keeping previous docs/ intact."
        )

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    for fn in ("manifest.json", "varna_mobile.sqlite.gz", "varna_bundle.json.gz"):
        src = out_mobile / fn
        dst = DOCS_DIR / fn
        shutil.copy2(src, dst)
        print(f"Published {dst} ({dst.stat().st_size} B)")


if __name__ == "__main__":
    main()
