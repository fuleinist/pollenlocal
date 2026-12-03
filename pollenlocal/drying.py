"""Pure deterministic 48-hour washing-line drying window scorer. No I/O."""

from __future__ import annotations

from typing import Any

DRY_PRECIP_MM = 0.05
WINDOW_HOURS = 3
MAX_WINDOWS = 3
GOOD_SCORE = 55
FAIR_SCORE = 30
DEPOSITION_WEIGHT = 0.70
NOTE = (
    "Deposition score only, not a measured count. "
    "Rain and pollen come from the hourly forecast."
)


def clamp(value: float, low: float, high: float) -> float:
    """Clamp value into [low, high]."""
    return max(low, min(high, value))


def dry_power(temp_c: float, rh_pct: float, wind_kmh: float) -> float:
    """Compute hourly drying power in [0, 1] from temperature, humidity, and wind."""
    temp_term = clamp((temp_c - 5.0) / 25.0, 0.0, 1.0)
    rh_term = clamp((100.0 - rh_pct) / 70.0, 0.0, 1.0)
    wind_term = clamp(wind_kmh / 30.0, 0.0, 1.0)
    return clamp(0.40 * temp_term + 0.30 * rh_term + 0.30 * wind_term, 0.0, 1.0)


def impaction_factor(wind_kmh: float) -> float:
    """Compute wind-driven pollen impaction multiplier in [0.6, 1.0]."""
    wind_term = clamp(wind_kmh / 30.0, 0.0, 1.0)
    return 0.60 + 0.40 * wind_term


def deposition(pollen_index: float, wind_kmh: float) -> float:
    """Compute normalized pollen deposition penalty in [0, 1]."""
    return clamp(
        (clamp(pollen_index, 0.0, 10.0) / 10.0) * impaction_factor(wind_kmh),
        0.0,
        1.0,
    )


def hour_score(
    temp_c: float,
    rh_pct: float,
    wind_kmh: float,
    precip_mm: float,
    pollen_index: float,
) -> float:
    """Compute hourly washing-line drying score in [0, 100]."""
    if precip_mm > DRY_PRECIP_MM:
        return 0.0
    return (
        100.0
        * dry_power(temp_c, rh_pct, wind_kmh)
        * (1.0 - DEPOSITION_WEIGHT * deposition(pollen_index, wind_kmh))
    )


def verdict_for(score: float) -> str:
    """Map numeric drying score to good, fair, or poor."""
    if score >= GOOD_SCORE:
        return "good"
    if score >= FAIR_SCORE:
        return "fair"
    return "poor"


def reason_for(score: float, pollen_index: float, dry_power_value: float) -> str:
    """Return one plain sentence (<=20 words) explaining a drying window score."""
    if score < FAIR_SCORE:
        return "Humid, still air slows drying and leaves pollen on the fabric."
    if pollen_index >= 6.0:
        return "Pollen is high, so the washing picks up grains even in good drying air."
    if dry_power_value >= 0.6:
        return "Dry air and a steady breeze give a clean, fast dry."
    return "Mild drying air with low pollen. The wash will dry slowly but cleanly."


def build_windows(hours: list[dict[str, Any]]) -> dict[str, Any]:
    """Select up to MAX_WINDOWS non-overlapping 3-hour drying blocks from up to 48 hours."""
    scanned = hours[:48]
    if len(scanned) < WINDOW_HOURS:
        return {"windows": [], "hoursChecked": len(scanned), "note": NOTE}

    candidates: list[tuple[int, dict[str, Any]]] = []
    for start_idx in range(len(scanned) - WINDOW_HOURS + 1):
        block = scanned[start_idx : start_idx + WINDOW_HOURS]
        if any(float(row["precipMm"]) > DRY_PRECIP_MM for row in block):
            continue

        scores = [
            hour_score(
                float(row["tempC"]),
                float(row["rhPct"]),
                float(row["windKmh"]),
                float(row["precipMm"]),
                float(row["index"]),
            )
            for row in block
        ]
        score = int(clamp(round(sum(scores) / WINDOW_HOURS), 0, 100))
        mean_pollen = round(
            sum(float(row["index"]) for row in block) / WINDOW_HOURS, 2
        )
        mean_dp = (
            sum(
                dry_power(
                    float(row["tempC"]),
                    float(row["rhPct"]),
                    float(row["windKmh"]),
                )
                for row in block
            )
            / WINDOW_HOURS
        )
        rain_mm = round(max(float(row["precipMm"]) for row in block), 2)

        window = {
            "start": str(block[0]["time"]),
            "end": str(block[-1]["time"]),
            "hours": WINDOW_HOURS,
            "score": score,
            "verdict": verdict_for(score),
            "rainMm": rain_mm,
            "pollenIndex": mean_pollen,
            "reason": reason_for(score, mean_pollen, mean_dp),
        }
        candidates.append((start_idx, window))

    candidates.sort(key=lambda item: (-item[1]["score"], item[1]["start"]))

    selected: list[dict[str, Any]] = []
    used_indices: set[int] = set()
    for start_idx, window in candidates:
        block_indices = range(start_idx, start_idx + WINDOW_HOURS)
        if any(idx in used_indices for idx in block_indices):
            continue
        used_indices.update(block_indices)
        selected.append(window)
        if len(selected) >= MAX_WINDOWS:
            break

    return {
        "windows": selected,
        "hoursChecked": len(scanned),
        "note": NOTE,
    }
