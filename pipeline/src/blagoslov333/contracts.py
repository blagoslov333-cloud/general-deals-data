"""Native-first modular contracts, schema v2 definitions, and extension points for Blagoslov333.

Designed so Path B (Native Android Kotlin + Jetpack Compose + Room + Google Play release)
consumes versioned, legal, deterministic bundles with zero bolted-on patches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import httpx

SCHEMA_VERSION = 2

CAPABILITIES: tuple[str, ...] = (
    "dedup_v2",
    "variant_families",
    "unit_pricing",
    "custom_fuel_v2",
    "marginal_stop_pruner",
    "offline_fts5",
    "google_maps_dir",
    "waze_nav",
    "real_road_osrm",
    "multi_city_data",
    "stale_detection",
    "broken_scrape_alarm",
    "user_pdf_pypdf",
    "play_store_ready_schema",
)

# Verified Varna average fuel prices (fuelo.net, 2026-12-29) + zero-cost transport modes.
# Note: Users can override consumption or price per unit directly in UI/API or wire a free
# Fuelo API v2 key (FUELO_API_KEY env var — never committed) for daily auto-refresh.
FUEL_PRICES_VARNA_EUR: dict[str, dict[str, Any]] = {
    "a95": {
        "label": "Бензин А95",
        "unit": "л",
        "price_eur": 1.43,
        "default_consumption": 7.5,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "fuelo.net Варна (29.12.2026)",
    },
    "diesel": {
        "label": "Дизел",
        "unit": "л",
        "price_eur": 1.68,
        "default_consumption": 6.0,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "fuelo.net Варна (29.12.2026)",
    },
    "lpg": {
        "label": "Газ (LPG)",
        "unit": "л",
        "price_eur": 0.76,
        "default_consumption": 9.5,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "fuelo.net Варна (29.12.2026)",
    },
    "cng": {
        "label": "Метан (CNG)",
        "unit": "кг",
        "price_eur": 1.90,
        "default_consumption": 4.8,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "fuelo.net Варна (29.12.2026)",
    },
    "hybrid": {
        "label": "Хибрид (А95)",
        "unit": "л",
        "price_eur": 1.43,
        "default_consumption": 4.8,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "fuelo.net Варна (29.12.2026)",
    },
    "ev_home": {
        "label": "Електромобил (домашен ток)",
        "unit": "kWh",
        "price_eur": 0.14,
        "default_consumption": 16.0,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "Ориентир битова тарифа",
    },
    "ev_public": {
        "label": "Електромобил (публична станция)",
        "unit": "kWh",
        "price_eur": 0.40,
        "default_consumption": 16.0,
        "mode": "driving",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 28.0,
        "source": "Ориентир DC/AC станция",
    },
    "transit": {
        "label": "Градски транспорт (Варна)",
        "unit": "билет",
        "price_eur": 1.00,
        "default_consumption": 0.0,
        "mode": "transit",
        "fixed_cost_eur": 1.00,
        "speed_kmh": 18.0,
        "source": "Ориентир билет Варна (0 € с карта)",
    },
    "cycling": {
        "label": "Велосипед",
        "unit": "",
        "price_eur": 0.0,
        "default_consumption": 0.0,
        "mode": "bicycling",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 14.0,
        "source": "Безплатно",
    },
    "walking": {
        "label": "Пеша",
        "unit": "",
        "price_eur": 0.0,
        "default_consumption": 0.0,
        "mode": "walking",
        "fixed_cost_eur": 0.0,
        "speed_kmh": 4.8,
        "source": "Безплатно",
    },
}


@dataclass(frozen=True, slots=True)
class TransportConfig:
    """Immutable transport & cost configuration passed between UI, API, and native Android."""

    fuel_type: str = "a95"
    consumption_per_100: float | None = None
    fuel_price_eur: float | None = None
    parking_eur: float = 0.0
    time_value_eur_per_hour: float = 0.0
    fuel_eur_per_km_override: float | None = None
    return_to_start: bool = True


@dataclass(slots=True)
class AdapterResult:
    """Standard output from any retail/open-data source adapter."""

    adapter_id: str
    label: str
    offers: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class SourceAdapter(Protocol):
    """Contract for pluggable first-class data sources (retailer, open data, PDF, affiliate)."""

    adapter_id: str
    label: str
    legal_basis: str

    def run(
        self,
        client: httpx.Client,
        *,
        fresh: bool = False,
        scratch_dir: Any = None,
    ) -> AdapterResult: ...
