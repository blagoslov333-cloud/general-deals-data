"""Location-based multi-stop shopping route, custom fuel/transport cost & marginal-stop optimizer."""

from __future__ import annotations

import itertools
import math
import urllib.parse
from typing import Any

from blagoslov333 import EUR_TO_BGN
from blagoslov333.contracts import FUEL_PRICES_VARNA_EUR

ROAD_FACTOR = 1.28  # Urban road distance multiplier over great-circle distance
DEFAULT_FUEL_EUR_PER_KM = 0.12  # Legacy fallback when no fuel profile specified
URBAN_DRIVE_KMH = 28.0
WALK_KMH = 4.8

VARNA_PRESETS: dict[str, dict[str, Any]] = {
    "varna_center": {"label": "Варна — Център (Катедрала)", "lat": 43.2047, "lon": 27.9105},
    "varna_levski": {"label": "Варна — кв. Левски", "lat": 43.2219, "lon": 27.9265},
    "varna_chayka": {"label": "Варна — кв. Чайка", "lat": 43.2195, "lon": 27.9408},
    "varna_mladost": {"label": "Варна — кв. Младост", "lat": 43.2238, "lon": 27.8835},
    "varna_vladislavovo": {"label": "Варна — кв. Владиславово", "lat": 43.2410, "lon": 27.8480},
    "varna_asparuhovo": {"label": "Варна — кв. Аспарухово", "lat": 43.1805, "lon": 27.8920},
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(min(1.0, a)))


def est_road_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return round(haversine_km(lat1, lon1, lat2, lon2) * ROAD_FACTOR, 2)


def pick_nearest_store(
    user_lat: float, user_lon: float, chain_stores: list[dict[str, Any]]
) -> dict[str, Any] | None:
    if not chain_stores:
        return None
    return min(
        chain_stores,
        key=lambda s: haversine_km(user_lat, user_lon, float(s["lat"]), float(s["lon"])),
    )


def solve_tsp_order(
    start_lat: float,
    start_lon: float,
    stops: list[dict[str, Any]],
    *,
    return_to_start: bool = True,
) -> tuple[list[dict[str, Any]], float]:
    """Return optimal visit order and total road km (exact for <=8 stops, 2-opt for >8)."""
    if not stops:
        return [], 0.0
    if len(stops) == 1:
        leg = est_road_km(start_lat, start_lon, stops[0]["lat"], stops[0]["lon"])
        total = round(leg * (2.0 if return_to_start else 1.0), 2)
        return list(stops), total

    n = len(stops)
    pts = [(start_lat, start_lon)] + [(float(s["lat"]), float(s["lon"])) for s in stops]
    dist = [[est_road_km(pts[i][0], pts[i][1], pts[j][0], pts[j][1]) for j in range(n + 1)] for i in range(n + 1)]

    def route_len(order: tuple[int, ...] | list[int]) -> float:
        d = dist[0][order[0]]
        for a, b in zip(order, order[1:]):
            d += dist[a][b]
        if return_to_start:
            d += dist[order[-1]][0]
        return d

    if n <= 8:
        best_order = min(itertools.permutations(range(1, n + 1)), key=route_len)
        return [stops[i - 1] for i in best_order], round(route_len(best_order), 2)

    # Nearest-neighbor + 2-opt for >8 stops
    unvisited = set(range(1, n + 1))
    cur = 0
    order = []
    while unvisited:
        nxt = min(unvisited, key=lambda x: dist[cur][x])
        order.append(nxt)
        unvisited.remove(nxt)
        cur = nxt

    improved = True
    while improved:
        improved = False
        best_d = route_len(order)
        for i in range(len(order) - 1):
            for j in range(i + 1, len(order)):
                cand = order[:i] + order[i : j + 1][::-1] + order[j + 1 :]
                cd = route_len(cand)
                if cd + 1e-6 < best_d:
                    order = cand
                    best_d = cd
                    improved = True
                    break
            if improved:
                break

    return [stops[i - 1] for i in order], round(route_len(order), 2)


def compute_transport_cost(
    total_km: float,
    stops_count: int,
    *,
    fuel_type: str = "a95",
    consumption_per_100: float | None = None,
    fuel_price_eur: float | None = None,
    parking_eur: float = 0.0,
    time_value_eur_per_hour: float = 0.0,
    fuel_eur_per_km_override: float | None = None,
) -> dict[str, Any]:
    """Compute exact trip cost (€) & speed from customizable vehicle/fuel profile."""
    prof = FUEL_PRICES_VARNA_EUR.get(fuel_type, FUEL_PRICES_VARNA_EUR["a95"])
    resolved_key = fuel_type if fuel_type in FUEL_PRICES_VARNA_EUR else "a95"
    mode = str(prof["mode"])
    speed_kmh = float(prof.get("speed_kmh", URBAN_DRIVE_KMH))
    eff_parking = max(0.0, float(parking_eur or 0.0))
    eff_cons = float(consumption_per_100) if (consumption_per_100 is not None and consumption_per_100 >= 0) else float(prof["default_consumption"])
    eff_price = float(fuel_price_eur) if (fuel_price_eur is not None and fuel_price_eur >= 0) else float(prof["price_eur"])

    if resolved_key == "walking":
        eur_per_km = 0.0
        fuel_cost = 0.0
        fixed_cost = 0.0
    elif resolved_key == "cycling":
        eur_per_km = 0.0
        fuel_cost = 0.0
        fixed_cost = 0.0
    elif resolved_key == "transit":
        eur_per_km = 0.0
        fuel_cost = 0.0
        fixed_cost = round(eff_price, 2) if stops_count > 0 else 0.0
    else:
        if fuel_eur_per_km_override is not None:
            eur_per_km = max(0.0, float(fuel_eur_per_km_override))
        else:
            eur_per_km = (eff_cons / 100.0) * eff_price
        fuel_cost = round(total_km * eur_per_km, 2)
        fixed_cost = eff_parking if stops_count > 0 else 0.0

    trip_cost = round(fuel_cost + fixed_cost, 2)
    est_minutes = round((total_km / speed_kmh) * 60.0 + stops_count * 6.0) if stops_count > 0 else 0
    return {
        "fuel_type": resolved_key,
        "fuel_label": prof["label"],
        "fuel_unit": prof["unit"],
        "mode": mode,
        "speed_kmh": speed_kmh,
        "consumption_per_100": round(eff_cons, 2),
        "fuel_price_eur": round(eff_price, 2),
        "eur_per_km": round(eur_per_km, 4),
        "parking_eur": round(eff_parking if mode == "driving" else 0.0, 2),
        "fuel_cost_eur": fuel_cost,
        "fixed_cost_eur": round(fixed_cost, 2),
        "trip_cost_eur": trip_cost,
        "est_minutes": est_minutes,
        "time_value_eur_per_hour": round(max(0.0, float(time_value_eur_per_hour or 0.0)), 2),
    }


def build_waze_url(lat: float, lon: float) -> str:
    """Build $0 Waze single-destination navigation URL."""
    return f"https://waze.com/ul?ll={lat:.6f},{lon:.6f}&navigate=yes"


def build_google_maps_url(
    start_lat: float,
    start_lon: float,
    ordered_stops: list[dict[str, Any]],
    *,
    mode: str = "driving",
) -> str:
    if not ordered_stops:
        return ""
    valid_mode = mode if mode in ("driving", "walking", "bicycling", "transit") else "driving"
    origin = f"{start_lat:.6f},{start_lon:.6f}"
    dest = f"{ordered_stops[-1]['lat']:.6f},{ordered_stops[-1]['lon']:.6f}"
    params: dict[str, str] = {
        "api": "1",
        "origin": origin,
        "destination": dest,
        "travelmode": valid_mode,
    }
    if len(ordered_stops) > 1:
        wps = [f"{s['lat']:.6f},{s['lon']:.6f}" for s in ordered_stops[:-1]]
        params["waypoints"] = "|".join(wps)
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(params)


def optimize_basket_route(
    user_lat: float,
    user_lon: float,
    basket_offers: list[dict[str, Any]],
    stores_by_shop: dict[str, list[dict[str, Any]]],
    *,
    mode: str | None = None,
    fuel_type: str | None = None,
    consumption_per_100: float | None = None,
    fuel_price_eur: float | None = None,
    parking_eur: float = 0.0,
    time_value_eur_per_hour: float = 0.0,
    fuel_eur_per_km: float | None = None,
    return_to_start: bool = True,
) -> dict[str, Any]:
    """Compute optimal shopping route, custom fuel-adjusted net savings, trade-offs & marginal stop pruning."""
    # Backward-compatible mode -> fuel_type resolution
    if fuel_type is None:
        if mode == "walking":
            resolved_fuel = "walking"
        elif mode == "bicycling":
            resolved_fuel = "cycling"
        elif mode == "transit":
            resolved_fuel = "transit"
        else:
            resolved_fuel = "a95"
    else:
        resolved_fuel = fuel_type

    by_shop: dict[str, list[dict[str, Any]]] = {}
    for off in basket_offers:
        by_shop.setdefault(off["shop_slug"], []).append(off)

    raw_stops: list[dict[str, Any]] = []
    for slug, items in by_shop.items():
        branch = pick_nearest_store(user_lat, user_lon, stores_by_shop.get(slug, []))
        if branch is None:
            branch = {
                "shop_slug": slug,
                "shop_name": items[0]["shop_name"],
                "store_name": f"{items[0]['shop_name']} (Варна)",
                "address": "Варна",
                "lat": 43.2141,
                "lon": 27.9147,
            }
        promo_sum = round(sum(float(x["promo_price_eur"]) for x in items), 2)
        reg_sum = round(
            sum(float(x["regular_price_eur"] or x["promo_price_eur"]) for x in items), 2
        )
        sav_sum = round(max(0.0, reg_sum - promo_sum), 2)
        raw_stops.append(
            {
                "shop_slug": slug,
                "shop_name": items[0]["shop_name"],
                "store_name": branch["store_name"],
                "address": branch.get("address", "Варна"),
                "lat": float(branch["lat"]),
                "lon": float(branch["lon"]),
                "item_count": len(items),
                "promo_total_eur": promo_sum,
                "regular_total_eur": reg_sum,
                "savings_eur": sav_sum,
                "items": items,
            }
        )

    ordered, total_km = solve_tsp_order(
        user_lat, user_lon, raw_stops, return_to_start=return_to_start
    )

    transport = compute_transport_cost(
        total_km,
        len(ordered),
        fuel_type=resolved_fuel,
        consumption_per_100=consumption_per_100,
        fuel_price_eur=fuel_price_eur,
        parking_eur=parking_eur,
        time_value_eur_per_hour=time_value_eur_per_hour,
        fuel_eur_per_km_override=fuel_eur_per_km,
    )
    eur_per_km = transport["eur_per_km"]
    speed = transport["speed_kmh"]
    eff_mode = transport["mode"]
    tv_hr = transport["time_value_eur_per_hour"]

    # Compute leg-by-leg distances & marginal-stop profitability
    prev_lat, prev_lon = user_lat, user_lon
    for idx, st in enumerate(ordered, start=1):
        st["stop_order"] = idx
        st["leg_km"] = est_road_km(prev_lat, prev_lon, st["lat"], st["lon"])
        prev_lat, prev_lon = st["lat"], st["lon"]
        if len(ordered) >= 2:
            without = [x for x in ordered if x["shop_slug"] != st["shop_slug"]]
            _, without_km = solve_tsp_order(user_lat, user_lon, without, return_to_start=return_to_start)
            detour_km = max(0.0, round(total_km - without_km, 2))
        else:
            detour_km = total_km
        detour_cost = round(detour_km * eur_per_km, 2)
        detour_mins = round((detour_km / speed) * 60.0 + 6.0)
        time_pen = round((detour_mins / 60.0) * tv_hr, 2)
        marginal_net = round(st["savings_eur"] - detour_cost - time_pen, 2)
        st["detour_km"] = detour_km
        st["detour_cost_eur"] = detour_cost
        st["detour_minutes"] = detour_mins
        st["marginal_net_eur"] = marginal_net
        st["worth_it"] = marginal_net > 0.0

    return_km = est_road_km(prev_lat, prev_lon, user_lat, user_lon) if (ordered and return_to_start) else 0.0

    promo_total = round(sum(s["promo_total_eur"] for s in ordered), 2)
    regular_total = round(sum(s["regular_total_eur"] for s in ordered), 2)
    gross_savings = round(max(0.0, regular_total - promo_total), 2)
    trip_cost_eur = transport["trip_cost_eur"]
    net_savings = round(gross_savings - trip_cost_eur, 2)
    savings_pct = round((gross_savings / regular_total * 100.0), 1) if regular_total > 0 else 0.0

    # Recommended pruned route if any stop is unprofitable detour
    unprofitable = [s for s in ordered if not s["worth_it"]]
    recommended_pruned_route: dict[str, Any] | None = None
    if unprofitable and len(ordered) >= 2:
        keep = [s for s in ordered if s["worth_it"]]
        if keep:
            _, p_km = solve_tsp_order(user_lat, user_lon, keep, return_to_start=return_to_start)
            p_trans = compute_transport_cost(
                p_km,
                len(keep),
                fuel_type=resolved_fuel,
                consumption_per_100=consumption_per_100,
                fuel_price_eur=fuel_price_eur,
                parking_eur=parking_eur,
                time_value_eur_per_hour=time_value_eur_per_hour,
                fuel_eur_per_km_override=fuel_eur_per_km,
            )
            p_gross = round(sum(s["savings_eur"] for s in keep), 2)
            p_net = round(p_gross - p_trans["trip_cost_eur"], 2)
            recommended_pruned_route = {
                "skipped_shops": [s["shop_name"] for s in unprofitable],
                "kept_stops": len(keep),
                "distance_km": p_km,
                "est_minutes": p_trans["est_minutes"],
                "gross_savings_eur": p_gross,
                "trip_cost_eur": p_trans["trip_cost_eur"],
                "net_savings_eur": p_net,
                "net_gain_vs_full_eur": round(p_net - net_savings, 2),
            }

    # Pareto trade-off: top-1 shop vs top-2 shops vs full route
    ranked_shops = sorted(raw_stops, key=lambda s: s["savings_eur"], reverse=True)
    tradeoffs: list[dict[str, Any]] = []
    for k in sorted({1, min(2, len(ranked_shops)), len(ranked_shops)}):
        if k <= 0:
            continue
        subset = ranked_shops[:k]
        _, sub_km = solve_tsp_order(user_lat, user_lon, subset, return_to_start=return_to_start)
        sub_trans = compute_transport_cost(
            sub_km,
            k,
            fuel_type=resolved_fuel,
            consumption_per_100=consumption_per_100,
            fuel_price_eur=fuel_price_eur,
            parking_eur=parking_eur,
            time_value_eur_per_hour=time_value_eur_per_hour,
            fuel_eur_per_km_override=fuel_eur_per_km,
        )
        sub_gross = round(sum(s["savings_eur"] for s in subset), 2)
        sub_net = round(sub_gross - sub_trans["trip_cost_eur"], 2)
        label = "Само топ 1 магазин" if k == 1 else ("Топ 2 магазина" if k == 2 and k < len(ranked_shops) else f"Пълен маршрут ({k} магазина)")
        tradeoffs.append(
            {
                "stops": k,
                "label": label,
                "shops": [s["shop_name"] for s in subset],
                "distance_km": sub_km,
                "est_minutes": sub_trans["est_minutes"],
                "gross_savings_eur": sub_gross,
                "trip_cost_eur": sub_trans["trip_cost_eur"],
                "net_savings_eur": sub_net,
                "net_savings_bgn": round(sub_net * EUR_TO_BGN, 2),
            }
        )

    return {
        "start": {"lat": user_lat, "lon": user_lon},
        "mode": eff_mode,
        "transport": transport,
        "return_to_start": return_to_start,
        "stops_count": len(ordered),
        "items_count": len(basket_offers),
        "total_distance_km": total_km,
        "distance_basis": "estimated_haversine_1_28",
        "distance_uncertainty_pct": 20,
        "distance_label": "Оценка по въздух × 1.28 (±20%)",
        "trip_cost_range_eur": [round(trip_cost_eur * 0.8, 2), round(trip_cost_eur * 1.2, 2)],
        "return_leg_km": return_km,
        "est_minutes": transport["est_minutes"],
        "regular_total_eur": regular_total,
        "promo_total_eur": promo_total,
        "gross_savings_eur": gross_savings,
        "gross_savings_bgn": round(gross_savings * EUR_TO_BGN, 2),
        "trip_cost_eur": trip_cost_eur,
        "net_savings_eur": net_savings,
        "net_savings_bgn": round(net_savings * EUR_TO_BGN, 2),
        "savings_pct": savings_pct,
        "google_maps_url": build_google_maps_url(user_lat, user_lon, ordered, mode=eff_mode),
        "waze_next_stop_url": build_waze_url(ordered[0]["lat"], ordered[0]["lon"]) if ordered else "",
        "stops": ordered,
        "tradeoffs": tradeoffs,
        "recommended_pruned_route": recommended_pruned_route,
    }
