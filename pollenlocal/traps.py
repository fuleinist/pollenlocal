"""Local trap reading store: validation, CSV/JSON import, persistence, nearest lookup."""

from __future__ import annotations

import csv
import io
import json
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pollenlocal.geo import bearing_deg, compass_label, haversine_km
from pollenlocal.model import MAX_TRAP_AGE_DAYS

DEFAULT_TRAPS_PATH = Path("data/traps.json")


class ValidationError(ValueError):
    """Raised when one or more imported trap records fail validation."""


def make_station_id(name: str, lat: float, lon: float) -> str:
    """Build a stable station id from name slug and rounded coordinates."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "station"
    return f"{slug}_{lat:.3f}_{lon:.3f}"


def parse_iso_utc(value: Any, field_name: str = "observedAt") -> datetime:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"Invalid or missing '{field_name}': expected ISO-8601 timestamp.")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError(f"Invalid '{field_name}': {value!r}.") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _require_float(record: dict[str, Any], field: str, lo: float, hi: float | None = None) -> float:
    if field not in record or isinstance(record[field], bool):
        raise ValidationError(f"Missing or invalid '{field}'.")
    try:
        val = float(record[field])
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Invalid '{field}': must be a number.") from exc
    if not math.isfinite(val) or val < lo or (hi is not None and val > hi):
        raise ValidationError(f"Out-of-range '{field}': {val}.")
    return val


def validate_record(record: Any, index: int = 0) -> dict[str, Any]:
    """Validate and normalize one trap reading record."""
    if not isinstance(record, dict):
        raise ValidationError(f"Record {index}: expected a JSON object.")
    name = record.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError(f"Record {index}: missing or invalid 'name'.")
    lat = _require_float(record, "lat", -90.0, 90.0)
    lon = _require_float(record, "lon", -180.0, 180.0)
    count = _require_float(record, "count", 0.0, None)
    obs_dt = parse_iso_utc(record.get("observedAt"), "observedAt")

    clean_opt: dict[str, str] = {}
    for key, default in (("city", ""), ("source", "manual"), ("url", "")):
        raw = record.get(key, default)
        if raw is None:
            raw = default
        if not isinstance(raw, str):
            raise ValidationError(f"Record {index}: '{key}' must be a string.")
        clean_opt[key] = raw.strip()

    clean_name = name.strip()
    return {
        "id": make_station_id(clean_name, lat, lon),
        "name": clean_name,
        "city": clean_opt["city"],
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "count": round(count, 2),
        "observedAt": obs_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": clean_opt["source"],
        "url": clean_opt["url"],
    }


def parse_csv_records(csv_text: str) -> list[dict[str, Any]]:
    """Parse CSV text with header row into raw record dicts for import."""
    reader = csv.DictReader(io.StringIO(csv_text))
    return [dict(row) for row in reader]


class TrapStore:
    """Thread-safe JSON-backed trap reading repository."""

    def __init__(self, path: str | Path = DEFAULT_TRAPS_PATH) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._updated_at: str | None = None
        self._stations: dict[str, dict[str, Any]] = {}
        self._load_if_exists()

    def _load_if_exists(self) -> None:
        if not self._path.exists():
            return
        data = json.loads(self._path.read_text(encoding="utf-8"))
        self._updated_at = data.get("updatedAt")
        for item in data.get("stations", []):
            if isinstance(item, dict) and "id" in item:
                self._stations[str(item["id"])] = item

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = self._snapshot_unlocked()
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def _snapshot_unlocked(self) -> dict[str, Any]:
        stations = sorted(self._stations.values(), key=lambda s: s["id"])
        return {
            "updatedAt": self._updated_at,
            "count": len(stations),
            "stations": stations,
        }

    def list_traps(self) -> dict[str, Any]:
        """Return the full API payload for GET /api/traps."""
        with self._lock:
            return self._snapshot_unlocked()

    def count(self) -> int:
        """Return total number of stored stations."""
        with self._lock:
            return len(self._stations)

    def import_records(
        self, records: Any, now: datetime | None = None
    ) -> dict[str, int]:
        """Validate every record atomically, then merge on id and persist."""
        if not isinstance(records, list) or len(records) == 0:
            raise ValidationError("Missing or empty 'records' list.")
        validated = [validate_record(rec, idx) for idx, rec in enumerate(records)]
        now_dt = datetime.now(timezone.utc) if now is None else now.astimezone(timezone.utc)
        with self._lock:
            for item in validated:
                self._stations[item["id"]] = item
            self._updated_at = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            self._save()
            total = len(self._stations)
        return {"imported": len(validated), "total": total}

    def nearest(
        self, lat: float, lon: float, now: datetime | None = None
    ) -> dict[str, Any] | None:
        """Find nearest trap station, preferring fresh readings (<= 7 days)."""
        now_dt = datetime.now(timezone.utc) if now is None else now.astimezone(timezone.utc)
        with self._lock:
            stations = list(self._stations.values())
        if not stations:
            return None

        candidates: list[tuple[bool, float, dict[str, Any]]] = []
        for st in stations:
            dist = haversine_km(lat, lon, float(st["lat"]), float(st["lon"]))
            brg = bearing_deg(lat, lon, float(st["lat"]), float(st["lon"]))
            obs_dt = parse_iso_utc(st["observedAt"])
            age_days = (now_dt - obs_dt).total_seconds() / 86400.0
            if -0.01 <= age_days < 0.0:
                age_days = 0.0
            is_stale = age_days < 0.0 or age_days > MAX_TRAP_AGE_DAYS
            enriched = {
                **st,
                "distanceKm": round(dist, 2),
                "bearingDeg": round(brg, 1),
                "direction": compass_label(brg),
                "ageDays": round(age_days, 2),
            }
            candidates.append((is_stale, dist, enriched))

        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][2]
