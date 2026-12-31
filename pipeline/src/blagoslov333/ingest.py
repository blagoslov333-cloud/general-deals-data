"""Multi-route live offer & brochure ingestor for Blagoslov333 ($0 extra spend)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import statistics
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from blagoslov333 import EUR_TO_BGN
from blagoslov333.categories import classify_text_category, map_kzp_category
from blagoslov333.cities import CITIES_DATA, EKATTE_TO_CITY
from blagoslov333.contracts import SCHEMA_VERSION
from blagoslov333.normalize import normalize_dedup_and_cluster

SOFIA_TZ = ZoneInfo("Europe/Sofia")
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
DB_PATH = DATA_DIR / "offers.sqlite"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
}

# Canonical chain normalization table: (slug, display_name, sector, website)
CHAIN_META: dict[str, tuple[str, str, str]] = {
    "kaufland": ("Kaufland", "Хипермаркет", "https://www.kaufland.bg/aktualni-predlozheniya/oferti.html"),
    "lidl": ("Lidl", "Супермаркет", "https://www.lidl.bg/c/broshura/s10020060"),
    "billa": ("BILLA", "Супермаркет", "https://www.billa.bg/promocii/sedmichna-broshura"),
    "burlex": ("Бурлекс (ЦБА)", "Супермаркет (Варна)", "https://www.cba.bg/brochures.php?type=sedmichni"),
    "bulmag": ("BulMag", "Супермаркет (Варна)", "https://bulmag.org/"),
    "metro": ("METRO", "Кеш енд Кери", "https://kolkostruva.bg/opendata"),
    "tmarket": ("T Market", "Супермаркет", "https://tmarketonline.bg/selection/produkti-v-akciya"),
    "trista": ("Триста", "Супермаркет (Варна)", "https://kolkostruva.bg/opendata"),
    "avanti": ("Аванти", "Супермаркет", "https://kolkostruva.bg/opendata"),
    "lilly": ("Lilly Drogerie", "Дрогерия", "https://lillydrogerie.bg/katalog"),
    "dm": ("dm България", "Дрогерия", "https://www.dm-drogeriemarkt.bg/"),
    "douglas": ("Douglas", "Парфюмерия", "https://kolkostruva.bg/opendata"),
    "travelfree": ("Travel FREE", "Магазин", "https://kolkostruva.bg/opendata"),
    "technopolis": ("Технополис", "Електроника", "https://www.technopolis.bg/bg/c/Promotions"),
    "praktiker": ("Praktiker", "Дом и ремонт", "https://praktiker.bg/bg/c/Promotions"),
    "technomarket": ("Техномаркет", "Електроника", "https://www.technomarket.bg/promocii/ot-broshurata"),
    "zora": ("Зора", "Техника", "https://zora.bg/page/natsionalna-broshura"),
    "fantastico": ("Фантастико", "Супермаркет (София/БГ)", "https://kolkostruva.bg/opendata"),
    "kam": ("KAM Market", "Дискаунтър (БГ)", "https://www.kam-market.bg/"),
    "hitmax": ("HIT-MAX", "Хипермаркет (София)", "https://kolkostruva.bg/opendata"),
    "apteki": ("Аптеки (КЗП)", "Аптека", "https://kolkostruva.bg/opendata"),
    "user_upload": ("Качена брошура", "Потребителски файл", ""),
}

# Verified Varna fallback coordinates for chains with sparse OSM tags (from OSM + KZP addresses)
VARNA_VERIFIED_FALLBACK_STORES: list[dict[str, Any]] = [
    {"shop_slug": "metro", "store_name": "Метро Варна (Владиславово)", "address": "кв. Владиславово, ул. Западна обиколна", "lat": 43.23106, "lon": 27.86303},
    {"shop_slug": "praktiker", "store_name": "Praktiker Варна", "address": "бул. Република 55", "lat": 43.22060, "lon": 27.87310},
    {"shop_slug": "technopolis", "store_name": "Технополис Варна (Република)", "address": "бул. Република 55", "lat": 43.23244, "lon": 27.86488},
    {"shop_slug": "technopolis", "store_name": "Технополис Варна (Grand Mall)", "address": "ул. Андрей Сахаров 2", "lat": 43.21890, "lon": 27.89860},
    {"shop_slug": "technomarket", "store_name": "Техномаркет Варна (бул. Цар Освободител)", "address": "бул. Цар Освободител", "lat": 43.21814, "lon": 27.89810},
    {"shop_slug": "zora", "store_name": "Зора Варна (Ритейл Парк)", "address": "бул. Република / Младост", "lat": 43.22350, "lon": 27.87320},
    {"shop_slug": "tmarket", "store_name": "T Market Варна (Владиславово)", "address": "ж.к. Владислав Варненчик, бл. 207", "lat": 43.24320, "lon": 27.84580},
    {"shop_slug": "tmarket", "store_name": "T Market Варна (Възраждане)", "address": "ж.к. Възраждане", "lat": 43.22980, "lon": 27.87560},
    {"shop_slug": "trista", "store_name": "Триста Варна (Център / Левски)", "address": "гр. Варна", "lat": 43.21650, "lon": 27.91820},
    {"shop_slug": "avanti", "store_name": "Аванти Варна (Студентска)", "address": "ул. Студентска", "lat": 43.22450, "lon": 27.92571},
    {"shop_slug": "douglas", "store_name": "Douglas Варна (Grand Mall)", "address": "ул. Андрей Сахаров 2, Grand Mall", "lat": 43.21880, "lon": 27.89840},
    {"shop_slug": "travelfree", "store_name": "Travel FREE Варна", "address": "гр. Варна", "lat": 43.20720, "lon": 27.91450},
]


def _norm_kzp_chain(filename: str) -> str | None:
    low = filename.lower()
    if "кауфланд" in low or "kaufland" in low:
        return "kaufland"
    if "лидл" in low or "lidl" in low:
        return "lidl"
    if "билла" in low or "billa" in low:
        return "billa"
    if "бурлекс" in low or "цба" in low:
        return "burlex"
    if "bulmag" in low or "булмаг" in low or "трънчев" in low:
        return "bulmag"
    if "метро" in low or "metro" in low:
        return "metro"
    if "t market" in low or "максима" in low:
        return "tmarket"
    if "триста" in low:
        return "trista"
    if "аванти" in low:
        return "avanti"
    if "lilly" in low or "лили" in low:
        return "lilly"
    if "дм българия" in low:
        return "dm"
    if "douglas" in low or "дъглас" in low:
        return "douglas"
    if "travel free" in low:
        return "travelfree"
    if "фантастико" in low:
        return "fantastico"
    if "kam" in low or "кам " in low:
        return "kam"
    if "hit-max" in low or "хит хипермаркет" in low:
        return "hitmax"
    if "аптек" in low or "фарм" in low:
        return "apteki"
    return None


def _parse_eur(text: str) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d[\d\s]*[.,]\d{2}|\d+)", text.replace("\xa0", " "))
    if not m:
        return None
    raw = m.group(1).replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        return round(val, 2) if 0.01 <= val <= 25000.0 else None
    except ValueError:
        return None


def _normalize_key(name: str) -> str:
    s = re.sub(r"[^a-zа-я0-9]+", " ", (name or "").lower()).strip()
    return re.sub(r"\s+", " ", s)[:96]


def _make_offer_id(shop_slug: str, source_route: str, code_or_name: str) -> str:
    h = hashlib.sha1(f"{shop_slug}|{source_route}|{code_or_name}".encode("utf-8")).hexdigest()[:14]
    return f"{shop_slug}_{h}"


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        DROP TABLE IF EXISTS offer_variants;
        DROP TABLE IF EXISTS offers;
        DROP TABLE IF EXISTS brochures;
        DROP TABLE IF EXISTS stores;
        DROP TABLE IF EXISTS shops;
        DROP TABLE IF EXISTS ingest_meta;

        CREATE TABLE shops (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            website TEXT NOT NULL,
            in_varna INTEGER NOT NULL DEFAULT 1,
            varna_stores_count INTEGER NOT NULL DEFAULT 0,
            offers_count INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE brochures (
            id TEXT PRIMARY KEY,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            title TEXT NOT NULL,
            valid_from TEXT NOT NULL,
            valid_until TEXT NOT NULL,
            pages INTEGER NOT NULL DEFAULT 0,
            format TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            url TEXT NOT NULL,
            offers_linked INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE stores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            store_name TEXT NOT NULL,
            address TEXT NOT NULL,
            city TEXT NOT NULL DEFAULT 'Варна',
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            source TEXT NOT NULL
        );

        CREATE TABLE offers (
            id TEXT PRIMARY KEY,
            shop_slug TEXT NOT NULL,
            shop_name TEXT NOT NULL,
            product_name TEXT NOT NULL,
            normalized_key TEXT NOT NULL,
            brand_canonical TEXT NOT NULL DEFAULT '',
            category_group TEXT NOT NULL,
            category_detail TEXT NOT NULL,
            promo_price_eur REAL NOT NULL,
            regular_price_eur REAL,
            market_baseline_eur REAL,
            discount_pct REAL NOT NULL DEFAULT 0.0,
            savings_eur REAL NOT NULL DEFAULT 0.0,
            pack_qty REAL,
            pack_unit TEXT NOT NULL DEFAULT '',
            unit_price_eur REAL,
            unit_price_label TEXT NOT NULL DEFAULT '',
            family_id TEXT NOT NULL DEFAULT '',
            variant_count INTEGER NOT NULL DEFAULT 1,
            unit_hint TEXT NOT NULL DEFAULT '',
            valid_from TEXT NOT NULL,
            valid_until TEXT NOT NULL,
            brochure_title TEXT NOT NULL,
            source_route TEXT NOT NULL,
            sources_json TEXT NOT NULL DEFAULT '[]',
            product_url TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT 'Варна',
            varna_store_count INTEGER NOT NULL DEFAULT 1,
            loyalty_required INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE offer_variants (
            id TEXT PRIMARY KEY,
            family_id TEXT NOT NULL,
            shop_slug TEXT NOT NULL,
            product_name TEXT NOT NULL,
            variant_label TEXT NOT NULL,
            promo_price_eur REAL NOT NULL,
            regular_price_eur REAL,
            discount_pct REAL NOT NULL DEFAULT 0.0,
            savings_eur REAL NOT NULL DEFAULT 0.0,
            unit_price_label TEXT NOT NULL DEFAULT '',
            product_url TEXT NOT NULL DEFAULT '',
            source_route TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE ingest_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE INDEX idx_offers_shop ON offers(shop_slug);
        CREATE INDEX idx_offers_cat ON offers(category_group);
        CREATE INDEX idx_offers_city ON offers(city);
        CREATE INDEX idx_offers_fam ON offers(family_id);
        CREATE INDEX idx_offers_disc ON offers(discount_pct DESC, savings_eur DESC);
        CREATE INDEX idx_variants_fam ON offer_variants(family_id);
        """
    )
    return conn


def _fetch_cached(
    client: httpx.Client,
    url: str,
    cache_name: str,
    *,
    binary: bool = False,
    fresh: bool = False,
    seed_path: Path | None = None,
) -> bytes | str | None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CACHE_DIR / cache_name
    if not fresh and cpath.exists() and cpath.stat().st_size > 200:
        return cpath.read_bytes() if binary else cpath.read_text(encoding="utf-8", errors="replace")
    if not fresh and seed_path and seed_path.exists() and seed_path.stat().st_size > 200:
        shutil.copy2(seed_path, cpath)
        return cpath.read_bytes() if binary else cpath.read_text(encoding="utf-8", errors="replace")
    try:
        r = client.get(url, timeout=35.0)
        if r.status_code == 200 and len(r.content) > 100:
            cpath.write_bytes(r.content)
            return r.content if binary else r.text
    except Exception:
        pass
    return None


def parse_uploaded_pdf_offers(
    pdf_bytes: bytes,
    *,
    shop_slug: str = "user_upload",
    shop_name: str = "Качена брошура",
    brochure_title: str = "Потребителска PDF брошура",
    valid_from: str = "2026-12-28",
    valid_until: str = "2027-01-03",
    source_route: str = "User PDF (pypdf, $0)",
    max_pages: int = 66,
) -> list[dict[str, Any]]:
    """Extract structured offers from vector-text brochure PDFs using $0 pypdf."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    offers: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    # Pattern matching Bulgarian brochure price pairs like "0.79€ -31% 1.15 €" or "0.25€ 0.39 € ... 35%"
    price_pair_re = re.compile(
        r"(?P<p1>\d+[.,]\d{2})\s*€\s*(?:(?P<disc>-\s*\d{1,2}\s*%)\s*)?(?P<p2>\d+[.,]\d{2})\s*€",
        re.I,
    )
    pct_re = re.compile(r"(\d{1,2})\s*%")

    for page_idx, page in enumerate(reader.pages[:max_pages], start=1):
        raw = page.extract_text() or ""
        if len(raw) < 30:
            continue
        clean = re.sub(r"\s+", " ", raw).strip()
        for m in price_pair_re.finditer(clean):
            p1 = float(m.group("p1").replace(",", "."))
            p2 = float(m.group("p2").replace(",", "."))
            if p1 <= 0.05 or p2 <= 0.05 or abs(p1 - p2) < 0.02:
                continue
            promo, reg = (p1, p2) if p1 < p2 else (p2, p1)
            disc = round((1.0 - promo / reg) * 100.0, 1)
            if disc < 5.0 or disc > 80.0:
                continue
            # Grab surrounding text window for product title
            before = clean[max(0, m.start() - 110) : m.start()].strip()
            after = clean[m.end() : min(len(clean), m.end() + 90)].strip()
            loyalty = 1 if ("lidl plus" in (before + " " + after).lower() or "kaufland card" in (before + " " + after).lower()) else 0
            # Clean title candidate: keep only the product right before the price pair
            cand_src = before
            cand_src = re.sub(r".*(?:€|лв\.|по-евтино|валидно|виж повече|lidl\.bg\S*|g/опаковка|g/бр\.|ml/опаковка|ml/бр\.)", "", cand_src, flags=re.I).strip(" -*•|/.,:")
            if len(cand_src) < 6:
                cand_src = re.sub(r"^(?:с\s+lidl\s+plus\s*\d+%?\s*по-евтино|-\d+%)\s*", "", after, flags=re.I)
                cand_src = re.split(r"\d+[.,]\d{2}\s*€", cand_src)[0].strip(" -*•|/.,:")
            cand = re.sub(r"\s+", " ", cand_src)[:85].strip()
            if len(cand) < 5 or not re.search(r"[А-Яа-яA-Za-z]{3,}", cand):
                continue
            if any(bad in cand.lower() for bad in ("при сметка над", "отключи своя", "виж повече", "страница", "телефон")):
                continue
            nk = _normalize_key(cand)
            if nk in seen_names:
                continue
            seen_names.add(nk)
            grp, det = classify_text_category(cand)
            offers.append(
                {
                    "id": _make_offer_id(shop_slug, source_route, f"p{page_idx}_{nk}_{promo}"),
                    "shop_slug": shop_slug,
                    "shop_name": shop_name,
                    "product_name": cand,
                    "normalized_key": nk,
                    "category_group": grp,
                    "category_detail": det,
                    "promo_price_eur": round(promo, 2),
                    "regular_price_eur": round(reg, 2),
                    "market_baseline_eur": None,
                    "discount_pct": disc,
                    "savings_eur": round(reg - promo, 2),
                    "unit_hint": f"стр. {page_idx}",
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                    "brochure_title": brochure_title,
                    "source_route": source_route,
                    "product_url": CHAIN_META.get(shop_slug, ("", "", ""))[2],
                    "city": "Варна",
                    "varna_store_count": 8 if shop_slug == "lidl" else 1,
                    "loyalty_required": loyalty,
                }
            )
    return offers


def ingest_kolkostruva(
    client: httpx.Client, *, fresh: bool = False, scratch_dir: Path | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[int, float]]:
    """Ingest official KZP Open Data ZIP (multi-city: Varna, Sofia, Plovdiv, Burgas + nationwide chains)."""
    seed_zip = (scratch_dir / "kolkostruva_latest.zip") if scratch_dir else None
    today = datetime.now(SOFIA_TZ).date()
    candidate_dates = [(today - timedelta(days=i)).isoformat() for i in range(0, 6)]
    zip_date = candidate_dates[0]
    raw_zip = None
    for dt in candidate_dates:
        raw_zip = _fetch_cached(
            client,
            f"https://kolkostruva.bg/opendata_files/{dt}.zip",
            f"kolkostruva_{dt}.zip",
            binary=True,
            fresh=fresh,
            seed_path=seed_zip if dt == candidate_dates[0] else None,
        )
        if raw_zip and raw_zip[:2] == b"PK":
            zip_date = dt
            break

    if not raw_zip:
        return [], {"status": "unavailable"}, {}

    try:
        zip_valid_until = (datetime.fromisoformat(zip_date).date() + timedelta(days=6)).isoformat()
    except ValueError:
        zip_valid_until = (today + timedelta(days=6)).isoformat()

    # Aggregate Varna deduplicated offers + multi-city offers (Sofia, Plovdiv, Burgas) + category baselines
    varna_grouped: dict[tuple[str, str], dict[str, Any]] = {}
    other_city_grouped: dict[str, dict[tuple[str, str], dict[str, Any]]] = defaultdict(dict)
    national_extra: dict[tuple[str, str], dict[str, Any]] = {}
    cat_regular_prices: dict[int, list[float]] = defaultdict(list)

    stats = {
        "zip_date": zip_date,
        "total_chains_national": 0,
        "total_rows_national": 0,
        "total_promos_national": 0,
        "varna_chains_count": 0,
        "varna_raw_rows": 0,
        "varna_raw_promos": 0,
        "varna_unique_stores": 0,
    }
    varna_chain_set: set[str] = set()
    varna_store_set: set[tuple[str, str]] = set()

    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        for fname in sorted(zf.namelist()):
            if not fname.lower().endswith(".csv"):
                continue
            stats["total_chains_national"] += 1
            slug = _norm_kzp_chain(fname)
            raw = zf.read(fname)
            txt = None
            for enc in ("utf-8-sig", "utf-8", "cp1251"):
                try:
                    txt = raw.decode(enc)
                    break
                except Exception:
                    pass
            if txt is None:
                txt = raw.decode("utf-8", errors="replace")
            lines = txt.splitlines()
            if not lines:
                continue
            delim = ";" if lines[0].count(";") > lines[0].count(",") else ","
            reader = csv.reader(io.StringIO(txt), delimiter=delim)
            next(reader, None)

            for row in reader:
                if len(row) < 7:
                    continue
                stats["total_rows_national"] += 1
                ekatte, store, prod, code, cat_raw, reg_s, promo_s = [x.strip() for x in row[:7]]
                if not prod:
                    continue
                try:
                    reg = float(reg_s.replace(",", ".")) if reg_s else 0.0
                    promo = float(promo_s.replace(",", ".")) if promo_s else 0.0
                except ValueError:
                    continue

                is_promo = promo > 0.01 and reg > promo and (1.0 - promo / reg) <= 0.85
                if is_promo:
                    stats["total_promos_national"] += 1

                is_varna = (ekatte == "10135") or ("варна" in store.lower())
                city_meta = EKATTE_TO_CITY.get(ekatte)
                if is_varna:
                    stats["varna_raw_rows"] += 1
                    varna_chain_set.add(fname)
                    varna_store_set.add((fname, store))
                    if reg > 0.05 and cat_raw.isdigit():
                        cat_regular_prices[int(cat_raw)].append(reg)
                    if is_promo:
                        stats["varna_raw_promos"] += 1
                        if slug:
                            key = (slug, code or _normalize_key(prod))
                            rec = varna_grouped.get(key)
                            if rec is None:
                                varna_grouped[key] = {
                                    "slug": slug,
                                    "prod": prod,
                                    "code": code,
                                    "cat_raw": cat_raw,
                                    "promo": promo,
                                    "regs": [reg],
                                    "stores": {store},
                                    "city": "Варна",
                                    "city_id": "varna",
                                }
                            else:
                                rec["promo"] = min(rec["promo"], promo)
                                rec["regs"].append(reg)
                                rec["stores"].add(store)
                elif is_promo and slug and city_meta and city_meta["id"] != "varna":
                    cid = city_meta["id"]
                    bucket = other_city_grouped[cid]
                    key = (slug, code or _normalize_key(prod))
                    rec = bucket.get(key)
                    if rec is None:
                        bucket[key] = {
                            "slug": slug,
                            "prod": prod,
                            "code": code,
                            "cat_raw": cat_raw,
                            "promo": promo,
                            "regs": [reg],
                            "stores": {store},
                            "city": city_meta["name"],
                            "city_id": cid,
                        }
                    else:
                        rec["promo"] = min(rec["promo"], promo)
                        rec["regs"].append(reg)
                        rec["stores"].add(store)
                elif is_promo and slug in ("fantastico", "kam", "hitmax", "apteki"):
                    # Keep nationwide unblocked chains (Fantastico/KAM/HIT-MAX/Pharmacies) cleanly tagged as България
                    key = (slug, code or _normalize_key(prod))
                    rec = national_extra.get(key)
                    if rec is None:
                        national_extra[key] = {
                            "slug": slug,
                            "prod": prod,
                            "code": code,
                            "cat_raw": cat_raw,
                            "promo": promo,
                            "regs": [reg],
                            "stores": {store},
                            "city": "България (извън Варна)",
                            "city_id": "bg",
                        }
                    else:
                        rec["promo"] = min(rec["promo"], promo)
                        rec["regs"].append(reg)
                        rec["stores"].add(store)

    stats["varna_chains_count"] = len(varna_chain_set)
    stats["varna_unique_stores"] = len(varna_store_set)

    # Category median regular prices in Varna (true market baseline!)
    cat_medians: dict[int, float] = {}
    for cid, prices in cat_regular_prices.items():
        if len(prices) >= 3:
            cat_medians[cid] = round(statistics.median(prices), 2)

    offers: list[dict[str, Any]] = []

    def _emit_group(grp_dict: dict[tuple[str, str], dict[str, Any]], max_per_chain: int | None = None):
        by_chain: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in grp_dict.values():
            reg_med = round(statistics.median(rec["regs"]), 2)
            promo = round(rec["promo"], 2)
            if reg_med <= promo:
                continue
            disc = round((1.0 - promo / reg_med) * 100.0, 1)
            sav = round(reg_med - promo, 2)
            slug = rec["slug"]
            sname, _, surl = CHAIN_META[slug]
            cgrp, cdet = map_kzp_category(rec["cat_raw"])
            cid_int = int(rec["cat_raw"]) if rec["cat_raw"].isdigit() else -1
            mkt_base = cat_medians.get(cid_int)
            city_id = rec.get("city_id", "varna")
            id_key = (rec["code"] or rec["prod"]) if city_id == "varna" else f"{city_id}_{rec['code'] or rec['prod']}"
            by_chain[slug].append(
                {
                    "id": _make_offer_id(slug, "kzp_opendata", id_key),
                    "shop_slug": slug,
                    "shop_name": sname,
                    "product_name": re.sub(r"\s+", " ", rec["prod"]).strip(),
                    "normalized_key": _normalize_key(rec["prod"]),
                    "category_group": cgrp,
                    "category_detail": cdet,
                    "promo_price_eur": promo,
                    "regular_price_eur": reg_med,
                    "market_baseline_eur": mkt_base,
                    "discount_pct": disc,
                    "savings_eur": sav,
                    "unit_hint": f"{len(rec['stores'])} обекта" if len(rec["stores"]) > 1 else "1 обект",
                    "valid_from": zip_date,
                    "valid_until": zip_valid_until,
                    "brochure_title": f"КЗП Отворени данни ({zip_date})",
                    "source_route": "КЗП Отворени данни (kolkostruva.bg)",
                    "product_url": surl,
                    "city": rec["city"],
                    "varna_store_count": len(rec["stores"]) if rec["city"] == "Варна" else 0,
                    "loyalty_required": 0,
                }
            )
        for slug, items in by_chain.items():
            items.sort(key=lambda x: (x["discount_pct"], x["savings_eur"]), reverse=True)
            offers.extend(items[:max_per_chain] if max_per_chain else items)

    _emit_group(varna_grouped, max_per_chain=None)
    for _cid, bucket in other_city_grouped.items():
        _emit_group(bucket, max_per_chain=45)
    _emit_group(national_extra, max_per_chain=120)
    return offers, stats, cat_medians


def ingest_kaufland_direct(
    client: httpx.Client, *, fresh: bool = False, scratch_dir: Path | None = None
) -> list[dict[str, Any]]:
    seed = (scratch_dir / "kaufland_oferti.html") if scratch_dir else None
    html = _fetch_cached(
        client,
        "https://www.kaufland.bg/aktualni-predlozheniya/oferti.html",
        "kaufland_oferti.html",
        fresh=fresh,
        seed_path=seed,
    )
    if not isinstance(html, str):
        return []
    soup = BeautifulSoup(html, "lxml")
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in soup.select(".k-product-tile"):
        price_el = card.select_one(".k-price-tag__price")
        if not price_el:
            continue
        promo = _parse_eur(price_el.get_text(" ", strip=True))
        if promo is None:
            continue
        t_el = card.select_one(".k-product-tile__title")
        s_el = card.select_one(".k-product-tile__subtitle")
        u_el = card.select_one(".k-product-tile__unit-price, .k-product-tile__baseprice")
        old_el = card.select_one(".k-price-tag__old-price")
        disc_el = card.select_one(".k-price-tag__discount")

        parts = [x.get_text(" ", strip=True) for x in (t_el, s_el) if x and x.get_text(strip=True)]
        name = re.sub(r"\s+", " ", " — ".join(parts)).strip()
        if len(name) < 3:
            continue
        old_p = _parse_eur(old_el.get_text(" ", strip=True)) if old_el else None
        if old_p is not None and old_p <= promo:
            old_p = None
        disc = 0.0
        if old_p and old_p > promo:
            disc = round((1.0 - promo / old_p) * 100.0, 1)
        elif disc_el:
            dm = re.search(r"(\d{1,2})\s*%", disc_el.get_text())
            if dm:
                disc = float(dm.group(1))
        sav = round(old_p - promo, 2) if (old_p and old_p > promo) else 0.0
        nk = _normalize_key(name)
        dedup_k = f"{nk}|{promo}"
        if dedup_k in seen:
            continue
        seen.add(dedup_k)

        card_txt = card.get_text(" ", strip=True).lower()
        loyalty = 1 if ("k-card" in card_txt or "kaufland card" in card_txt) else 0
        grp, det = classify_text_category(name)
        offers.append(
            {
                "id": _make_offer_id("kaufland", "kaufland_direct", dedup_k),
                "shop_slug": "kaufland",
                "shop_name": "Kaufland",
                "product_name": name,
                "normalized_key": nk,
                "category_group": grp,
                "category_detail": det,
                "promo_price_eur": promo,
                "regular_price_eur": old_p,
                "market_baseline_eur": None,
                "discount_pct": disc,
                "savings_eur": sav,
                "unit_hint": (u_el.get_text(" ", strip=True)[:40] if u_el else ""),
                "valid_from": "2026-12-28",
                "valid_until": "2027-01-03",
                "brochure_title": "Kaufland Седмична брошура 28.12.2026 – 03.01.2027",
                "source_route": "Kaufland Директно (kaufland.bg)",
                "product_url": "https://www.kaufland.bg/aktualni-predlozheniya/oferti.html",
                "city": "Варна",
                "varna_store_count": 5,
                "loyalty_required": loyalty,
            }
        )
    return offers


def ingest_lidl_brochure_pdf(client: httpx.Client, *, fresh: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch Lidl Schwarz Leaflets v4 JSON + parse current weekly 66p PDF via $0 pypdf."""
    meta_txt = _fetch_cached(
        client,
        "https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier=28-12-03-01&region_id=0",
        "lidl_flyer_28_12_03_01.json",
        fresh=fresh,
    )
    meta: dict[str, Any] = {}
    pdf_url = "https://assets.leaflets.schwarz/leaflets/pdfs/01a25fce-5830-79cf-bbf5-b9c5fd747655/ot-28-12-do-03-01-Sedmicni-predlozenia-00.pdf"
    if isinstance(meta_txt, str):
        try:
            flyer = json.loads(meta_txt).get("flyer", {})
            meta = {
                "title": f"Lidl {flyer.get('name', 'от 28.12. до 03.01.')}",
                "valid_from": flyer.get("offerStartDate") or flyer.get("startDate") or "2026-12-28",
                "valid_until": flyer.get("offerEndDate") or flyer.get("endDate") or "2027-01-03",
                "pages": len(flyer.get("pages") or []),
                "pdf_url": flyer.get("pdfUrl") or pdf_url,
            }
            pdf_url = meta["pdf_url"]
        except Exception:
            pass
    pdf_bytes = _fetch_cached(client, pdf_url, "lidl_weekly_28_12_03_01.pdf", binary=True, fresh=fresh)
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF"):
        return [], meta
    offers = parse_uploaded_pdf_offers(
        pdf_bytes,
        shop_slug="lidl",
        shop_name="Lidl",
        brochure_title=meta.get("title", "Lidl Седмична брошура 28.12 – 03.01"),
        valid_from=meta.get("valid_from", "2026-12-28"),
        valid_until=meta.get("valid_until", "2027-01-03"),
        source_route="Lidl PDF + Schwarz API (pypdf, $0)",
    )
    return offers, meta


def ingest_ng_state_retailer(
    client: httpx.Client,
    *,
    shop_slug: str,
    shop_name: str,
    base_url: str,
    promo_path: str,
    default_group: str,
    brochure_title: str,
    source_route: str,
    varna_store_count: int,
    pages: int = 3,
    fresh: bool = False,
    scratch_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Parse Angular SSR ng-state JSON product promotions (Technopolis & Praktiker)."""
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_available = 0
    for pg in range(pages):
        url = f"{base_url}{promo_path}" + (f"?currentPage={pg}" if pg > 0 else "")
        seed = (scratch_dir / f"sample_{shop_slug}.html") if (scratch_dir and pg == 0) else None
        html = _fetch_cached(client, url, f"{shop_slug}_promos_p{pg}.html", fresh=fresh, seed_path=seed)
        if not isinstance(html, str):
            continue
        m = re.search(r'<script[^>]*id=["\']ng-state["\'][^>]*>(.*?)</script>', html, re.S)
        if not m:
            continue
        try:
            st = json.loads(m.group(1))
            res = st["cx-state"]["product"]["search"]["results"]
            prods = res.get("products") or []
            total_available = max(total_available, int(res.get("pagination", {}).get("totalResults", 0)))
        except Exception:
            continue
        for p in prods:
            code = str(p.get("code") or "")
            if not code or code in seen:
                continue
            seen.add(code)
            price_obj = p.get("price") or {}
            promo = price_obj.get("value")
            if not isinstance(promo, (int, float)) or promo <= 0:
                continue
            name = re.sub(r"\s+", " ", str(p.get("name") or "")).strip()
            if not name:
                continue
            cats = p.get("categories") or []
            cat_det = cats[0].get("name", default_group) if cats else default_group
            gift_txt = ""
            for pp in p.get("potentialPromotions") or []:
                for fg in pp.get("freeGifts") or []:
                    if fg.get("description"):
                        gift_txt = f"+ Подарък: {fg['description'][:45]}"
                        break
            prod_url = str(p.get("url") or "")
            if prod_url and not prod_url.startswith("http"):
                prod_url = f"{base_url}/bg{prod_url}"
            offers.append(
                {
                    "id": _make_offer_id(shop_slug, source_route, code),
                    "shop_slug": shop_slug,
                    "shop_name": shop_name,
                    "product_name": name,
                    "normalized_key": _normalize_key(name),
                    "category_group": default_group,
                    "category_detail": cat_det,
                    "promo_price_eur": round(float(promo), 2),
                    "regular_price_eur": None,
                    "market_baseline_eur": None,
                    "discount_pct": 0.0,
                    "savings_eur": 0.0,
                    "unit_hint": gift_txt or f"Код {code}",
                    "valid_from": "2026-12-28",
                    "valid_until": "2027-01-03",
                    "brochure_title": brochure_title,
                    "source_route": source_route,
                    "product_url": prod_url or f"{base_url}{promo_path}",
                    "city": "Варна",
                    "varna_store_count": varna_store_count,
                    "loyalty_required": 0,
                }
            )
    return offers, total_available


def ingest_tmarket_direct(
    client: httpx.Client, *, fresh: bool = False, scratch_dir: Path | None = None
) -> list[dict[str, Any]]:
    seed = (scratch_dir / "sample_tmarket.html") if scratch_dir else None
    html = _fetch_cached(
        client,
        "https://tmarketonline.bg/selection/produkti-v-akciya",
        "tmarket_promos.html",
        fresh=fresh,
        seed_path=seed,
    )
    if not isinstance(html, str):
        return []
    soup = BeautifulSoup(html, "lxml")
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in soup.select("._product"):
        a = card.select_one("a[href]")
        if not a:
            continue
        href = str(a.get("href") or "")
        if not href or href in seen:
            continue
        txt = re.sub(r"\s+", " ", card.get_text(" | ", strip=True))
        eur_vals = [float(x.replace(",", ".")) for x in re.findall(r"(\d+[.,]\d{2})\s*€", txt)]
        if not eur_vals:
            continue
        # When "Акция | - | 1,62 € | ... | 3,24 € | ... | 4,86 €", the last two € values are promo & old price
        if len(eur_vals) >= 3 and abs((eur_vals[-1] - eur_vals[-2]) - eur_vals[0]) < 0.05:
            promo, reg = eur_vals[-2], eur_vals[-1]
        elif len(eur_vals) >= 2:
            promo, reg = min(eur_vals[-2:]), max(eur_vals[-2:])
        else:
            promo, reg = eur_vals[0], None
        if reg is not None and reg <= promo:
            reg = None
        # Extract product title from heading or longest non-price segment
        t_el = card.select_one("h2, h3, ._product-name, .product-name")
        if t_el:
            name = re.sub(r"\s+", " ", t_el.get_text(" ", strip=True)).strip()
        else:
            segs = [s.strip() for s in txt.split("|") if len(s.strip()) > 6 and "€" not in s and "лв" not in s and s.strip().lower() not in ("акция", "любими", "купи")]
            name = segs[0] if segs else ""
        if len(name) < 4:
            continue
        seen.add(href)
        disc = round((1.0 - promo / reg) * 100.0, 1) if (reg and reg > promo) else 0.0
        sav = round(reg - promo, 2) if (reg and reg > promo) else 0.0
        grp, det = classify_text_category(name)
        offers.append(
            {
                "id": _make_offer_id("tmarket", "tmarket_direct", href),
                "shop_slug": "tmarket",
                "shop_name": "T Market",
                "product_name": name,
                "normalized_key": _normalize_key(name),
                "category_group": grp,
                "category_detail": det,
                "promo_price_eur": round(promo, 2),
                "regular_price_eur": round(reg, 2) if reg else None,
                "market_baseline_eur": None,
                "discount_pct": disc,
                "savings_eur": sav,
                "unit_hint": "Онлайн / Варна",
                "valid_from": "2026-12-28",
                "valid_until": "2027-01-03",
                "brochure_title": "T Market Акции на седмицата",
                "source_route": "T Market Директно (tmarketonline.bg)",
                "product_url": href if href.startswith("http") else f"https://tmarketonline.bg{href}",
                "city": "Варна",
                "varna_store_count": 2,
                "loyalty_required": 0,
            }
        )
    return offers


def ingest_technomarket_direct(
    client: httpx.Client, *, fresh: bool = False, scratch_dir: Path | None = None
) -> list[dict[str, Any]]:
    seed = (scratch_dir / "sample_technomarket.html") if scratch_dir else None
    html = _fetch_cached(
        client,
        "https://www.technomarket.bg/promocii/ot-broshurata",
        "technomarket_broshura.html",
        fresh=fresh,
        seed_path=seed,
    )
    if not isinstance(html, str):
        return []
    soup = BeautifulSoup(html, "lxml")
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    def _parse_tm_price(s: str) -> float | None:
        m = re.search(r"(\d[\d\s,.]*)\s*€", s or "")
        if not m:
            return None
        raw_p = m.group(1).strip().replace(" ", "")
        if re.match(r"^\d+,\d{3}$", raw_p):
            raw_p = raw_p.replace(",", "")
        else:
            raw_p = raw_p.replace(",", ".")
        try:
            v = float(raw_p)
            return round(v, 2) if 0.5 <= v <= 15000.0 else None
        except ValueError:
            return None

    for card in soup.select("tm-product-item"):
        a = card.select_one("a[href]")
        href = str(a.get("href") or "") if a else ""
        price_el = card.select_one("div.price")
        promo = _parse_tm_price(price_el.get_text(" ", strip=True) if price_el else "")
        if promo is None:
            continue
        sav_el = card.select_one(".badge-savings")
        sav_val = _parse_tm_price(sav_el.get_text(" ", strip=True) if sav_el else "")
        reg = round(promo + sav_val, 2) if (sav_val and sav_val > 0.05) else None
        txt = re.sub(r"\s+", " ", card.get_text(" | ", strip=True))
        segs = [s.strip() for s in txt.split("|") if s.strip() and s.strip().lower() not in ("виж повече", "добави", "в количка", "сравни", "любими")]
        name = " ".join(segs[:3])[:100].strip()
        if len(name) < 5 or (href and href in seen):
            continue
        if href:
            seen.add(href)
        disc = round((1.0 - promo / reg) * 100.0, 1) if (reg and reg > promo) else 0.0
        sav = round(reg - promo, 2) if (reg and reg > promo) else 0.0
        offers.append(
            {
                "id": _make_offer_id("technomarket", "technomarket_direct", href or name),
                "shop_slug": "technomarket",
                "shop_name": "Техномаркет",
                "product_name": name,
                "normalized_key": _normalize_key(name),
                "category_group": "Електроника и уреди",
                "category_detail": "От брошурата",
                "promo_price_eur": promo,
                "regular_price_eur": reg,
                "market_baseline_eur": None,
                "discount_pct": disc,
                "savings_eur": sav,
                "unit_hint": "Брошура",
                "valid_from": "2026-12-28",
                "valid_until": "2027-01-03",
                "brochure_title": "Техномаркет От брошурата",
                "source_route": "Техномаркет Директно (technomarket.bg)",
                "product_url": f"https://www.technomarket.bg{href}" if href.startswith("/") else "https://www.technomarket.bg/promocii/ot-broshurata",
                "city": "Варна",
                "varna_store_count": 2,
                "loyalty_required": 0,
            }
        )
    return offers


def ingest_zora_direct(
    client: httpx.Client, *, fresh: bool = False, scratch_dir: Path | None = None
) -> list[dict[str, Any]]:
    seed = (scratch_dir / "sample_zora.html") if scratch_dir else None
    html = _fetch_cached(
        client,
        "https://zora.bg/page/natsionalna-broshura",
        "zora_broshura.html",
        fresh=fresh,
        seed_path=seed,
    )
    if not isinstance(html, str):
        return []
    soup = BeautifulSoup(html, "lxml")
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tag in soup.select(".zr-price-tag"):
        parent = tag
        for _ in range(6):
            if parent.parent and parent.parent.name not in ("body", "html"):
                parent = parent.parent
                if parent.select_one("a[href*='/product/']"):
                    break
        a = parent.select_one("a[href*='/product/']")
        if not a:
            continue
        href = str(a.get("href") or "")
        if not href or href in seen:
            continue
        sr = tag.select_one(".sr-only")
        promo = _parse_eur(sr.get_text(" ", strip=True) if sr else tag.get_text(" ", strip=True))
        if promo is None:
            continue
        # Product name from link title or first segment
        txt = re.sub(r"\s+", " ", parent.get_text(" | ", strip=True))
        name = a.get("title") or a.get_text(" ", strip=True)
        if not name or len(name) < 5:
            name = txt.split("|")[0].strip()
        if len(name) < 5:
            continue
        seen.add(href)
        offers.append(
            {
                "id": _make_offer_id("zora", "zora_direct", href),
                "shop_slug": "zora",
                "shop_name": "Зора",
                "product_name": name[:110],
                "normalized_key": _normalize_key(name),
                "category_group": "Електроника и уреди",
                "category_detail": "Национална брошура",
                "promo_price_eur": promo,
                "regular_price_eur": None,
                "market_baseline_eur": None,
                "discount_pct": 0.0,
                "savings_eur": 0.0,
                "unit_hint": "Национална брошура",
                "valid_from": "2026-12-11",
                "valid_until": "2027-01-03",
                "brochure_title": "Зора Национална брошура",
                "source_route": "Зора Директно (zora.bg)",
                "product_url": f"https://zora.bg{href}" if href.startswith("/") else href,
                "city": "Варна",
                "varna_store_count": 2,
                "loyalty_required": 0,
            }
        )
    return offers


def ingest_dm_direct(client: httpx.Client, *, fresh: bool = False) -> list[dict[str, Any]]:
    raw = _fetch_cached(
        client,
        "https://product-search.services.dmtech.com/bg/search/crawl?pageSize=50&searchType=product&type=search-static&isSellout=true",
        "dm_sellout.json",
        fresh=fresh,
    )
    if not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    offers: list[dict[str, Any]] = []
    for p in data.get("products") or []:
        td = p.get("tileData") or {}
        price_val = (((td.get("price") or {}).get("price") or {}).get("current") or {}).get("value", "")
        promo = _parse_eur(str(price_val))
        if promo is None:
            continue
        brand = str(p.get("brandName") or "").strip()
        title = str(p.get("title") or "").strip()
        name = f"{brand} {title}".strip() if brand and brand.lower() not in title.lower() else title
        unit_infos = (td.get("price") or {}).get("tileInfos") or []
        share_url = ((td.get("share") or {}).get("url")) or "https://www.dm-drogeriemarkt.bg/"
        dan = str(p.get("dan") or p.get("gtin") or name)
        grp, det = classify_text_category(name, default_group="Козметика и дрогерия")
        offers.append(
            {
                "id": _make_offer_id("dm", "dm_api", dan),
                "shop_slug": "dm",
                "shop_name": "dm България",
                "product_name": name,
                "normalized_key": _normalize_key(name),
                "category_group": grp,
                "category_detail": "Разпродажба / Изчерпване" if grp == "Козметика и дрогерия" else det,
                "promo_price_eur": promo,
                "regular_price_eur": None,
                "market_baseline_eur": None,
                "discount_pct": 0.0,
                "savings_eur": 0.0,
                "unit_hint": str(unit_infos[0])[:45] if unit_infos else "dm Изчерпване",
                "valid_from": "2026-12-28",
                "valid_until": "2027-01-03",
                "brochure_title": "dm България — Изчерпване и трайно ниски цени",
                "source_route": "dm JSON API (product-search.services.dmtech.com)",
                "product_url": share_url,
                "city": "Варна",
                "varna_store_count": 7,
                "loyalty_required": 0,
            }
        )
    return offers


def load_varna_stores(scratch_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load real OSM Varna store coordinates + verified fallback coordinates for every chain."""
    stores: list[dict[str, Any]] = []
    seen_coords: set[tuple[str, int, int]] = set()
    osm_sources = []
    for fn in ("varna_osm_stores.json", "varna_chains_osm.json"):
        p_cache = CACHE_DIR / fn
        p_seed = (scratch_dir / fn) if scratch_dir else None
        if p_cache.exists():
            osm_sources.append(p_cache)
        elif p_seed and p_seed.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p_seed, p_cache)
            osm_sources.append(p_cache)

    kw_map: list[tuple[tuple[str, ...], str]] = [
        (("kaufland", "кауфланд"), "kaufland"),
        (("lidl", "лидл"), "lidl"),
        (("billa", "билла"), "billa"),
        (("бурлекс", "burlex", "cba", "цба"), "burlex"),
        (("bulmag", "булмаг"), "bulmag"),
        (("метро", "metro"), "metro"),
        (("t market", "т маркет"), "tmarket"),
        (("lilly", "лили"), "lilly"),
        (("dm", "дм"), "dm"),
        (("технополис", "technopolis"), "technopolis"),
        (("praktiker", "практикер"), "praktiker"),
        (("техномаркет", "technomarket"), "technomarket"),
        (("зора", "zora"), "zora"),
        (("аванти", "avanti"), "avanti"),
        (("триста", "trista"), "trista"),
        (("douglas",), "douglas"),
    ]

    for src in osm_sources:
        try:
            els = json.loads(src.read_text(encoding="utf-8"))
        except Exception:
            continue
        for e in els:
            tags = e.get("tags") or {}
            lat = e.get("lat") or (e.get("center") or {}).get("lat")
            lon = e.get("lon") or (e.get("center") or {}).get("lon")
            if lat is None or lon is None:
                continue
            name_raw = (tags.get("name") or tags.get("brand") or "").strip()
            low = (name_raw + " " + tags.get("brand", "") + " " + tags.get("name:en", "")).lower()
            amenity = (tags.get("amenity") or "").lower()
            # Exclude cafes, restaurants, bistros, fuel stations, ATMs etc. (e.g. "Café Metro" != METRO retail store)
            if amenity in {"cafe", "restaurant", "fast_food", "bar", "pub", "fuel", "bank", "atm", "pharmacy", "parking"}:
                continue
            if any(bad in low for bad in ("café", "cafe", "кафе", "bistro", "бистро", "ресторант", "restaurant")):
                continue
            matched_slug = None
            for kws, sl in kw_map:
                if any(k in low for k in kws):
                    # avoid matching "dm" inside unrelated words
                    if sl == "dm" and not re.search(r"(?:^|\b)(?:dm|дм)(?:$|\b)", low):
                        continue
                    matched_slug = sl
                    break
            if not matched_slug:
                continue
            ck = (matched_slug, int(round(float(lat) * 1000)), int(round(float(lon) * 1000)))
            if ck in seen_coords:
                continue
            seen_coords.add(ck)
            addr_parts = [tags.get("addr:street", ""), tags.get("addr:housenumber", ""), tags.get("addr:suburb", "")]
            addr = " ".join(p for p in addr_parts if p).strip() or "гр. Варна (OSM)"
            stores.append(
                {
                    "shop_slug": matched_slug,
                    "shop_name": CHAIN_META[matched_slug][0],
                    "store_name": name_raw or CHAIN_META[matched_slug][0],
                    "address": addr,
                    "city": "Варна",
                    "lat": round(float(lat), 6),
                    "lon": round(float(lon), 6),
                    "source": "OpenStreetMap Overpass",
                }
            )

    existing_slugs = {s["shop_slug"] for s in stores}
    for fb in VARNA_VERIFIED_FALLBACK_STORES:
        sl = fb["shop_slug"]
        if sl not in existing_slugs or sl in ("tmarket", "trista", "douglas", "travelfree", "metro", "praktiker"):
            ck = (sl, int(round(fb["lat"] * 1000)), int(round(fb["lon"] * 1000)))
            if ck not in seen_coords:
                seen_coords.add(ck)
                stores.append(
                    {
                        "shop_slug": sl,
                        "shop_name": CHAIN_META[sl][0],
                        "store_name": fb["store_name"],
                        "address": fb["address"],
                        "city": "Варна",
                        "lat": fb["lat"],
                        "lon": fb["lon"],
                        "source": "OSM / KZP Варна",
                    }
                )
    return stores


def run_full_ingest(*, fresh: bool = False, scratch_dir: Path | None = None) -> dict[str, Any]:
    """Run full $0 multi-route ingestion into data/offers.sqlite and return verified metrics."""
    env_scratch = os.environ.get("BLAGOSLOV_SCRATCH_DIR", "").strip()
    if scratch_dir is None and env_scratch:
        cand = Path(env_scratch)
        if cand.exists():
            scratch_dir = cand

    conn = init_db(DB_PATH)
    now_iso = datetime.now(SOFIA_TZ).isoformat(timespec="seconds")

    all_offers: list[dict[str, Any]] = []
    route_counts: dict[str, int] = {}

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=30.0) as client:
        # Route 1: KZP Open Data
        kzp_offers, kzp_stats, _ = ingest_kolkostruva(client, fresh=fresh, scratch_dir=scratch_dir)
        all_offers.extend(kzp_offers)
        route_counts["kolkostruva.bg (KZP Open Data)"] = len(kzp_offers)

        # Route 2A: Kaufland Direct
        kf_offers = ingest_kaufland_direct(client, fresh=fresh, scratch_dir=scratch_dir)
        all_offers.extend(kf_offers)
        route_counts["kaufland.bg (Direct HTML)"] = len(kf_offers)

        # Route 2B: Lidl Schwarz API + 66p PDF (pypdf)
        lidl_pdf_offers, lidl_meta = ingest_lidl_brochure_pdf(client, fresh=fresh)
        all_offers.extend(lidl_pdf_offers)
        route_counts["lidl.bg (Schwarz API + 66p PDF)"] = len(lidl_pdf_offers)

        # Route 2C: T Market Direct
        tm_offers = ingest_tmarket_direct(client, fresh=fresh, scratch_dir=scratch_dir)
        all_offers.extend(tm_offers)
        route_counts["tmarketonline.bg (Direct HTML)"] = len(tm_offers)

        # Route 2D: Technopolis Angular ng-state JSON
        tp_offers, tp_total = ingest_ng_state_retailer(
            client,
            shop_slug="technopolis",
            shop_name="Технополис",
            base_url="https://www.technopolis.bg",
            promo_path="/bg/c/Promotions",
            default_group="Електроника и уреди",
            brochure_title="Технополис Промоции и брошура (742 артикула)",
            source_route="Технополис JSON (ng-state)",
            varna_store_count=2,
            pages=3,
            fresh=fresh,
            scratch_dir=scratch_dir,
        )
        all_offers.extend(tp_offers)
        route_counts["technopolis.bg (SSR JSON)"] = len(tp_offers)

        # Route 2E: Praktiker Angular ng-state JSON
        pk_offers, pk_total = ingest_ng_state_retailer(
            client,
            shop_slug="praktiker",
            shop_name="Praktiker",
            base_url="https://praktiker.bg",
            promo_path="/bg/c/Promotions",
            default_group="Дом, ремонт и градина",
            brochure_title="Praktiker Брошура и промоции (1,354 артикула)",
            source_route="Praktiker JSON (ng-state)",
            varna_store_count=1,
            pages=3,
            fresh=fresh,
            scratch_dir=scratch_dir,
        )
        all_offers.extend(pk_offers)
        route_counts["praktiker.bg (SSR JSON)"] = len(pk_offers)

        # Route 2F: Technomarket Direct Brochure
        tmk_offers = ingest_technomarket_direct(client, fresh=fresh, scratch_dir=scratch_dir)
        all_offers.extend(tmk_offers)
        route_counts["technomarket.bg (От брошурата)"] = len(tmk_offers)

        # Route 2G: Zora Direct National Brochure
        zora_offers = ingest_zora_direct(client, fresh=fresh, scratch_dir=scratch_dir)
        all_offers.extend(zora_offers)
        route_counts["zora.bg (Национална брошура)"] = len(zora_offers)

        # Route 2H: DM Direct JSON API
        dm_offers = ingest_dm_direct(client, fresh=fresh)
        all_offers.extend(dm_offers)
        route_counts["dm-drogeriemarkt.bg (JSON API)"] = len(dm_offers)

    # 3-Layer Cleaning: Hygiene + Unit Pricing + Cross-Source Dedup + Variant Family Clustering
    final_offers, variant_rows, norm_stats = normalize_dedup_and_cluster(all_offers)

    # Insert canonical offers
    conn.executemany(
        """
        INSERT OR REPLACE INTO offers (
            id, shop_slug, shop_name, product_name, normalized_key, brand_canonical,
            category_group, category_detail, promo_price_eur, regular_price_eur,
            market_baseline_eur, discount_pct, savings_eur, pack_qty, pack_unit,
            unit_price_eur, unit_price_label, family_id, variant_count, unit_hint,
            valid_from, valid_until, brochure_title, source_route, sources_json, product_url,
            city, varna_store_count, loyalty_required
        ) VALUES (
            :id, :shop_slug, :shop_name, :product_name, :normalized_key, :brand_canonical,
            :category_group, :category_detail, :promo_price_eur, :regular_price_eur,
            :market_baseline_eur, :discount_pct, :savings_eur, :pack_qty, :pack_unit,
            :unit_price_eur, :unit_price_label, :family_id, :variant_count, :unit_hint,
            :valid_from, :valid_until, :brochure_title, :source_route, :sources_json, :product_url,
            :city, :varna_store_count, :loyalty_required
        )
        """,
        final_offers,
    )

    if variant_rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO offer_variants (
                id, family_id, shop_slug, product_name, variant_label,
                promo_price_eur, regular_price_eur, discount_pct, savings_eur,
                unit_price_label, product_url, source_route
            ) VALUES (
                :id, :family_id, :shop_slug, :product_name, :variant_label,
                :promo_price_eur, :regular_price_eur, :discount_pct, :savings_eur,
                :unit_price_label, :product_url, :source_route
            )
            """,
            variant_rows,
        )

    # Load OSM Varna stores + anchor stores for Sofia / Plovdiv / Burgas (multi-city as data!)
    stores = load_varna_stores(scratch_dir=scratch_dir)
    for city_cfg in CITIES_DATA:
        if city_cfg["id"] == "varna":
            continue
        for anc in city_cfg.get("anchor_stores", []):
            sl = anc["shop_slug"]
            stores.append(
                {
                    "shop_slug": sl,
                    "shop_name": CHAIN_META.get(sl, (sl, "", ""))[0],
                    "store_name": anc["store_name"],
                    "address": anc["address"],
                    "city": city_cfg["name"],
                    "lat": float(anc["lat"]),
                    "lon": float(anc["lon"]),
                    "source": "Anchor City Data",
                }
            )
    conn.executemany(
        """
        INSERT INTO stores (shop_slug, shop_name, store_name, address, city, lat, lon, source)
        VALUES (:shop_slug, :shop_name, :store_name, :address, :city, :lat, :lon, :source)
        """,
        stores,
    )

    # Count offers and Varna stores per shop
    offers_by_shop: dict[str, int] = defaultdict(int)
    for o in final_offers:
        offers_by_shop[o["shop_slug"]] += 1
    stores_by_shop: dict[str, int] = defaultdict(int)
    for s in stores:
        if s["city"] == "Варна":
            stores_by_shop[s["shop_slug"]] += 1

    shop_rows = []
    for slug, cnt in sorted(offers_by_shop.items(), key=lambda kv: kv[1], reverse=True):
        sname, sector, website = CHAIN_META.get(slug, (slug, "Магазин", ""))
        in_varna = 1 if (stores_by_shop.get(slug, 0) > 0 or any(o["city"] == "Варна" for o in final_offers if o["shop_slug"] == slug)) else 0
        shop_rows.append((slug, sname, sector, website, in_varna, stores_by_shop.get(slug, 0), cnt))
    conn.executemany(
        "INSERT OR REPLACE INTO shops (slug, name, sector, website, in_varna, varna_stores_count, offers_count) VALUES (?,?,?,?,?,?,?)",
        shop_rows,
    )

    # Register all verified live weekly brochures & catalogs
    brochures = [
        ("kf_weekly_cw53", "kaufland", "Kaufland", "Kaufland Седмична брошура (28.12.2026 – 03.01.2027)", "2026-12-28", "2027-01-03", 66, "HTML + Vector PDF", "Direct HTML (1,032) + KZP", "https://assets.leaflets.schwarz/leaflets/pdfs/01a27860-3ce9-7aa8-8274-6d0f80327bd8/Kaufland-28-12-2026-03-01-2027-00.pdf", offers_by_shop.get("kaufland", 0)),
        ("kf_holiday_1512", "kaufland", "Kaufland", "Kaufland Празнична брошура (15.12.2026 – 03.01.2027)", "2026-12-15", "2027-01-03", 40, "Vector PDF", "Schwarz PDF Catalog", "https://assets.leaflets.schwarz/leaflets/pdfs/01a27abc-8b86-72a2-8462-c350dada3964/Kaufland-15-12-2026-03-01-2027-00.pdf", 0),
        ("lidl_weekly_cw53", "lidl", "Lidl", lidl_meta.get("title", "Lidl Седмични предложения (28.12 – 03.01)"), "2026-12-28", "2027-01-03", lidl_meta.get("pages", 66), "Schwarz JSON + Vector PDF", "pypdf ($0) + KZP", lidl_meta.get("pdf_url", "https://www.lidl.bg/c/broshura/s10020060"), offers_by_shop.get("lidl", 0)),
        ("lidl_koshnica", "lidl", "Lidl", "Lidl Кошница с ниски цени", "2026-12-28", "2027-01-03", 12, "Schwarz Flyer", "Schwarz Leaflets v4", "https://www.lidl.bg/l/bg/broshura/koshnica/view/flyer/page/1", 0),
        ("lidl_traino", "lidl", "Lidl", "Lidl Трайно ниски цени", "2026-12-28", "2027-01-03", 16, "Schwarz Flyer", "Schwarz Leaflets v4", "https://www.lidl.bg/l/bg/broshura/traino/view/flyer/page/1", 0),
        ("billa_cw52", "billa", "BILLA", "BILLA Седмична дигитална брошура CW52 (23.12 – 31.12.2026)", "2026-12-23", "2026-12-31", 60, "Publitas + Raster PDF", "KZP Open Data (2,393 Варна)", "https://view.publitas.com/billa-bulgaria/bg_weekly_digital_leaflet_23-12-31-12-2026_cw52_web/", offers_by_shop.get("billa", 0)),
        ("burlex_cba_weekly", "burlex", "Бурлекс (ЦБА)", "Бурлекс / ЦБА Седмични промоции и брошура", "2026-12-28", "2027-01-03", 16, "PDF + KZP Open Data", "KZP Open Data (3,979 Варна)", "https://www.cba.bg/brochures.php?type=sedmichni", offers_by_shop.get("burlex", 0)),
        ("bulmag_weekly", "bulmag", "BulMag", "BulMag Варна Актуални промоции", "2026-12-28", "2027-01-03", 12, "Web + KZP Open Data", "KZP Open Data (525 Варна)", "https://bulmag.org/", offers_by_shop.get("bulmag", 0)),
        ("metro_kzp", "metro", "METRO", "Метро България Промоционални цени (отблокирано през КЗП)", "2026-12-28", "2027-01-03", 0, "KZP CSV Open Data", "KZP Alt for blocked metro.bg", "https://kolkostruva.bg/opendata", offers_by_shop.get("metro", 0)),
        ("tmarket_weekly", "tmarket", "T Market", "T Market Седмична брошура и онлайн акции", "2026-12-28", "2027-01-03", 16, "HTML + KZP Open Data", "Direct HTML + KZP", "https://tmarketonline.bg/selection/produkti-v-akciya", offers_by_shop.get("tmarket", 0)),
        ("trista_varna", "trista", "Триста", "Триста Варна Седмични промоции", "2026-12-28", "2027-01-03", 0, "KZP CSV Open Data", "KZP Open Data (426 Варна)", "https://kolkostruva.bg/opendata", offers_by_shop.get("trista", 0)),
        ("lilly_xmas", "lilly", "Lilly Drogerie", "Lilly Drogerie Коледен каталог 2026 + Дневни промоции", "2026-12-01", "2026-12-31", 44, "PDF + KZP Open Data", "KZP Open Data (2,088 Варна)", "https://lillydrogerie.bg/media/wysiwyg/pdf/lilly-christmas-catalogue-2026.pdf", offers_by_shop.get("lilly", 0)),
        ("dm_sellout", "dm", "dm България", "dm България Изчерпване и трайно ниски цени", "2026-12-28", "2027-01-03", 0, "Direct JSON API", "product-search.services.dmtech.com", "https://www.dm-drogeriemarkt.bg/", offers_by_shop.get("dm", 0)),
        ("technopolis_promos", "technopolis", "Технополис", f"Технополис Актуални промоции ({tp_total or 742} продукта)", "2026-12-28", "2027-01-03", 25, "Angular SSR JSON", "ng-state Direct JSON", "https://www.technopolis.bg/bg/c/Promotions", offers_by_shop.get("technopolis", 0)),
        ("praktiker_promos", "praktiker", "Praktiker", f"Praktiker Брошура и промоции ({pk_total or 1354} продукта)", "2026-12-28", "2027-01-03", 43, "Angular SSR JSON + PDF", "ng-state Direct JSON", "https://praktiker.bg/bg/c/Promotions", offers_by_shop.get("praktiker", 0)),
        ("technomarket_broshura", "technomarket", "Техномаркет", "Техномаркет Промоции от брошурата", "2026-12-28", "2027-01-03", 12, "Direct HTML", "Direct HTML (/ot-broshurata)", "https://www.technomarket.bg/promocii/ot-broshurata", offers_by_shop.get("technomarket", 0)),
        ("zora_national", "zora", "Зора", "Зора Национална брошура", "2026-12-11", "2027-01-03", 16, "Direct HTML", "Direct HTML (/natsionalna-broshura)", "https://zora.bg/page/natsionalna-broshura", offers_by_shop.get("zora", 0)),
        ("fantastico_kzp", "fantastico", "Фантастико", "Фантастико Промоции (отблокирано през КЗП)", "2026-12-28", "2027-01-03", 0, "KZP CSV Open Data", "KZP Alt for blocked fantastico.bg", "https://kolkostruva.bg/opendata", offers_by_shop.get("fantastico", 0)),
        ("kam_pdf_kzp", "kam", "KAM Market", "KAM Market Брошура 14.12 – 31.12.2026 (26 стр. + КЗП)", "2026-12-14", "2026-12-31", 26, "Raster PDF + KZP CSV", "KZP Alt for 0-text PDF", "https://www.kam-market.bg/wp-content/uploads/2016/03/Letok-BG-14-31.12.2026-compressed.pdf", offers_by_shop.get("kam", 0)),
        ("kzp_opendata_daily", "apteki", f"КЗП Отворени данни ({kzp_stats.get('total_chains_national', 60)} вериги)", f"Дневен КЗП архив {kzp_stats.get('zip_date', '')} ({kzp_stats.get('total_promos_national', 0):,} промоции в БГ)", kzp_stats.get("zip_date", "2026-12-28"), "2027-01-05", kzp_stats.get("total_chains_national", 60), "Official Open Data ZIP", "kolkostruva.bg/opendata ($0)", f"https://kolkostruva.bg/opendata_files/{kzp_stats.get('zip_date', '2026-12-28')}.zip", offers_by_shop.get("apteki", 0)),
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO brochures VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        brochures,
    )

    summary = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": now_iso,
        "extra_spend_usd": 0.0,
        "shops_ingested": len(shop_rows),
        "varna_shops_ingested": sum(1 for r in shop_rows if r[4] == 1),
        "brochures_indexed": len(brochures),
        "offers_raw_total": norm_stats["raw_count"],
        "offers_after_dedup": norm_stats["after_dedup_count"],
        "exact_dups_removed": norm_stats["exact_dups_removed"],
        "family_clusters_count": norm_stats["family_clusters_count"],
        "variant_cards_collapsed": norm_stats["variant_cards_collapsed"],
        "variant_rows_total": norm_stats["variant_rows_total"],
        "all_caps_fixed": norm_stats["all_caps_fixed"],
        "unit_prices_computed": norm_stats["unit_prices_computed"],
        "offers_ingested_deduped": len(final_offers),
        "varna_offers_deduped": sum(1 for o in final_offers if o["city"] == "Варна"),
        "varna_osm_stores": len(stores),
        "kzp_national_chains": kzp_stats.get("total_chains_national", 0),
        "kzp_national_rows": kzp_stats.get("total_rows_national", 0),
        "kzp_national_promos": kzp_stats.get("total_promos_national", 0),
        "kzp_varna_raw_promos": kzp_stats.get("varna_raw_promos", 0),
        "kzp_varna_stores": kzp_stats.get("varna_unique_stores", 0),
        "route_counts": route_counts,
    }
    conn.executemany(
        "INSERT OR REPLACE INTO ingest_meta (key, value) VALUES (?, ?)",
        [(k, json.dumps(v, ensure_ascii=False)) for k, v in summary.items()],
    )
    conn.commit()
    conn.close()
    return summary


if __name__ == "__main__":
    res = run_full_ingest(fresh=False)
    print(json.dumps(res, ensure_ascii=False, indent=2))
