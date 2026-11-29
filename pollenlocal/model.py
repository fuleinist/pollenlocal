"""Pure deterministic grass pollen nowcast model. No I/O."""

from __future__ import annotations

import math
from typing import Any

# Tuning assumption mapping concentration proxy to the 0-10 index scale (not a measurement).
REF_CONC = 900.0
NEUTRAL_GRASS_WEIGHT = 0.6
DECORRELATION_KM = 12.0
MAX_TRAP_AGE_DAYS = 7.0


def clamp(value: float, low: float, high: float) -> float:
    """Clamp value into [low, high]."""
    return max(low, min(high, value))


def emission_potential(
    temp_c: float, rh_pct: float, precip_mm: float, wind_kmh: float
) -> float:
    """Compute hourly grass pollen emission potential E in [0, 100]."""
    temp_term = clamp((temp_c - 10.0) / 20.0, 0.0, 1.0)
    dry_term = clamp((70.0 - rh_pct) / 45.0, 0.0, 1.0)
    wind_term = clamp(wind_kmh / 25.0, 0.0, 1.0)
    rain_term = 1.0 if precip_mm <= 0.0 else max(0.0, 1.0 - precip_mm / 5.0)
    return (
        100.0
        * temp_term
        * (0.55 + 0.45 * dry_term)
        * (0.5 + 0.5 * wind_term)
        * rain_term
    )


def mixing_factor(blh_m: float | None) -> float:
    """Compute atmospheric mixing factor M in [0.35, 2.0]."""
    height = 600.0 if blh_m is None else float(blh_m)
    return clamp(600.0 / max(height, 150.0), 0.35, 2.0)


def model_index(
    temp_c: float,
    rh_pct: float,
    precip_mm: float,
    wind_kmh: float,
    blh_m: float | None,
    grass_factor: float | None = None,
) -> float:
    """Compute unanchored 0-10 grass pollen index from weather and grass cover."""
    emission = emission_potential(temp_c, rh_pct, precip_mm, wind_kmh)
    mixing = mixing_factor(blh_m)
    grass_weight = NEUTRAL_GRASS_WEIGHT if grass_factor is None else float(grass_factor)
    conc = emission * mixing * grass_weight
    return clamp(10.0 * conc / REF_CONC, 0.0, 10.0)


def grain_to_index(count: float) -> float:
    """Map AusPollen grains/m^3 count to the 0-10 scale."""
    c = max(0.0, float(count))
    if c < 20.0:
        return 3.9 * c / 20.0
    if c < 50.0:
        return 3.9 + 3.0 * (c - 20.0) / 30.0
    if c < 100.0:
        return 6.9 + 2.0 * (c - 50.0) / 50.0
    return min(10.0, 8.9 + 1.1 * (c - 100.0) / 100.0)


grainToIndex = grain_to_index


def anchor_index(
    raw_index: float,
    trap_count: float | None,
    distance_km: float | None,
    trap_age_days: float | None,
) -> tuple[float, bool, float]:
    """Blend model index with a nearby trap reading. Returns (index, anchored, weight)."""
    if (
        trap_count is None
        or distance_km is None
        or trap_age_days is None
        or trap_age_days < 0.0
        or trap_age_days > MAX_TRAP_AGE_DAYS
    ):
        return clamp(raw_index, 0.0, 10.0), False, 0.0
    weight = math.exp(-max(0.0, distance_km) / DECORRELATION_KM)
    t_idx = grain_to_index(trap_count)
    blended = weight * t_idx + (1.0 - weight) * raw_index
    return clamp(blended, 0.0, 10.0), True, weight


def confidence_half_width(
    anchored: bool,
    grass_available: bool,
    distance_km: float | None = None,
    trap_age_days: float | None = None,
) -> float:
    """Compute confidence band half-width clamped to [0.6, 3.5]."""
    hw = 1.2
    if not anchored:
        hw += 1.0
    if not grass_available:
        hw += 0.8
    if anchored and trap_age_days is not None:
        extra_days = max(0, int(math.floor(trap_age_days - 1.0)))
        hw += min(1.2, 0.3 * extra_days)
        if distance_km is not None and distance_km <= 3.0 and trap_age_days < 1.0:
            hw -= 0.5
    return clamp(hw, 0.6, 3.5)


def confidence_band(index: float, half_width: float) -> list[float]:
    """Return [low, high] confidence band clamped to [0, 10] and rounded to 2 decimals."""
    low = round(clamp(index - half_width, 0.0, 10.0), 2)
    high = round(clamp(index + half_width, 0.0, 10.0), 2)
    return [low, high]


def confidence_label(half_width: float) -> str:
    """Map confidence half-width to narrow, moderate, or wide."""
    if half_width <= 1.2:
        return "narrow"
    if half_width <= 2.0:
        return "moderate"
    return "wide"


def level_label(index: float) -> str:
    """Map 0-10 index to text risk level."""
    val = clamp(float(index), 0.0, 10.0)
    if val < 3.0:
        return "low"
    if val < 6.0:
        return "moderate"
    if val < 8.0:
        return "high"
    return "very high"


def build_drivers(
    temp_c: float, rh_pct: float, precip_mm: float, wind_kmh: float, blh_m: float | None
) -> list[dict[str, Any]]:
    """Return 2 to 4 normalized drivers sorted by descending weight summing to 1.0."""
    blh_val = 600.0 if blh_m is None else float(blh_m)
    temp_score = max(0.05, clamp((temp_c - 10.0) / 20.0, 0.0, 1.0))
    dry_score = max(0.05, clamp((70.0 - rh_pct) / 45.0, 0.0, 1.0))
    wind_score = max(0.05, clamp(wind_kmh / 25.0, 0.0, 1.0))
    mix_score = max(0.05, (mixing_factor(blh_val) - 0.35) / 1.65)

    items = [
        ("temperature", "Warm air" if temp_c >= 20 else ("Mild air" if temp_c >= 14 else "Cool air"), temp_score, temp_c, "C"),
        ("humidity", "Dry air" if rh_pct <= 50 else "Humid air", dry_score, rh_pct, "%"),
        ("wind", "Strong wind" if wind_kmh >= 25 else ("Breeze" if wind_kmh >= 10 else "Light wind"), wind_score, wind_kmh, "km/h"),
        ("mixing", "Shallow mixing layer" if blh_val < 600 else "Deep mixing layer", mix_score, blh_val, "m"),
    ]
    if precip_mm > 0.0:
        rain_score = clamp(precip_mm / 5.0, 0.25, 1.0)
        items.append(("rain", "Rain washout", rain_score, precip_mm, "mm"))

    items.sort(key=lambda row: row[2], reverse=True)
    top = items[:4]
    total = sum(row[2] for row in top)
    raw_weights = [row[2] / total for row in top]
    rounded = [round(w, 2) for w in raw_weights[:-1]]
    last = round(max(0.0, 1.0 - sum(rounded)), 2)
    weights = sorted(rounded + [last], reverse=True)

    return [
        {
            "key": key,
            "label": label,
            "weight": weight,
            "value": round(float(val), 2),
            "unit": unit,
        }
        for (key, label, _score, val, unit), weight in zip(top, weights)
    ]


def build_reason(
    temp_c: float, rh_pct: float, precip_mm: float, wind_kmh: float, blh_m: float | None
) -> str:
    """Return one plain STE100 sentence (<=20 words) explaining current risk."""
    if precip_mm >= 1.0:
        return "Rain washes pollen from the air and lowers local grass pollen risk."
    temp_word = "Warm" if temp_c >= 22 else ("Mild" if temp_c >= 14 else "Cool")
    rh_word = "dry" if rh_pct <= 50 else "humid"
    wind_word = "windy" if wind_kmh >= 25 else ("breezy" if wind_kmh >= 10 else "calm")
    blh_val = 600.0 if blh_m is None else float(blh_m)
    mix_phrase = "a shallow mixing layer" if blh_val < 600 else "a deep mixing layer"
    return f"{temp_word}, {rh_word}, and {wind_word} air with {mix_phrase}."


def summarize_days(hourly_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate hourly index rows into up to 7 daily summaries."""
    buckets: dict[str, list[float]] = {}
    for row in hourly_rows:
        day = str(row["time"])[:10]
        buckets.setdefault(day, []).append(float(row["index"]))
    days = []
    for day in sorted(buckets.keys())[:7]:
        vals = buckets[day]
        day_max = round(max(vals), 2)
        day_mean = round(sum(vals) / len(vals), 2)
        days.append(
            {"date": day, "max": day_max, "mean": day_mean, "level": level_label(day_max)}
        )
    return days
