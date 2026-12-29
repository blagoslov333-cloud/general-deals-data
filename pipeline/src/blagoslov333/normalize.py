"""3-layer normalization, deduplication, and variant-family clustering engine for Blagoslov333.

Layer 1: Bulgarian Smart Title Case, leading punctuation stripping, pack-size extraction +
         unit pricing (€/kg, €/L, €/бр.), and bidirectional Cyrillic<->Latin brand aliasing.
Layer 2: Cross-source & intra-chain exact/containment deduplication (merges KZP + direct
         retailer records keeping best-of-both metadata — zero duplicates like `Лимони` / `Лимони кг`).
Layer 3: Variant-family clustering (collapses same-shop/same-brand/same-price/same-pack siblings
         like 11x `Schauma` shampoos into 1 crisp super-card while preserving every SKU in
         `offer_variants`).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from typing import Any

# Bidirectional Latin -> canonical Cyrillic brand dictionary (lowercase keys)
BRAND_ALIASES: dict[str, str] = {
    "schauma": "шаума",
    "schwarzkopf": "шварцкопф",
    "colgate": "колгейт",
    "nivea": "нивеа",
    "dove": "дав",
    "sensodyne": "сенсодин",
    "palmolive": "палмолив",
    "syoss": "сайос",
    "gliss": "глис",
    "garnier": "гарние",
    "loreal": "лореал",
    "oreal": "лореал",
    "milka": "милка",
    "jacobs": "якобс",
    "lavazza": "лаваца",
    "nescafe": "нескафе",
    "barilla": "барила",
    "elmex": "елмекс",
    "listerine": "листерин",
    "lacalut": "лакалут",
    "oralb": "орал-б",
    "parodontax": "пародонтакс",
    "paradontax": "пародонтакс",
    "fairy": "фери",
    "ariel": "ариел",
    "persil": "персил",
    "lenor": "ленор",
    "pampers": "памперс",
    "bebelan": "бебелан",
    "hipp": "хип",
    "pantene": "пантен",
    "rexona": "рексона",
    "gillette": "жилет",
    "tefal": "тефал",
    "philips": "филипс",
    "samsung": "самсунг",
    "apple": "епъл",
    "bella": "белла",
    "krina": "крина",
    "roshen": "рошен",
    "pedigree": "педигри",
    "whiskas": "уискас",
    "aquafresh": "аквафреш",
    "signal": "сигнал",
    "fa": "фа",
    "head": "хед",
    "mixa": "микса",
    "trend": "тренд",
    "muhler": "мюлер",
    "crown": "краун",
    "finlux": "финлукс",
    "rowenta": "ровента",
    "vivalux": "вивалукс",
    "osram": "осрам",
    "melitta": "мелита",
    "costa": "коста",
    "zagorka": "загорка",
    "kamenitza": "каменица",
    "devin": "девин",
    "velingrad": "велинград",
    "balea": "балеа",
    "alverde": "алверде",
    "denkmit": "денкмит",
    "blend": "бленд",
    "finish": "финиш",
    "somat": "сомат",
    "savo": "саво",
    "domestos": "доместос",
    "coccolino": "коколино",
    "sano": "сано",
    "lindt": "линдт",
    "toblerone": "тоблерон",
    "raffaello": "рафаело",
    "ferrero": "фереро",
    "nutella": "нутела",
    "danone": "данон",
    "activia": "активия",
    "vereia": "верея",
    "olympus": "олимпус",
    "president": "президент",
    "gradus": "градус",
    "perelik": "перелик",
    "sredets": "средец",
    "simid": "симид",
    "bozhentsi": "боженци",
    "nova": "нова",
    "del": "дел",
    "haier": "хайер",
    "lenovo": "леново",
    "bosch": "бош",
    "aeg": "аег",
    "gorenje": "горение",
    "tesy": "теси",
    "tcl": "тсл",
}

# Prettified display form for canonical brand keys
BRAND_DISPLAY: dict[str, str] = {
    "шаума": "Schauma",
    "шварцкопф": "Schwarzkopf",
    "колгейт": "Colgate",
    "нивеа": "Nivea",
    "дав": "Dove",
    "сенсодин": "Sensodyne",
    "палмолив": "Palmolive",
    "сайос": "Syoss",
    "глис": "Gliss",
    "гарние": "Garnier",
    "лореал": "L'Oréal",
    "милка": "Milka",
    "якобс": "Jacobs",
    "лаваца": "Lavazza",
    "нескафе": "Nescafé",
    "барила": "Barilla",
    "елмекс": "Elmex",
    "листерин": "Listerine",
    "лакалут": "Lacalut",
    "орал-б": "Oral-B",
    "пародонтакс": "Parodontax",
    "фери": "Fairy",
    "ариел": "Ariel",
    "персил": "Persil",
    "ленор": "Lenor",
    "памперс": "Pampers",
    "бебелан": "Bebelan",
    "хип": "HiPP",
    "пантен": "Pantene",
    "рексона": "Rexona",
    "жилет": "Gillette",
    "тефал": "Tefal",
    "филипс": "Philips",
    "самсунг": "Samsung",
    "епъл": "Apple",
    "белла": "Bella",
    "крина": "Krina",
    "рошен": "Roshen",
    "педигри": "Pedigree",
    "уискас": "Whiskas",
    "аквафреш": "Aquafresh",
    "сигнал": "Signal",
    "микса": "Mixa",
    "тренд": "trend !t up",
    "мюлер": "Muhler",
    "краун": "Crown",
    "финлукс": "Finlux",
    "ровента": "Rowenta",
    "вивалукс": "Vivalux",
    "осрам": "Osram",
    "мелита": "Melitta",
    "коста": "Costa",
    "загорка": "Загорка",
    "каменица": "Каменица",
    "девин": "Devin",
    "велинград": "Велинград",
    "балеа": "Balea",
    "алверде": "alverde",
    "денкмит": "Denkmit",
    "финиш": "Finish",
    "сомат": "Somat",
    "саво": "Savo",
    "доместос": "Domestos",
    "коколино": "Coccolino",
    "сано": "Sano",
    "линдт": "Lindt",
    "тоблерон": "Toblerone",
    "рафаело": "Raffaello",
    "фереро": "Ferrero",
    "нутела": "Nutella",
    "данон": "Danone",
    "активия": "Activia",
    "верея": "Верея",
    "олимпус": "Olympus",
    "президент": "Président",
    "градус": "Градус",
    "перелик": "Перелик",
    "средец": "Средец",
    "симид": "Симид",
    "боженци": "Боженци",
    "хайер": "Haier",
    "леново": "Lenovo",
    "бош": "Bosch",
    "аег": "AEG",
    "горение": "Gorenje",
    "теси": "Tesy",
    "тсл": "TCL",
}

PRESERVE_ACRONYMS: dict[str, str] = {
    "xxl": "XXL",
    "xl": "XL",
    "бдс": "БДС",
    "знп": "ЗНП",
    "led": "LED",
    "uhd": "UHD",
    "qled": "QLED",
    "oled": "OLED",
    "5g": "5G",
    "4g": "4G",
    "q10": "Q10",
    "usb": "USB",
    "pro": "PRO",
    "max": "MAX",
    "2в1": "2в1",
    "3в1": "3в1",
    "spf": "SPF",
    "b12": "B12",
    "uv": "UV",
    "bio": "Bio",
    "eco": "Eco",
    "tv": "TV",
    "hd": "HD",
    "btu": "BTU",
    "men": "Men",
    "gsm": "GSM",
    "hdmi": "HDMI",
    "wifi": "Wi-Fi",
    "bg": "БГ",
    "бг": "БГ",
    "кг": "кг",
    "гр": "г",
    "г": "г",
    "мл": "мл",
    "л": "л",
    "бр": "бр.",
    "kg": "kg",
    "ml": "ml",
}

# Stopwords stripped only from core dedup token sets (never from user-facing display names)
_UNIT_NOISE_TOKENS: frozenset[str] = frozenset({
    "кг", "г", "гр", "мл", "л", "бр", "оп", "опаковка", "опаковки",
    "kg", "g", "ml", "l", "pcs", "xxl", "бг", "нас", "насипно", "насипен",
    "насип", "пр", "вакуум", "тарелка", "плик", "кутия", "бутилка",
    "sk1", "sk2", "sk", "онт", "кг.", "гр.", "мл.", "бр.", "л.",
})

# Descriptor/packaging words allowed to differ in containment dedup
_SAFE_EXTRA_TOKENS: frozenset[str] = frozenset({
    "бг", "пресен", "прясна", "прясно", "пресни", "свеж", "свежа", "свежи",
    "малко", "малък", "малка", "голям", "голяма", "класик", "нарязан", "нарязана",
    "бел", "полша", "внос", "произход", "за", "от", "на", "по", "с", "без",
})

# Generic product nouns that shouldn't be treated as unique brand names in clustering
_GENERIC_HEADS: frozenset[str] = frozenset({
    "шампоан", "сапун", "душ", "крем", "паста", "четка", "прах", "гел",
    "балсам", "дезодорант", "спрей", "маска", "серум", "тоалетна", "кухненска",
    "домати", "краставици", "картофи", "ябълки", "банани", "лимони", "портокали",
    "свинска", "свинско", "свински", "пилешко", "пилешки", "пиле", "телешко",
    "краве", "кашкавал", "сирене", "мляко", "масло", "хляб", "баница", "яйца",
    "кафе", "чай", "вода", "бира", "вино", "шоколад", "вафла", "бисквити",
    "пауч", "консерва", "олио", "зехтин", "брашно", "ориз", "боб", "леща",
    "уред", "телевизор", "смартфон", "лаптоп", "пералня", "сушилня", "хладилник",
    "прахосмукачка", "кафемашина", "климатик", "готварска", "крушка", "плафон",
})

# Build canonical set of Cyrillic brand values for reverse lookup
_CANON_BRAND_VALUES: frozenset[str] = frozenset(BRAND_ALIASES.values())


def _is_all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 6:
        return False
    upper = sum(1 for c in letters if c.isupper())
    return (upper / len(letters)) >= 0.80


def clean_display_title(raw: str) -> tuple[str, bool]:
    """Strip leading noise symbols and fix ALL-CAPS Bulgarian retail titles cleanly.

    Returns (cleaned_title, was_all_caps_fixed).
    """
    s = re.sub(r"^[\s#*•·\"'„“\-–—]+", "", raw or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*,\s*$", "", s)
    s = re.sub(r"\b(\d+)\s*ГР\.?\b", r"\1 г", s, flags=re.I)
    s = re.sub(r"\b(\d+)\s*МЛ\.?\b", r"\1 мл", s, flags=re.I)
    s = re.sub(r"\b(\d+)\s*КГ\.?\b", r"\1 кг", s, flags=re.I)
    s = re.sub(r"\b(\d+)\s*БР\.?\b", r"\1 бр.", s, flags=re.I)
    # Strip KZP internal prefix codes like "282 " or "269 "
    s = re.sub(r"^\d{3}\s+(?=[А-Яа-яA-Za-z])", "", s)

    was_fixed = False
    if _is_all_caps(s):
        was_fixed = True
        tokens = s.split()
        out_tokens: list[str] = []
        for idx, tok in enumerate(tokens):
            core = tok.strip(".,:;()\"'/-&+")
            low = core.lower()
            if low in PRESERVE_ACRONYMS:
                repl = PRESERVE_ACRONYMS[low]
            elif low in BRAND_ALIASES:
                repl = BRAND_DISPLAY.get(BRAND_ALIASES[low], core.title())
            elif re.match(r"^\d+[.,]?\d*(?:г|гр|кг|мл|л|бр\.?|w|kw|v|hz|gb|tb|mah)$", low):
                repl = low.replace("гр", "г")
            elif idx == 0:
                repl = core.capitalize() if len(core) > 1 else core.upper()
            elif low in {"за", "от", "на", "по", "с", "със", "без", "и", "в", "до", "при", "или"}:
                repl = low
            else:
                repl = core.capitalize() if len(core) >= 2 else core.lower()
            out_tokens.append(tok.replace(core, repl, 1) if core else tok)
        s = " ".join(out_tokens)
    return s.strip(), was_fixed


def extract_pack_info(title: str, unit_hint: str, promo_price: float) -> dict[str, Any]:
    """Parse pack size & unit from product title or hint and compute unit price (€/kg, €/L, €/бр.)."""
    combined = f"{title} {unit_hint}".lower().replace(",", ".")

    # Handle range like "350/400мл" -> take max (400ml)
    range_m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(мл|ml|г|гр|g)\b", combined)
    if range_m:
        qty_val = max(float(range_m.group(1)), float(range_m.group(2)))
        raw_u = range_m.group(3)
        if raw_u in ("мл", "ml"):
            return _build_pack_result(qty_val / 1000.0, "л", f"{int(round(qty_val))}ml", promo_price)
        return _build_pack_result(qty_val / 1000.0, "кг", f"{int(round(qty_val))}g", promo_price)

    # Handle multipack like "4x80 бр", "6x1.5л", "2x250г"
    multi_m = re.search(r"(\d+)\s*[xх×]\s*(\d+(?:\.\d+)?)\s*(кг|kg|г|гр|g|л|l|мл|ml|бр|pcs)\b", combined)
    if multi_m:
        mult = float(multi_m.group(1))
        val = float(multi_m.group(2))
        raw_u = multi_m.group(3)
        total = mult * val
        if raw_u in ("кг", "kg"):
            return _build_pack_result(total, "кг", f"{int(round(total * 1000))}g", promo_price)
        if raw_u in ("г", "гр", "g"):
            return _build_pack_result(total / 1000.0, "кг", f"{int(round(total))}g", promo_price)
        if raw_u in ("л", "l"):
            return _build_pack_result(total, "л", f"{int(round(total * 1000))}ml", promo_price)
        if raw_u in ("мл", "ml"):
            return _build_pack_result(total / 1000.0, "л", f"{int(round(total))}ml", promo_price)
        return _build_pack_result(total, "бр.", f"{int(round(total))}pcs", promo_price)

    # Single explicit numeric size (skip huge appliance values like 10000mAh or 9kg dryers > 25)
    single_m = re.search(r"(\d+(?:\.\d+)?)\s*(кг|kg|г|гр|g|мл|ml|л|l|бр\.?|pcs)\b", combined)
    if single_m:
        val = float(single_m.group(1))
        raw_u = single_m.group(2).rstrip(".")
        if raw_u in ("кг", "kg") and 0.05 <= val <= 25.0:
            return _build_pack_result(val, "кг", f"{int(round(val * 1000))}g", promo_price)
        if raw_u in ("г", "гр", "g") and 5.0 <= val <= 20000.0:
            return _build_pack_result(val / 1000.0, "кг", f"{int(round(val))}g", promo_price)
        if raw_u in ("л", "l") and 0.05 <= val <= 25.0:
            return _build_pack_result(val, "л", f"{int(round(val * 1000))}ml", promo_price)
        if raw_u in ("мл", "ml") and 5.0 <= val <= 20000.0:
            return _build_pack_result(val / 1000.0, "л", f"{int(round(val))}ml", promo_price)
        if raw_u in ("бр", "pcs") and 1.0 <= val <= 500.0:
            return _build_pack_result(val, "бр.", f"{int(round(val))}pcs", promo_price)

    # Loose per-kg item (e.g. "Лимони кг", "Свинска плешка без кост, кг")
    if re.search(r"(?:^|[\s,])(?:кг|kg|на\s*кг)(?:$|[\s,.])", combined):
        return _build_pack_result(1.0, "кг", "loose_kg", promo_price)

    return {
        "pack_qty": None,
        "pack_unit": "",
        "pack_bucket": "",
        "unit_price_eur": None,
        "unit_price_label": "",
    }


def _build_pack_result(base_qty: float, base_unit: str, bucket: str, promo_price: float) -> dict[str, Any]:
    if base_qty <= 0 or promo_price <= 0:
        return {"pack_qty": None, "pack_unit": "", "pack_bucket": bucket, "unit_price_eur": None, "unit_price_label": ""}
    up = round(promo_price / base_qty, 2)
    # Ignore nonsensical unit prices caused by appliance watt/capacity typos
    if up > 2500.0 or up < 0.01:
        return {"pack_qty": None, "pack_unit": "", "pack_bucket": bucket, "unit_price_eur": None, "unit_price_label": ""}
    return {
        "pack_qty": round(base_qty, 3),
        "pack_unit": base_unit,
        "pack_bucket": bucket,
        "unit_price_eur": up,
        "unit_price_label": f"{up:.2f} €/{base_unit}",
    }


def _canon_token(tok: str) -> str:
    low = tok.lower().replace("'", "").replace("’", "").replace("-", "")
    if low in BRAND_ALIASES:
        return BRAND_ALIASES[low]
    if low in ("l'oreal", "loreal", "oreal"):
        return "лореал"
    if low in ("oral-b", "oralb"):
        return "орал-б"
    return tok.lower()


def extract_brand_canonical(title: str) -> str:
    """Detect canonical brand (Cyrillic<->Latin unified) for clean variant clustering."""
    norm = (title or "").lower().replace("l'oreal", "loreal").replace("l’oreal", "loreal").replace("oral-b", "oralb")
    raw_tokens = [t for t in re.split(r"[^a-zа-я0-9]+", norm) if len(t) >= 2 and not t.isdigit()]
    for t in raw_tokens:
        if t in BRAND_ALIASES:
            return BRAND_ALIASES[t]
        if t in _CANON_BRAND_VALUES:
            return t
    # Fallback: first non-generic token of length >= 4
    for t in raw_tokens:
        if t in _UNIT_NOISE_TOKENS or t in _GENERIC_HEADS or len(t) < 4:
            continue
        return t
    # Last resort: generic head token (e.g. "сапун", "шампоан") if present with length >= 5
    for t in raw_tokens:
        if t in _GENERIC_HEADS and len(t) >= 5:
            return t
    return ""


def core_dedup_tokens(title: str) -> set[str]:
    """Strip units, pack numbers, punctuation, and transliterate brands for exact/containment dedup."""
    s = (title or "").lower().replace("l'oreal", "loreal").replace("l’oreal", "loreal").replace("oral-b", "oralb")
    s = re.sub(r"[^a-zа-я0-9]+", " ", s)
    # Remove attached quantities like "400мл", "100г", "1кг"
    s = re.sub(r"\b\d+\s*(?:кг|г|гр|мл|л|бр|kg|g|ml|l|pcs|х|x)\b", " ", s)
    out: set[str] = set()
    for t in s.split():
        if t.isdigit() or len(t) < 2 or t in _UNIT_NOISE_TOKENS:
            continue
        ct = _canon_token(t)
        if ct not in _UNIT_NOISE_TOKENS:
            out.add(ct)
    return out


def _is_direct_source(source_route: str) -> bool:
    return "кзп" not in (source_route or "").lower()


def _merge_two_offers(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """Best-of-both merge of two duplicate records for the same shop + price."""
    b_dir = _is_direct_source(base.get("source_route", ""))
    o_dir = _is_direct_source(other.get("source_route", ""))
    # Primary display choice: prefer direct retailer (richer brochure URL & dates), else higher store count
    if o_dir and not b_dir:
        primary, secondary = dict(other), base
    elif b_dir and not o_dir:
        primary, secondary = dict(base), other
    elif int(other.get("varna_store_count") or 0) > int(base.get("varna_store_count") or 0):
        primary, secondary = dict(other), base
    else:
        primary, secondary = dict(base), other

    # Keep cleaner shorter title if primary was ALL-CAPS-fixed and secondary was already natural case
    if base.get("_was_caps") and not other.get("_was_caps"):
        primary["product_name"] = other["product_name"]
    elif primary.get("unit_hint", "").startswith(("1 обект", "")) and secondary.get("unit_hint") and "обект" not in secondary["unit_hint"]:
        primary["unit_hint"] = secondary["unit_hint"]

    # Preserve best baseline / regular price
    reg_candidates = [x for x in (primary.get("regular_price_eur"), secondary.get("regular_price_eur")) if x and x > primary["promo_price_eur"]]
    if reg_candidates:
        reg = max(reg_candidates)
        primary["regular_price_eur"] = round(float(reg), 2)
        primary["savings_eur"] = round(float(reg) - float(primary["promo_price_eur"]), 2)
        primary["discount_pct"] = round((1.0 - float(primary["promo_price_eur"]) / float(reg)) * 100.0, 1)

    if not primary.get("market_baseline_eur") and secondary.get("market_baseline_eur"):
        primary["market_baseline_eur"] = secondary["market_baseline_eur"]

    primary["varna_store_count"] = max(
        int(base.get("varna_store_count") or 0),
        int(other.get("varna_store_count") or 0),
    )
    primary["loyalty_required"] = max(
        int(base.get("loyalty_required") or 0),
        int(other.get("loyalty_required") or 0),
    )
    if not primary.get("pack_unit") and secondary.get("pack_unit"):
        for k in ("pack_qty", "pack_unit", "pack_bucket", "unit_price_eur", "unit_price_label"):
            primary[k] = secondary.get(k)

    # Prefer non-KZP direct URL
    if ("kolkostruva.bg" in (primary.get("product_url") or "") or not primary.get("product_url")) and secondary.get("product_url"):
        if "kolkostruva.bg" not in secondary["product_url"]:
            primary["product_url"] = secondary["product_url"]

    # Union sources cleanly
    merged_sources = list(dict.fromkeys([*(base.get("sources") or [base.get("source_route", "")]), *(other.get("sources") or [other.get("source_route", "")])]))
    primary["sources"] = [s for s in merged_sources if s]
    primary["source_route"] = " + ".join(_short_source(s) for s in primary["sources"][:2])
    primary["_was_caps"] = bool(primary.get("_was_caps") and secondary.get("_was_caps"))
    return primary


def _short_source(src: str) -> str:
    low = (src or "").lower()
    if "кзп" in low or "kolkostruva" in low:
        return "КЗП"
    if "kaufland" in low:
        return "Kaufland"
    if "lidl" in low:
        return "Lidl PDF"
    if "t market" in low or "tmarket" in low:
        return "T Market"
    if "технополис" in low or "technopolis" in low:
        return "Технополис"
    if "praktiker" in low:
        return "Praktiker"
    if "техномаркет" in low or "technomarket" in low:
        return "Техномаркет"
    if "зора" in low or "zora" in low:
        return "Зора"
    if "dm" in low:
        return "dm API"
    return src.split("(")[0].strip()[:20]


def enrich_offer_layer1(raw_offer: dict[str, Any]) -> dict[str, Any]:
    """Apply Layer 1 text hygiene, brand canonicalization, and pack/unit pricing."""
    off = dict(raw_offer)
    clean_name, was_caps = clean_display_title(off.get("product_name", ""))
    off["product_name"] = clean_name
    off["_was_caps"] = was_caps
    off["brand_canonical"] = extract_brand_canonical(clean_name)
    pack = extract_pack_info(clean_name, off.get("unit_hint", ""), float(off.get("promo_price_eur") or 0.0))
    off.update(pack)
    off["sources"] = list(off.get("sources") or [off.get("source_route", "")])
    off["_core_tokens"] = core_dedup_tokens(clean_name)
    return off


def deduplicate_offers(raw_offers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run Layer 1 + Layer 2 exact/cross-source containment deduplication."""
    enriched = [enrich_offer_layer1(o) for o in raw_offers]
    all_caps_fixed = sum(1 for o in enriched if o.get("_was_caps"))
    unit_prices_computed = sum(1 for o in enriched if o.get("unit_price_eur") is not None)

    by_key: dict[tuple[str, str, float], list[dict[str, Any]]] = defaultdict(list)
    for o in enriched:
        k = (o["shop_slug"], o["city"], round(float(o["promo_price_eur"]), 2))
        by_key[k].append(o)

    deduped: list[dict[str, Any]] = []
    dups_removed = 0
    for grp in by_key.values():
        clusters: list[dict[str, Any]] = []
        for cand in grp:
            tc = cand["_core_tokens"]
            bc = cand.get("pack_bucket") or ""
            merged_idx = None
            for idx, existing in enumerate(clusters):
                te = existing["_core_tokens"]
                be = existing.get("pack_bucket") or ""
                if not tc or not te:
                    continue
                # 1. Exact core token match (e.g. "лимони" == "лимони кг", "свинска плешка без кост" == "... кг")
                if tc == te:
                    merged_idx = idx
                    break
                # 2. Pack-compatible high Jaccard or safe single-descriptor containment
                if bc == be or not bc or not be:
                    inter = tc & te
                    union = tc | te
                    jacc = len(inter) / len(union) if union else 0.0
                    if jacc >= 0.82:
                        merged_idx = idx
                        break
                    if (tc < te or te < tc) and len(inter) >= 2:
                        diff = union - inter
                        if len(diff) == 1 and all(tok in _SAFE_EXTRA_TOKENS for tok in diff):
                            merged_idx = idx
                            break
            if merged_idx is not None:
                clusters[merged_idx] = _merge_two_offers(clusters[merged_idx], cand)
                clusters[merged_idx]["_core_tokens"] = clusters[merged_idx].get("_core_tokens") or (tc | clusters[merged_idx].get("_core_tokens", set()))
                dups_removed += 1
            else:
                clusters.append(cand)
        deduped.extend(clusters)

    return deduped, {
        "raw_count": len(raw_offers),
        "after_dedup_count": len(deduped),
        "exact_dups_removed": dups_removed,
        "all_caps_fixed": all_caps_fixed,
        "unit_prices_computed": unit_prices_computed,
    }


def _extract_variant_label(full_title: str, brand_disp: str, shared_low: set[str]) -> str:
    """Extract concise variant descriptor (e.g. 'Q10', '7 Билки', 'Men Deep Cleansing')."""
    tokens = full_title.split()
    kept: list[str] = []
    brand_low = brand_disp.lower()
    for t in tokens:
        tl = t.strip(".,:;()\"'").lower()
        if not tl or tl in shared_low or tl == brand_low or _canon_token(tl) == _canon_token(brand_low):
            continue
        if tl in ("шампоан", "коса", "за", "и", "на", "от", "мл", "г", "кг", "л", "бр."):
            continue
        if re.match(r"^\d+(?:[.,/]\d+)?(?:мл|г|гр|кг|л|бр\.?|ml|g)$", tl):
            continue
        kept.append(t.strip(".,;"))
    lbl = " ".join(kept).strip()
    return lbl[:54] if lbl else full_title[:54]


def _make_family_id(shop_slug: str, city: str, cat_detail: str, brand: str, promo: float, reg: float, pack_bucket: str) -> str:
    raw = f"{shop_slug}|{city}|{cat_detail}|{brand}|{promo:.2f}|{reg:.2f}|{pack_bucket}"
    return "fam_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def cluster_variant_families(
    offers: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Layer 3: Collapse same-shop/same-brand/same-price/same-pack variants into 1 super-card.

    Preserves every individual SKU in `variant_rows` linked by `family_id`.
    """
    buckets: dict[tuple[str, str, str, str, str, float, float], list[dict[str, Any]]] = defaultdict(list)
    singletons: list[dict[str, Any]] = []

    for o in offers:
        brand = o.get("brand_canonical") or ""
        if not brand or len(brand) < 2:
            singletons.append(o)
            continue
        # Only cluster across identical promo price AND identical pack bucket (or both empty)
        reg_key = round(float(o.get("regular_price_eur") or 0.0), 2)
        key = (
            o["shop_slug"],
            o["city"],
            o.get("category_detail", ""),
            brand,
            o.get("pack_bucket", ""),
            round(float(o["promo_price_eur"]), 2),
            reg_key,
        )
        buckets[key].append(o)

    canonical_offers: list[dict[str, Any]] = []
    variant_rows: list[dict[str, Any]] = []
    families_count = 0
    cards_collapsed = 0

    for (slug, city, cat_det, brand, pack_bucket, promo, reg_key), grp in buckets.items():
        if len(grp) < 2:
            singletons.extend(grp)
            continue

        families_count += 1
        cards_collapsed += len(grp) - 1
        fam_id = _make_family_id(slug, city, cat_det, brand, promo, reg_key, pack_bucket)

        # Pick representative: prefer highest store count, then shortest clean name
        grp_sorted = sorted(
            grp,
            key=lambda x: (-int(x.get("varna_store_count") or 0), len(x.get("product_name", ""))),
        )
        rep = dict(grp_sorted[0])
        brand_disp = BRAND_DISPLAY.get(brand, brand.capitalize())

        # Shared tokens across all siblings build a clean super-card heading
        tok_sets = [set(re.sub(r"[^a-zа-я0-9]+", " ", x["product_name"].lower()).split()) for x in grp_sorted]
        common_toks = set.intersection(*tok_sets) if tok_sets else set()
        # Keep readable generic title
        pack_suffix = ""
        if pack_bucket.endswith("ml"):
            pack_suffix = f" ({pack_bucket[:-2]} мл)"
        elif pack_bucket.endswith("g"):
            gv = int(pack_bucket[:-1])
            pack_suffix = f" ({gv / 1000:.1f} кг)" if gv >= 1000 and gv % 100 == 0 else f" ({gv} г)"
        elif pack_bucket.endswith("pcs"):
            pack_suffix = f" ({pack_bucket[:-3]} бр.)"

        if cat_det and cat_det.lower() not in ("потребителска кошница", "други", "разпродажба / изчерпване", "от брошурата", "национална брошура"):
            # Example: "Schauma — Шампоани и грижа (400 мл)"
            clean_cat = cat_det
            if brand_disp.lower() in ("schauma", "syoss", "gliss", "loreal", "l'oréal", "pantene"):
                if "шампоан" in clean_cat.lower():
                    clean_cat = "Шампоан за коса"
            rep["product_name"] = f"{brand_disp} — {clean_cat}{pack_suffix}"
        else:
            rep["product_name"] = f"{brand_disp} — {rep['product_name'][:52]}{pack_suffix}"

        rep["family_id"] = fam_id
        rep["variant_count"] = len(grp_sorted)
        rep["varna_store_count"] = max(int(x.get("varna_store_count") or 0) for x in grp_sorted)
        all_sources = list(dict.fromkeys(s for x in grp_sorted for s in (x.get("sources") or [x.get("source_route", "")])))
        rep["sources"] = [s for s in all_sources if s]
        rep["source_route"] = " + ".join(_short_source(s) for s in rep["sources"][:2])
        rep["sources_json"] = json.dumps(rep["sources"], ensure_ascii=False)
        canonical_offers.append(rep)

        for idx, item in enumerate(grp_sorted, start=1):
            v_lbl = _extract_variant_label(item["product_name"], brand_disp, common_toks)
            variant_rows.append(
                {
                    "id": item["id"],
                    "family_id": fam_id,
                    "shop_slug": slug,
                    "product_name": item["product_name"],
                    "variant_label": v_lbl if len(v_lbl) >= 2 else f"Вариант #{idx}",
                    "promo_price_eur": round(float(item["promo_price_eur"]), 2),
                    "regular_price_eur": round(float(item["regular_price_eur"]), 2) if item.get("regular_price_eur") else None,
                    "discount_pct": float(item.get("discount_pct") or 0.0),
                    "savings_eur": float(item.get("savings_eur") or 0.0),
                    "unit_price_label": item.get("unit_price_label", ""),
                    "product_url": item.get("product_url", ""),
                    "source_route": item.get("source_route", ""),
                }
            )

    for s in singletons:
        s_out = dict(s)
        s_out["family_id"] = ""
        s_out["variant_count"] = 1
        s_out["sources_json"] = json.dumps(s_out.get("sources") or [s_out.get("source_route", "")], ensure_ascii=False)
        canonical_offers.append(s_out)

    # Strip internal helper keys
    for o in canonical_offers:
        o.pop("_was_caps", None)
        o.pop("_core_tokens", None)
        o.pop("pack_bucket", None)
        o.pop("sources", None)

    return canonical_offers, variant_rows, {
        "family_clusters_count": families_count,
        "variant_cards_collapsed": cards_collapsed,
        "final_cards_count": len(canonical_offers),
        "variant_rows_total": len(variant_rows),
    }


def normalize_dedup_and_cluster(raw_offers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Execute full 3-layer cleaning pipeline."""
    deduped, s12 = deduplicate_offers(raw_offers)
    canonical, variant_rows, s3 = cluster_variant_families(deduped)
    return canonical, variant_rows, {**s12, **s3}
