"""Static-edge multi-city mobile bundle exporter for General Deals (SQLite FTS5 + $0 CDN)."""

from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from blagoslov333.cities import CITIES_DATA
from blagoslov333.contracts import CAPABILITIES, FUEL_PRICES_VARNA_EUR, SCHEMA_VERSION
from blagoslov333.ingest import DB_PATH, REPO_ROOT

SOFIA_TZ = ZoneInfo("Europe/Sofia")
MOBILE_DIR = REPO_ROOT / "data" / "mobile"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def export_mobile_bundle(
    source_db: Path = DB_PATH,
    out_dir: Path = MOBILE_DIR,
    *,
    city: str = "Варна",
) -> dict[str, Any]:
    """Build versioned offline Android bundle with multi-city data, FTS5, health metadata & SHA-256."""
    out_dir.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(source_db)
    src.row_factory = sqlite3.Row

    meta_rows = {r["key"]: r["value"] for r in src.execute("SELECT key, value FROM ingest_meta")}
    city_names = [c["name"] for c in CITIES_DATA]
    ph_cities = ",".join("?" for _ in city_names)

    shops = [dict(r) for r in src.execute("SELECT * FROM shops WHERE in_varna = 1 OR offers_count > 0 ORDER BY offers_count DESC")]
    brochures = [dict(r) for r in src.execute("SELECT * FROM brochures ORDER BY offers_linked DESC, pages DESC")]
    stores = [
        dict(r)
        for r in src.execute(
            f"SELECT * FROM stores WHERE city IN ({ph_cities}) ORDER BY city, shop_slug, id",
            city_names,
        )
    ]
    offers = [
        dict(r)
        for r in src.execute(
            f"SELECT * FROM offers WHERE city IN ({ph_cities}) ORDER BY discount_pct DESC, savings_eur DESC, promo_price_eur ASC",
            city_names,
        )
    ]
    fam_ids = {o["family_id"] for o in offers if o.get("family_id")}
    variants: list[dict[str, Any]] = []
    if fam_ids:
        id_list = list(fam_ids)
        # Chunk to stay safely below SQLite variable limit
        for i in range(0, len(id_list), 400):
            chunk = id_list[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            variants.extend(
                dict(r)
                for r in src.execute(
                    f"SELECT * FROM offer_variants WHERE family_id IN ({ph}) ORDER BY family_id, variant_label",
                    chunk,
                )
            )
    src.close()

    # Count real offers & stores per city
    offers_by_city: dict[str, int] = {c["name"]: 0 for c in CITIES_DATA}
    for o in offers:
        if o["city"] in offers_by_city:
            offers_by_city[o["city"]] += 1
    stores_by_city: dict[str, int] = {c["name"]: 0 for c in CITIES_DATA}
    for s in stores:
        if s["city"] in stores_by_city:
            stores_by_city[s["city"]] += 1

    # 1. Build clean Room/SQLite FTS5 mobile database (multi-city as data!)
    mob_db_path = out_dir / "varna_mobile.sqlite"
    if mob_db_path.exists():
        mob_db_path.unlink()
    dst = sqlite3.connect(mob_db_path)
    dst.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE cities (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ekatte TEXT NOT NULL,
            default_lat REAL NOT NULL,
            default_lon REAL NOT NULL,
            transit_ticket_eur REAL NOT NULL,
            fuel_source TEXT NOT NULL,
            offers_count INTEGER NOT NULL,
            stores_count INTEGER NOT NULL
        );
        CREATE TABLE city_presets (
            id TEXT PRIMARY KEY,
            city_id TEXT NOT NULL,
            city_name TEXT NOT NULL,
            label TEXT NOT NULL,
            short_label TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            sort_order INTEGER NOT NULL
        );
        CREATE TABLE fuel_prices (
            fuel_type TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            unit TEXT NOT NULL,
            price_eur REAL NOT NULL,
            default_consumption REAL NOT NULL,
            mode TEXT NOT NULL,
            fixed_cost_eur REAL NOT NULL,
            speed_kmh REAL NOT NULL,
            source TEXT NOT NULL
        );
        CREATE TABLE shops (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            website TEXT NOT NULL,
            in_varna INTEGER NOT NULL,
            varna_stores_count INTEGER NOT NULL,
            offers_count INTEGER NOT NULL
        );
        CREATE TABLE brochures (
            id TEXT PRIMARY KEY,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            title TEXT NOT NULL,
            valid_from TEXT NOT NULL,
            valid_until TEXT NOT NULL,
            pages INTEGER NOT NULL,
            format TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            url TEXT NOT NULL,
            offers_linked INTEGER NOT NULL
        );
        CREATE TABLE stores (
            id INTEGER PRIMARY KEY,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            store_name TEXT NOT NULL,
            address TEXT NOT NULL,
            city TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            source TEXT NOT NULL
        );
        CREATE TABLE offers (
            id TEXT PRIMARY KEY,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            product_name TEXT NOT NULL,
            brand_canonical TEXT NOT NULL,
            category_group TEXT NOT NULL,
            category_detail TEXT NOT NULL,
            promo_price_eur REAL NOT NULL,
            regular_price_eur REAL,
            market_baseline_eur REAL,
            discount_pct REAL NOT NULL,
            savings_eur REAL NOT NULL,
            pack_qty REAL,
            pack_unit TEXT NOT NULL,
            unit_price_eur REAL,
            unit_price_label TEXT NOT NULL,
            family_id TEXT NOT NULL,
            variant_count INTEGER NOT NULL,
            valid_from TEXT NOT NULL,
            valid_until TEXT NOT NULL,
            brochure_title TEXT NOT NULL,
            source_route TEXT NOT NULL,
            sources_json TEXT NOT NULL,
            product_url TEXT NOT NULL,
            city TEXT NOT NULL,
            varna_store_count INTEGER NOT NULL,
            loyalty_required INTEGER NOT NULL
        );
        CREATE TABLE offer_variants (
            id TEXT PRIMARY KEY,
            family_id TEXT NOT NULL,
            shop_slug TEXT NOT NULL,
            product_name TEXT NOT NULL,
            variant_label TEXT NOT NULL,
            promo_price_eur REAL NOT NULL,
            regular_price_eur REAL,
            discount_pct REAL NOT NULL,
            savings_eur REAL NOT NULL,
            unit_price_label TEXT NOT NULL,
            product_url TEXT NOT NULL,
            source_route TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE offers_fts USING fts5(
            id UNINDEXED,
            product_name,
            shop_name,
            category_group,
            category_detail,
            brand_canonical,
            tokenize='unicode61'
        );
        CREATE INDEX idx_m_offers_city ON offers(city);
        CREATE INDEX idx_m_offers_cat ON offers(category_group);
        CREATE INDEX idx_m_offers_shop ON offers(shop_slug);
        CREATE INDEX idx_m_offers_fam ON offers(family_id);
        CREATE INDEX idx_m_stores_city ON stores(city);
        CREATE INDEX idx_m_var_fam ON offer_variants(family_id);
        """
    )

    now_iso = datetime.now(SOFIA_TZ).isoformat(timespec="seconds")
    bundle_version = datetime.now(SOFIA_TZ).strftime("%Y.%m.%d.%H%M")
    dst.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        [
            *[(k, v) for k, v in meta_rows.items()],
            ("schema_version", str(SCHEMA_VERSION)),
            ("bundle_version", bundle_version),
            ("generated_at", now_iso),
            ("city", city),
            ("capabilities", json.dumps(list(CAPABILITIES), ensure_ascii=False)),
        ],
    )
    dst.executemany(
        "INSERT INTO cities VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                c["id"],
                c["name"],
                c["ekatte"],
                float(c["default_lat"]),
                float(c["default_lon"]),
                float(c["transit_ticket_eur"]),
                c["fuel_source"],
                offers_by_city.get(c["name"], 0),
                stores_by_city.get(c["name"], 0),
            )
            for c in CITIES_DATA
        ],
    )
    preset_rows = []
    for c in CITIES_DATA:
        for idx, p in enumerate(c["presets"]):
            preset_rows.append(
                (p["id"], c["id"], c["name"], p["label"], p["short_label"], float(p["lat"]), float(p["lon"]), idx)
            )
    dst.executemany("INSERT INTO city_presets VALUES (?,?,?,?,?,?,?,?)", preset_rows)

    dst.executemany(
        "INSERT INTO fuel_prices VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                k,
                v["label"],
                v["unit"],
                float(v["price_eur"]),
                float(v["default_consumption"]),
                v["mode"],
                float(v.get("fixed_cost_eur", 0.0)),
                float(v.get("speed_kmh", 28.0)),
                v["source"],
            )
            for k, v in FUEL_PRICES_VARNA_EUR.items()
        ],
    )
    dst.executemany(
        "INSERT INTO shops VALUES (?,?,?,?,?,?,?)",
        [(s["slug"], s["name"], s["sector"], s["website"], s["in_varna"], s["varna_stores_count"], s["offers_count"]) for s in shops],
    )
    dst.executemany(
        "INSERT INTO brochures VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            (b["id"], b["shop_slug"], b["shop_name"], b["title"], b["valid_from"], b["valid_until"], b["pages"], b["format"], b["extraction_method"], b["url"], b["offers_linked"])
            for b in brochures
        ],
    )
    dst.executemany(
        "INSERT INTO stores VALUES (?,?,?,?,?,?,?,?,?)",
        [(s["id"], s["shop_slug"], s["shop_name"], s["store_name"], s["address"], s["city"], s["lat"], s["lon"], s["source"]) for s in stores],
    )
    dst.executemany(
        "INSERT INTO offers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                o["id"],
                o["shop_slug"],
                o["shop_name"],
                o["product_name"],
                o.get("brand_canonical", ""),
                o["category_group"],
                o["category_detail"],
                o["promo_price_eur"],
                o["regular_price_eur"],
                o["market_baseline_eur"],
                o["discount_pct"],
                o["savings_eur"],
                o.get("pack_qty"),
                o.get("pack_unit", ""),
                o.get("unit_price_eur"),
                o.get("unit_price_label", ""),
                o.get("family_id", ""),
                int(o.get("variant_count") or 1),
                o["valid_from"],
                o["valid_until"],
                o["brochure_title"],
                o["source_route"],
                o.get("sources_json", "[]"),
                o["product_url"],
                o["city"],
                o["varna_store_count"],
                o["loyalty_required"],
            )
            for o in offers
        ],
    )
    dst.executemany(
        "INSERT INTO offer_variants VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                v["id"],
                v["family_id"],
                v["shop_slug"],
                v["product_name"],
                v["variant_label"],
                v["promo_price_eur"],
                v["regular_price_eur"],
                v["discount_pct"],
                v["savings_eur"],
                v["unit_price_label"],
                v["product_url"],
                v["source_route"],
            )
            for v in variants
        ],
    )
    dst.executemany(
        "INSERT INTO offers_fts (id, product_name, shop_name, category_group, category_detail, brand_canonical) VALUES (?,?,?,?,?,?)",
        [
            (
                o["id"],
                o["product_name"],
                o["shop_name"],
                o["category_group"],
                o["category_detail"],
                o.get("brand_canonical", ""),
            )
            for o in offers
        ],
    )
    dst.commit()
    dst.execute("VACUUM")
    dst.close()

    sqlite_bytes = mob_db_path.read_bytes()
    sqlite_gz_bytes = gzip.compress(sqlite_bytes, compresslevel=9)
    sqlite_gz_path = out_dir / "varna_mobile.sqlite.gz"
    sqlite_gz_path.write_bytes(sqlite_gz_bytes)

    # 2. Compact JSON gzip bundle for default city (<150 KB target for fast fallback)
    primary_offers = [o for o in offers if o["city"] == city]
    primary_stores = [s for s in stores if s["city"] == city]
    compact_payload = {
        "schema_version": SCHEMA_VERSION,
        "bundle_version": bundle_version,
        "city": city,
        "cities": [{"id": c["id"], "name": c["name"], "offers": offers_by_city.get(c["name"], 0)} for c in CITIES_DATA],
        "fuel_prices": {k: {"p": v["price_eur"], "c": v["default_consumption"], "m": v["mode"]} for k, v in FUEL_PRICES_VARNA_EUR.items()},
        "stores": [[s["shop_slug"], s["store_name"], s["lat"], s["lon"]] for s in primary_stores],
        "offers": [
            [
                o["id"],
                o["shop_slug"],
                o["product_name"],
                o["category_group"],
                o["promo_price_eur"],
                o["regular_price_eur"],
                o["discount_pct"],
                o["savings_eur"],
                o.get("unit_price_label", ""),
                o.get("family_id", ""),
                int(o.get("variant_count") or 1),
                o["valid_until"],
            ]
            for o in primary_offers
        ],
    }
    json_raw = json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    json_gz = gzip.compress(json_raw, compresslevel=9)
    json_gz_path = out_dir / "varna_bundle.json.gz"
    json_gz_path.write_bytes(json_gz)

    # 3. Manifest with SHA-256 verification + multi-city counts
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "bundle_version": bundle_version,
        "generated_at": now_iso,
        "city": city,
        "extra_spend_usd": 0.0,
        "capabilities": list(CAPABILITIES),
        "fuel_prices_varna_eur": FUEL_PRICES_VARNA_EUR,
        "cities": [
            {"id": c["id"], "name": c["name"], "offers": offers_by_city.get(c["name"], 0), "stores": stores_by_city.get(c["name"], 0)}
            for c in CITIES_DATA
        ],
        "counts": {
            "shops": len(shops),
            "brochures": len(brochures),
            "stores": len(stores),
            "offers_canonical": len(offers),
            "offers_primary_city": len(primary_offers),
            "offer_variants": len(variants),
        },
        "files": {
            "sqlite_gz": {
                "filename": "varna_mobile.sqlite.gz",
                "raw_bytes": len(sqlite_bytes),
                "gzip_bytes": len(sqlite_gz_bytes),
                "sha256": _sha256_bytes(sqlite_gz_bytes),
            },
            "json_gz": {
                "filename": "varna_bundle.json.gz",
                "raw_bytes": len(json_raw),
                "gzip_bytes": len(json_gz),
                "sha256": _sha256_bytes(json_gz),
            },
        },
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    android_assets = REPO_ROOT / "android" / "app" / "src" / "main" / "assets"
    if android_assets.exists():
        shutil.copy2(sqlite_gz_path, android_assets / "varna_mobile.sqlite.gz")
        shutil.copy2(manifest_path, android_assets / "manifest.json")

    return manifest


if __name__ == "__main__":
    print(json.dumps(export_mobile_bundle(), ensure_ascii=False, indent=2))
