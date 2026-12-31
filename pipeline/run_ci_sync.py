"""CI runner for General Deals daily GitHub Pages sync with Broken-Scrape Alarm ($0)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "pipeline" / "src"
DATA_DIR = ROOT / "pipeline" / "data"
DOCS_DIR = ROOT / "docs"
HEALTH_PATH = DOCS_DIR / "health_status.json"

sys.path.insert(0, str(SRC_DIR))

from blagoslov333.ingest import DB_PATH, run_full_ingest  # noqa: E402
from blagoslov333.mobile_bundle import export_mobile_bundle  # noqa: E402


def _append_summary(md: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")


def _evaluate_health(prev_health: dict, route_counts: dict[str, int], counts: dict[str, int]) -> dict:
    prev_routes: dict[str, int] = prev_health.get("route_counts", {})
    broken_routes: list[dict] = []
    degraded_routes: list[dict] = []

    for route, cur in sorted(route_counts.items()):
        prev = int(prev_routes.get(route, 0))
        if cur == 0:
            broken_routes.append({"route": route, "current": cur, "previous": prev, "reason": "returned_zero"})
        elif prev >= 10 and cur < prev * 0.5:
            degraded_routes.append({"route": route, "current": cur, "previous": prev, "reason": "dropped_over_50pct"})

    safety_ok = counts["offers_canonical"] >= 1500 and counts["shops"] >= 10
    status = "critical" if not safety_ok else ("degraded" if (broken_routes or degraded_routes) else "ok")
    return {
        "checked_at": datetime.now(ZoneInfo("Europe/Sofia")).isoformat(timespec="seconds"),
        "status": status,
        "safety_floor_passed": safety_ok,
        "counts": counts,
        "route_counts": route_counts,
        "broken_routes": broken_routes,
        "degraded_routes": degraded_routes,
    }


def main() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    prev_health = {}
    if HEALTH_PATH.exists():
        try:
            prev_health = json.loads(HEALTH_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev_health = {}

    out_mobile = DATA_DIR / "mobile"
    ingest_res = run_full_ingest(fresh=True)
    manifest = export_mobile_bundle(source_db=DB_PATH, out_dir=out_mobile, city="Варна")
    counts = manifest["counts"]
    route_counts = ingest_res.get("route_counts", {})
    health = _evaluate_health(prev_health, route_counts, counts)
    health["bundle_version"] = manifest["bundle_version"]
    health["cities"] = manifest.get("cities", [])

    HEALTH_PATH.write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")

    # Emit GitHub Actions annotations & step summary
    md_lines = [
        f"### General Deals Scrape Health: `{health['status'].upper()}`",
        f"- Offers: **{counts['offers_canonical']}** · Shops: **{counts['shops']}** · Stores: **{counts['stores']}** · Variants: **{counts['offer_variants']}**",
        "| Route | Count | Status |",
        "|---|---:|---|",
    ]
    broken_set = {b["route"] for b in health["broken_routes"]}
    degraded_set = {d["route"] for d in health["degraded_routes"]}
    for r, n in sorted(route_counts.items()):
        flag = "BROKEN (0)" if r in broken_set else ("DEGRADED (>50% drop)" if r in degraded_set else "OK")
        md_lines.append(f"| {r} | {n} | {flag} |")
        if r in broken_set:
            print(f"::error title=Broken scrape route::{r} returned 0 offers (alarm!)")
        elif r in degraded_set:
            print(f"::warning title=Degraded scrape route::{r} dropped >50% to {n} offers")
    _append_summary("\n".join(md_lines))

    if not health["safety_floor_passed"]:
        print("::error title=Safety floor failed::Keeping previous healthy catalog intact.")
        raise SystemExit(
            f"Safety floor failed: offers={counts['offers_canonical']}, shops={counts['shops']}. Keeping previous docs/ intact."
        )

    for fn in ("manifest.json", "varna_mobile.sqlite.gz", "varna_bundle.json.gz"):
        src = out_mobile / fn
        dst = DOCS_DIR / fn
        shutil.copy2(src, dst)
        print(f"Published {dst} ({dst.stat().st_size} B)")


if __name__ == "__main__":
    main()
