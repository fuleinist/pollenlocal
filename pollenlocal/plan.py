"""Pure deterministic 48-hour hay fever action plan builder. No I/O."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pollenlocal import model

TIME_FMT = "%Y-%m-%dT%H:%M"
ASCIA_SOURCE = "ASCIA hay fever guidance"
MODEL_SOURCE = "pollenlocal model"
PLAN_NOTE = (
    "This plan is an environmental estimate, not medical advice. "
    "Follow your own doctor's plan."
)


def _parse_time(ts: str) -> datetime:
    return datetime.strptime(str(ts), TIME_FMT)


def _fmt_time(dt: datetime) -> str:
    return dt.strftime(TIME_FMT)


def _hhmm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _two_hour_blocks(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(rows[i], rows[i + 1]) for i in range(len(rows) - 1)]


def _block_mean(block: tuple[dict[str, Any], dict[str, Any]]) -> float:
    return (float(block[0]["index"]) + float(block[1]["index"])) / 2.0


def _is_daylight(row: dict[str, Any]) -> bool:
    hour = _parse_time(row["time"]).hour
    return 7 <= hour < 19


def _medicine_item(
    peak: dict[str, Any], first_dt: datetime
) -> dict[str, Any]:
    peak_dt = _parse_time(peak["time"])
    med_dt = max(first_dt, peak_dt - timedelta(hours=2))
    if float(peak["index"]) >= 3.0:
        title = "Take your hay fever medicine"
        detail = (
            f"Take your medicine about 2 hours before the peak at {_hhmm(peak_dt)}. "
            "Follow your own doctor's plan."
        )
    else:
        title = "No medicine reminder needed today"
        detail = (
            "Grass pollen stays low. "
            "Follow your own doctor's plan if symptoms start."
        )
    return {
        "key": "medicine",
        "time": _fmt_time(med_dt),
        "endTime": None,
        "title": title,
        "detail": detail,
        "source": ASCIA_SOURCE,
    }


def _ventilation_item(
    h24: list[dict[str, Any]], peak: dict[str, Any]
) -> dict[str, Any]:
    good_blocks = [
        (a, b)
        for a, b in _two_hour_blocks(h24)
        if float(a["index"]) <= 3.0
        and float(b["index"]) <= 3.0
        and float(a["precipMm"]) <= 0.05
        and float(b["precipMm"]) <= 0.05
        and float(a["rhPct"]) <= 80.0
        and float(b["rhPct"]) <= 80.0
    ]
    if good_blocks:
        best = min(good_blocks, key=_block_mean)
        start_dt = _parse_time(best[0]["time"])
        end_dt = start_dt + timedelta(hours=2)
        return {
            "key": "ventilation",
            "time": _fmt_time(start_dt),
            "endTime": _fmt_time(end_dt),
            "title": "Open windows to air the house",
            "detail": (
                f"Lowest outdoor pollen is {_hhmm(start_dt)} to {_hhmm(end_dt)}. "
                "Air the house then, and close up before the peak."
            ),
            "source": MODEL_SOURCE,
        }

    for row in h24:
        if float(row["index"]) <= 4.0 and float(row["precipMm"]) <= 0.05:
            start_dt = _parse_time(row["time"])
            end_dt = start_dt + timedelta(hours=1)
            return {
                "key": "ventilation",
                "time": _fmt_time(start_dt),
                "endTime": _fmt_time(end_dt),
                "title": "Air the house briefly",
                "detail": (
                    f"Outdoor pollen eases at {_hhmm(start_dt)}. "
                    "Air the house for one hour, then close up."
                ),
                "source": MODEL_SOURCE,
            }

    peak_dt = _parse_time(peak["time"])
    return {
        "key": "ventilation",
        "time": _fmt_time(peak_dt),
        "endTime": None,
        "title": "Keep windows closed",
        "detail": (
            "Outdoor pollen stays high. "
            f"Keep windows closed around the peak at {_hhmm(peak_dt)} and use extract fans."
        ),
        "source": MODEL_SOURCE,
    }


def _outdoor_item(
    h24: list[dict[str, Any]], h_next: list[dict[str, Any]], generated_for: str
) -> tuple[dict[str, Any], float]:
    candidates = [
        (a, b)
        for a, b in _two_hour_blocks(h24)
        if _is_daylight(a)
        and _is_daylight(b)
        and str(a["time"])[:10] == generated_for
        and str(b["time"])[:10] == generated_for
    ]
    if not candidates:
        candidates = [
            (a, b)
            for a, b in _two_hour_blocks(h_next)
            if _is_daylight(a) and _is_daylight(b)
        ]
    if not candidates:
        candidates = _two_hour_blocks(h24)

    best = min(candidates, key=_block_mean)
    mean_val = _block_mean(best)
    start_dt = _parse_time(best[0]["time"])
    end_dt = start_dt + timedelta(hours=2)
    level = model.level_label(mean_val)

    if mean_val < 6.0:
        title = "Best outdoor window"
        detail = (
            f"Plan outdoor time for {_hhmm(start_dt)} to {_hhmm(end_dt)}. "
            f"Mean index {mean_val:.1f} ({level})."
        )
    else:
        title = "Move exercise indoors"
        detail = (
            "Daylight pollen stays high. "
            f"The best block is {_hhmm(start_dt)} to {_hhmm(end_dt)} at {mean_val:.1f}. "
            "Train indoors."
        )

    item = {
        "key": "outdoor",
        "time": _fmt_time(start_dt),
        "endTime": _fmt_time(end_dt),
        "title": title,
        "detail": detail,
        "source": MODEL_SOURCE,
    }
    return item, mean_val


def _cleanup_item(
    outdoor_item: dict[str, Any],
    outdoor_mean: float,
    generated_for: str,
    first_dt: datetime,
    last_dt: datetime,
) -> dict[str, Any]:
    if outdoor_mean < 6.0:
        raw_dt = _parse_time(str(outdoor_item["endTime"]))
        title = "Shower and change after outdoor time"
        detail = (
            "Pollen stays on skin, hair and clothes. "
            "Shower and change when you come inside."
        )
    else:
        raw_dt = _parse_time(f"{generated_for}T20:00")
        title = "Shower before bed"
        detail = (
            "Pollen from the day stays on skin and hair. "
            "Shower before bed and change clothes."
        )
    clamped_dt = min(last_dt, max(first_dt, raw_dt))
    return {
        "key": "cleanup",
        "time": _fmt_time(clamped_dt),
        "endTime": None,
        "title": title,
        "detail": detail,
        "source": ASCIA_SOURCE,
    }


def build_plan(hours: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a deterministic 48-hour hay fever action plan from hourly rows."""
    if len(hours) < 2:
        raise ValueError("At least 2 hourly rows are required to build a plan.")

    scanned = hours[:48]
    generated_for = str(scanned[0]["time"])[:10]
    first_dt = _parse_time(scanned[0]["time"])
    last_dt = _parse_time(scanned[-1]["time"])
    h24 = scanned[:24]
    h_next = scanned[24:48]
    peak = max(h24, key=lambda row: float(row["index"]))

    med_item = _medicine_item(peak, first_dt)
    vent_item = _ventilation_item(h24, peak)
    out_item, out_mean = _outdoor_item(h24, h_next, generated_for)
    clean_item = _cleanup_item(out_item, out_mean, generated_for, first_dt, last_dt)

    items = [med_item, vent_item, out_item, clean_item]
    items.sort(key=lambda item: item["time"])

    return {
        "generatedFor": generated_for,
        "hoursScanned": len(scanned),
        "items": items,
        "note": PLAN_NOTE,
    }
