"""City-as-data registry for Bulgaria (multi-city EKATTE codes, presets, transit & anchor stores).

Keeping city definitions as structured data lets mobile & web clients switch cities cleanly
with zero hardcoded city names or coordinates inside UI code.
"""

from __future__ import annotations

from typing import Any

# Top Bulgarian cities directly available in KZP Open Data (kolkostruva.bg)
CITIES_DATA: list[dict[str, Any]] = [
    {
        "id": "varna",
        "name": "Варна",
        "ekatte": "10135",
        "default_lat": 43.2047,
        "default_lon": 27.9105,
        "transit_ticket_eur": 1.00,
        "fuel_source": "fuelo.net Варна",
        "presets": [
            {"id": "varna_center", "label": "Варна — Център (Катедрала)", "short_label": "Център", "lat": 43.2047, "lon": 27.9105},
            {"id": "varna_levski", "label": "Варна — кв. Левски", "short_label": "Левски", "lat": 43.2219, "lon": 27.9265},
            {"id": "varna_chayka", "label": "Варна — кв. Чайка", "short_label": "Чайка", "lat": 43.2195, "lon": 27.9408},
            {"id": "varna_mladost", "label": "Варна — кв. Младост", "short_label": "Младост", "lat": 43.2238, "lon": 27.8835},
            {"id": "varna_vladislavovo", "label": "Варна — кв. Владиславово", "short_label": "Владиславово", "lat": 43.2410, "lon": 27.8480},
            {"id": "varna_asparuhovo", "label": "Варна — кв. Аспарухово", "short_label": "Аспарухово", "lat": 43.1805, "lon": 27.8920},
        ],
        "anchor_stores": [],  # Loaded from 105 OSM Varna stores + VARNA_VERIFIED_FALLBACK_STORES
    },
    {
        "id": "sofia",
        "name": "София",
        "ekatte": "68134",
        "default_lat": 42.6977,
        "default_lon": 23.3219,
        "transit_ticket_eur": 0.82,
        "fuel_source": "fuelo.net София",
        "presets": [
            {"id": "sofia_center", "label": "София — Център (НДК)", "short_label": "Център", "lat": 42.6851, "lon": 23.3189},
            {"id": "sofia_mladost", "label": "София — ж.к. Младост", "short_label": "Младост", "lat": 42.6462, "lon": 23.3749},
            {"id": "sofia_lyulin", "label": "София — ж.к. Люлин", "short_label": "Люлин", "lat": 42.7192, "lon": 23.2554},
            {"id": "sofia_lozenets", "label": "София — кв. Лозенец", "short_label": "Лозенец", "lat": 42.6716, "lon": 23.3256},
            {"id": "sofia_druzhba", "label": "София — ж.к. Дружба", "short_label": "Дружба", "lat": 42.6656, "lon": 23.4004},
        ],
        "anchor_stores": [
            {"shop_slug": "kaufland", "store_name": "Kaufland София (Банишора)", "address": "ул. Скопие 1А", "lat": 42.7124, "lon": 23.3077},
            {"shop_slug": "kaufland", "store_name": "Kaufland София (Младост)", "address": "ул. Филип Аврамов 3", "lat": 42.6435, "lon": 23.3761},
            {"shop_slug": "lidl", "store_name": "Lidl София (Център)", "address": "ул. Г. С. Раковски", "lat": 42.6939, "lon": 23.3282},
            {"shop_slug": "lidl", "store_name": "Lidl София (Младост 1)", "address": "бул. Андрей Сахаров", "lat": 42.6524, "lon": 23.3775},
            {"shop_slug": "billa", "store_name": "BILLA София (бул. България)", "address": "бул. България 55", "lat": 42.6649, "lon": 23.2896},
            {"shop_slug": "billa", "store_name": "BILLA София (НДК)", "address": "бул. Патриарх Евтимий", "lat": 42.6889, "lon": 23.3228},
            {"shop_slug": "metro", "store_name": "METRO София (Цариградско шосе)", "address": "бул. Цариградско шосе km 7-11", "lat": 42.6458, "lon": 23.3965},
            {"shop_slug": "fantastico", "store_name": "Фантастико София (Студентски град)", "address": "ул. Акад. Борис Стефанов", "lat": 42.6512, "lon": 23.3477},
            {"shop_slug": "tmarket", "store_name": "T Market София (Лозенец)", "address": "ул. Златен рог", "lat": 42.6708, "lon": 23.3224},
            {"shop_slug": "lilly", "store_name": "Lilly Drogerie София (Витоша)", "address": "бул. Витоша 41", "lat": 42.6922, "lon": 23.3204},
            {"shop_slug": "dm", "store_name": "dm София (Граф Игнатиев)", "address": "ул. Граф Игнатиев", "lat": 42.6926, "lon": 23.3249},
            {"shop_slug": "hitmax", "store_name": "HIT-MAX София (Младост)", "address": "бул. Александър Малинов 75", "lat": 42.6439, "lon": 23.3742},
        ],
    },
    {
        "id": "plovdiv",
        "name": "Пловдив",
        "ekatte": "56784",
        "default_lat": 42.1354,
        "default_lon": 24.7453,
        "transit_ticket_eur": 0.51,
        "fuel_source": "fuelo.net Пловдив",
        "presets": [
            {"id": "plovdiv_center", "label": "Пловдив — Център", "short_label": "Център", "lat": 42.1449, "lon": 24.7484},
            {"id": "plovdiv_trakia", "label": "Пловдив — ж.к. Тракия", "short_label": "Тракия", "lat": 42.1361, "lon": 24.7858},
            {"id": "plovdiv_kyuchuk", "label": "Пловдив — Кючук Париж", "short_label": "Кючук Париж", "lat": 42.1211, "lon": 24.7440},
            {"id": "plovdiv_karshiaka", "label": "Пловдив — Кършияка", "short_label": "Кършияка", "lat": 42.1604, "lon": 24.7447},
        ],
        "anchor_stores": [
            {"shop_slug": "kaufland", "store_name": "Kaufland Пловдив (Тракия)", "address": "ул. Освобождение 41", "lat": 42.1369, "lon": 24.7801},
            {"shop_slug": "kaufland", "store_name": "Kaufland Пловдив (Кършияка)", "address": "бул. Брезовско шосе 127", "lat": 42.1628, "lon": 24.7565},
            {"shop_slug": "lidl", "store_name": "Lidl Пловдив (Тракия)", "address": "бул. Санкт Петербург", "lat": 42.1394, "lon": 24.7775},
            {"shop_slug": "billa", "store_name": "BILLA Пловдив (Център)", "address": "бул. Руски 54", "lat": 42.1397, "lon": 24.7393},
            {"shop_slug": "metro", "store_name": "METRO Пловдив", "address": "бул. Санкт Петербург 135", "lat": 42.1380, "lon": 24.7872},
            {"shop_slug": "tmarket", "store_name": "T Market Пловдив (Кючук Париж)", "address": "бул. Никола Вапцаров", "lat": 42.1235, "lon": 24.7429},
            {"shop_slug": "lilly", "store_name": "Lilly Drogerie Пловдив (Център)", "address": "ул. Княз Александър I", "lat": 42.1456, "lon": 24.7495},
            {"shop_slug": "dm", "store_name": "dm Пловдив (Главната)", "address": "ул. Райко Даскалов", "lat": 42.1489, "lon": 24.7494},
        ],
    },
    {
        "id": "burgas",
        "name": "Бургас",
        "ekatte": "07079",
        "default_lat": 42.5048,
        "default_lon": 27.4626,
        "transit_ticket_eur": 0.77,
        "fuel_source": "fuelo.net Бургас",
        "presets": [
            {"id": "burgas_center", "label": "Бургас — Център", "short_label": "Център", "lat": 42.4975, "lon": 27.4700},
            {"id": "burgas_slaveykov", "label": "Бургас — ж.к. Славейков", "short_label": "Славейков", "lat": 42.5236, "lon": 27.4561},
            {"id": "burgas_izgrev", "label": "Бургас — ж.к. Изгрев", "short_label": "Изгрев", "lat": 42.5270, "lon": 27.4694},
            {"id": "burgas_medrudnik", "label": "Бургас — ж.к. Меден рудник", "short_label": "Меден рудник", "lat": 42.4568, "lon": 27.4167},
        ],
        "anchor_stores": [
            {"shop_slug": "kaufland", "store_name": "Kaufland Бургас (Славейков)", "address": "ул. Янко Комитов 8", "lat": 42.5194, "lon": 27.4562},
            {"shop_slug": "lidl", "store_name": "Lidl Бургас (Изгрев)", "address": "бул. Димитър Димов", "lat": 42.5256, "lon": 27.4708},
            {"shop_slug": "billa", "store_name": "BILLA Бургас (Трапезица)", "address": "бул. Струга", "lat": 42.5091, "lon": 27.4596},
            {"shop_slug": "metro", "store_name": "METRO Бургас", "address": "бул. Стефан Стамболов", "lat": 42.5269, "lon": 27.4451},
            {"shop_slug": "lilly", "store_name": "Lilly Drogerie Бургас (Александровска)", "address": "ул. Александровска", "lat": 42.4958, "lon": 27.4730},
            {"shop_slug": "dm", "store_name": "dm Бургас (Galleria)", "address": "ул. Янко Комитов 6", "lat": 42.5204, "lon": 27.4573},
        ],
    },
]

EKATTE_TO_CITY: dict[str, dict[str, Any]] = {c["ekatte"]: c for c in CITIES_DATA}
CITY_BY_NAME: dict[str, dict[str, Any]] = {c["name"]: c for c in CITIES_DATA}
