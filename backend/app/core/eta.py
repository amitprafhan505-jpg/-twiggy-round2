"""Reusable ETA estimation helpers with explicit, documented assumptions.

This module intentionally avoids pretending to provide real-time GPS/traffic ETAs.
When user coordinates are supplied, it computes a straight-line Haversine distance
adjusted by a conservative urban road-detour factor and average speed.
When coordinates are absent (the default for profile-city queries), it uses a
documented baseline city travel estimate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

EARTH_RADIUS_KM = 6371.0
DEFAULT_CITY_TRAVEL_MINUTES = 15
URBAN_AVG_SPEED_KMH = 18.0
ROAD_DETOUR_FACTOR = 1.3
MIN_TRAVEL_MINUTES = 5
MAX_TRAVEL_MINUTES = 60

EstimationMethod = Literal["haversine_estimated", "city_baseline_estimate"]


@dataclass(frozen=True)
class EtaEstimate:
    prep_time_minutes: int
    estimated_travel_minutes: int
    estimated_total_minutes: int
    estimation_method: EstimationMethod
    distance_km: float | None
    assumptions: str


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def estimate_travel_minutes(
    distance_km: float | None = None,
    *,
    default_travel_minutes: int = DEFAULT_CITY_TRAVEL_MINUTES,
    avg_speed_kmh: float = URBAN_AVG_SPEED_KMH,
    road_detour_factor: float = ROAD_DETOUR_FACTOR,
    min_travel_minutes: int = MIN_TRAVEL_MINUTES,
    max_travel_minutes: int = MAX_TRAVEL_MINUTES,
) -> tuple[int, EstimationMethod, str]:
    """Estimate travel time in whole minutes and document the calculation method."""
    if distance_km is None:
        return (
            default_travel_minutes,
            "city_baseline_estimate",
            (
                f"Assumes {default_travel_minutes} min baseline intra-city delivery travel "
                "(user coordinates not provided); excludes live traffic and rider dispatch wait."
            ),
        )

    if distance_km < 0:
        raise ValueError("distance_km must be non-negative.")
    if avg_speed_kmh <= 0:
        raise ValueError("avg_speed_kmh must be positive.")

    road_km = distance_km * road_detour_factor
    raw_minutes = math.ceil((road_km / avg_speed_kmh) * 60.0)
    clamped = max(min_travel_minutes, min(max_travel_minutes, raw_minutes))
    return (
        clamped,
        "haversine_estimated",
        (
            f"Estimated from {distance_km:.2f} km Haversine distance × {road_detour_factor:.1f} road factor "
            f"at {avg_speed_kmh:.0f} km/h average urban speed (clamped to {min_travel_minutes}-{max_travel_minutes} min); "
            "excludes live traffic and rider dispatch wait."
        ),
    )


def estimate_eta(
    prep_time_minutes: int,
    *,
    user_lat: float | None = None,
    user_lon: float | None = None,
    restaurant_lat: float | None = None,
    restaurant_lon: float | None = None,
) -> EtaEstimate:
    """Calculate total ETA = preparation time + estimated travel time."""
    if prep_time_minutes < 0:
        raise ValueError("prep_time_minutes must be non-negative.")

    distance: float | None = None
    if (
        user_lat is not None
        and user_lon is not None
        and restaurant_lat is not None
        and restaurant_lon is not None
    ):
        distance = round(haversine_km(user_lat, user_lon, restaurant_lat, restaurant_lon), 2)

    travel_minutes, method, assumptions = estimate_travel_minutes(distance)
    return EtaEstimate(
        prep_time_minutes=prep_time_minutes,
        estimated_travel_minutes=travel_minutes,
        estimated_total_minutes=prep_time_minutes + travel_minutes,
        estimation_method=method,
        distance_km=distance,
        assumptions=assumptions,
    )
