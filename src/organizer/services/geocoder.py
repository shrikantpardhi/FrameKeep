"""Offline reverse geocoding service (uses reverse_geocoder if installed, else Haversine city table)."""

from __future__ import annotations

import math
from typing import Optional

try:
    import reverse_geocoder as rg  # type: ignore
except ImportError:
    rg = None  # type: ignore


# Compact offline fallback table of major cities (lat, lon, label)
_FALLBACK_CITIES: list[tuple[float, float, str]] = [
    (28.6139, 77.2090, "New Delhi, IN"),
    (19.0760, 72.8777, "Mumbai, IN"),
    (12.9716, 77.5946, "Bengaluru, IN"),
    (26.9124, 75.7873, "Jaipur, IN"),
    (24.5854, 73.7125, "Udaipur, IN"),
    (15.2993, 74.1240, "Goa, IN"),
    (17.3850, 78.4867, "Hyderabad, IN"),
    (13.0827, 80.2707, "Chennai, IN"),
    (22.5726, 88.3639, "Kolkata, IN"),
    (18.5204, 73.8567, "Pune, IN"),
    (23.0225, 72.5714, "Ahmedabad, IN"),
    (31.1048, 77.1734, "Shimla, IN"),
    (32.2432, 77.1892, "Manali, IN"),
    (30.0869, 78.2676, "Rishikesh, IN"),
    (27.1767, 78.0081, "Agra, IN"),
    (25.3176, 82.9739, "Varanasi, IN"),
    (9.9312, 76.2673, "Kochi, IN"),
    (51.5074, -0.1278, "London, UK"),
    (48.8566, 2.3522, "Paris, FR"),
    (40.7128, -74.0060, "New York, US"),
    (37.7749, -122.4194, "San Francisco, US"),
    (34.0522, -118.2437, "Los Angeles, US"),
    (25.2048, 55.2708, "Dubai, AE"),
    (1.3521, 103.8198, "Singapore, SG"),
    (13.7563, 100.5018, "Bangkok, TH"),
    (-8.4095, 115.1889, "Bali, ID"),
    (35.6762, 139.6503, "Tokyo, JP"),
    (41.9028, 12.4964, "Rome, IT"),
    (47.3769, 8.5417, "Zurich, CH"),
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def reverse_geocode_point(lat: Optional[float], lon: Optional[float]) -> Optional[str]:
    if lat is None or lon is None:
        return None
    if rg is not None:
        try:
            res = rg.search([(lat, lon)], verbose=False)
            if res:
                city = res[0].get("name", "")
                cc = res[0].get("cc", "")
                if city:
                    return f"{city}, {cc}".strip(", ")
        except Exception:
            pass

    best_label = None
    best_dist = 99999.0
    for c_lat, c_lon, label in _FALLBACK_CITIES:
        d = _haversine_km(lat, lon, c_lat, c_lon)
        if d < best_dist:
            best_dist = d
            best_label = label
    if best_label and best_dist <= 90.0:
        return best_label

    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.2f}°{ns}, {abs(lon):.2f}°{ew}"
