# pollenlocal — SPEC

A suburb-level grass pollen nowcast for Australia. It turns live weather into one local
risk number with a confidence band, and it calibrates against trap counts when a reading
exists.

## 1. Problem

Australia has 25 pollen traps for a continent. The official product is a regional colour.
A suburb between traps gets a green dot on a day that makes people ill. Users ask for a
count "today near me", by suburb name.

pollenlocal answers one question for one point: how bad is grass pollen here, now and for
the next seven days, and how sure are we?

## 2. Scope of this build

Ship a working local web app. One Python process serves an HTTP API and a static UI.

In scope:

- Point input by suburb name, with live geocoding.
- Local index 0-10 with a confidence band and a text level.
- Hourly curve for 48 hours and a seven-day outlook.
- Driver breakdown so the number is explainable.
- Trap reading store with CSV/JSON import, and nearest-trap anchoring when a reading exists.
- Honest data-provenance line: source, freshness, and which inputs were unavailable.

Out of scope:

- User accounts, email digests, push notifications.
- Any medical advice. The tool describes environmental exposure only.
- Any claim of measurement accuracy. The index is a model estimate.

## 3. UI tier

- `uiTier`: **B** (interactive dashboard)
- `heroObject`: the local index dial with its confidence band
- `primaryDecision`: go outside and when, or stay in and when

Why not Tier A: a 3D scene adds no spatial meaning to a single scalar risk at one point.
The honest spatial view is a distance-and-bearing diagram of nearby traps, which is 2D
geometry, not decoration. Tier A was rejected deliberately, not by timeout.

- `lane`: **P** (Python stdlib + static HTML/CSS/ES modules). No runtime CDN. No bundler.
- No Three.js, no Leaflet, no tile layer. Tiles need a CDN, so the app draws its own SVG
  trap geometry.

## 4. Data sources and provenance

Each response field states where it came from.

| Input | Source | Behaviour when unavailable |
|---|---|---|
| Weather | Open-Meteo forecast API, keyless | Hard failure. The estimate cannot run. Return HTTP 503 with a plain reason. |
| Geocoding | Open-Meteo geocoding API, keyless, `countryCode=AU` | Return an empty result list with `source: "unavailable"`. The user can still enter latitude and longitude by hand. |
| Trap readings | Local store `data/traps.json`, filled by the importer | `nearestTrap: null`, `anchored: false`, wider band. Never invent a count. |
| Grass cover | OSM Overpass API, keyless | `grassSource: "unavailable"`, `grassFactor: null`, neutral weight 0.6, band widened. Never invent an area. |

Verified reachable from the build host on 2026-11-30:

- `api.open-meteo.com` — HTTP 200, 48 hourly rows.
- `geocoding-api.open-meteo.com` — HTTP 200 for `Point Cook`.
- `overpass-api.de` and `overpass.kumi.systems` — timeout. Treat as unavailable by default.
- `auspollen.org.au` — DNS does not resolve. Do not call it at runtime.

Runtime calls to Open-Meteo must have a 10 second timeout and a 15 minute on-disk cache in
SQLite. A failed refresh may serve a stale cached row, and must say so with `stale: true`
and the cache age.

## 5. The model

All maths in `pollenlocal/model.py`. Pure functions. No I/O. Deterministic.

### 5.1 Hourly inputs

`T` temperature °C, `RH` relative humidity %, `P` precipitation mm for the hour,
`W` wind speed km/h, `BLH` boundary layer height m.

### 5.2 Emission potential `E` (0-100)

```
tempTerm = clamp((T - 10) / 20, 0, 1)
dryTerm  = clamp((70 - RH) / 45, 0, 1)
windTerm = clamp(W / 25, 0, 1)
rainTerm = 1.0 if P <= 0 else max(0.0, 1.0 - P / 5.0)
E = 100 * tempTerm * (0.55 + 0.45 * dryTerm) * (0.5 + 0.5 * windTerm) * rainTerm
```

### 5.3 Mixing factor `M` (0.35-2.0)

```
M = clamp(600.0 / max(BLH, 150.0), 0.35, 2.0)
```

A shallow boundary layer concentrates the grains. A deep one disperses them.

### 5.4 Concentration proxy and index

```
grassWeight = grassFactor if grassFactor is not None else 0.6
conc  = E * M * grassWeight
modelIndex = clamp(10.0 * conc / 60.0, 0.0, 10.0)
```

`60.0` is one tuning constant, `REF_CONC`. It is set so a warm, dry, breezy hour with full
grass cover reads about 7.8. Document it as an assumption, not a measurement.

Calibration check, all with `grassWeight = 1.0`:

| Case | T | RH | W | BLH | Index |
|---|---|---|---|---|---|
| Warm dry breeze | 28 | 35 | 18 | 900 | 7.8 |
| Cool humid night | 13 | 85 | 5 | 300 | 1.7 |
| Hot windy afternoon | 34 | 20 | 30 | 2000 | 5.9 |
| Warm dry, grass unknown | 28 | 35 | 18 | 900 | 4.7 |

### 5.5 Trap anchoring

Published AusPollen grass categories, in grains per cubic metre: low `<20`, moderate
`20-49`, high `50-99`, very high `>=100`. Map a count to the same 0-10 scale:

```
count < 20   : 3.9 * count / 20
20 <= c < 50 : 3.9 + 3.0 * (c - 20) / 30
50 <= c < 100: 6.9 + 2.0 * (c - 50) / 50
c >= 100     : min(10.0, 8.9 + 1.1 * (c - 100) / 100)
```

Anchor weight by distance, with a decorrelation length `L = 12 km`:

```
w = exp(-distanceKm / 12.0)
index = w * trapIndex + (1 - w) * modelIndex
```

No reading, or a reading older than 7 days, means `w = 0` and `anchored = false`.

### 5.6 Confidence half-width

Start at `1.2`. Add:

- `+1.0` when there is no trap reading
- `+0.8` when grass cover is unavailable
- `+0.3` for each whole day of trap age beyond 1, capped at `+1.2`
- `-0.5` when a reading exists within 3 km and is less than 1 day old

Clamp the result to `0.6 .. 3.5`. The band is `[index - hw, index + hw]`, clamped to `0..10`.

### 5.7 Level labels

Text labels are always rendered next to the colour.

```
0.0 - 2.9 low
3.0 - 5.9 moderate
6.0 - 7.9 high
8.0 - 10.0 very high
```

### 5.8 Action plan

All rules live in `pollenlocal/plan.py`. Pure functions. No I/O. Deterministic.
`build_plan(hours)` scans up to 48 hourly rows (`hours[:48]`) and raises `ValueError` when
fewer than 2 rows exist. Let `H24 = hours[:24]` and `peak` be the highest-index row in
`H24` (first on a tie).

1. **medicine** (`source: "ASCIA hay fever guidance"`, `endTime: null`):
   Scheduled at `peak - 2 hours`, clamped to `hours[0]`. When `peak >= 3.0`, remind the
   user to take hay fever medicine before the peak. Below `3.0`, report no reminder needed.
2. **ventilation** (`source: "pollenlocal model"`):
   Find the lowest-mean two-hour block `(i, i+1)` in `H24` where both rows have
   `index <= 3.0`, `precipMm <= 0.05`, and `rhPct <= 80` (`endTime: +2h`). If none exists,
   pick the first hour in `H24` with `index <= 4.0` and `precipMm <= 0.05` (`endTime: +1h`).
   Otherwise keep windows closed at `peak` (`endTime: null`).
3. **outdoor** (`source: "pollenlocal model"`, `endTime: +2h`):
   Find the lowest-mean two-hour block where both rows are daylight (`07:00 <= hour < 19:00`).
   Prefer blocks on `hours[0][:10]`, then daylight blocks in `hours[24:48]`, then all
   two-hour blocks in `H24` (tie-break earliest). Mean `< 6.0` gives the best outdoor
   window; mean `>= 6.0` recommends moving exercise indoors.
4. **cleanup** (`source: "ASCIA hay fever guidance"`, `endTime: null`):
   When outdoor mean `< 6.0`, schedule shower and change at outdoor `endTime`. Otherwise
   schedule shower before bed at `generatedFor + "T20:00"`. Clamp the time inside the
   scanned window.

Return `generatedFor`, `hoursScanned`, the four `items` sorted by `time` ascending
(stable), and the disclaimer `note`.

### 5.9 Drying windows

All maths in `pollenlocal/drying.py`. Pure functions. No I/O. Deterministic.

Constants:

```
DRY_PRECIP_MM = 0.05
WINDOW_HOURS = 3
MAX_WINDOWS = 3
GOOD_SCORE = 55
FAIR_SCORE = 30
DEPOSITION_WEIGHT = 0.70
```

Hourly terms:

```
temp_term = clamp((temp_c - 5.0) / 25.0, 0, 1)
rh_term   = clamp((100.0 - rh_pct) / 70.0, 0, 1)
wind_term = clamp(wind_kmh / 30.0, 0, 1)

dry_power(temp_c, rh_pct, wind_kmh) = clamp(0.40 * temp_term + 0.30 * rh_term + 0.30 * wind_term, 0, 1)
impaction_factor(wind_kmh)          = 0.60 + 0.40 * wind_term
deposition(pollen_index, wind_kmh)  = clamp((clamp(pollen_index, 0, 10) / 10.0) * impaction_factor(wind_kmh), 0, 1)

hour_score(temp_c, rh_pct, wind_kmh, precip_mm, pollen_index):
  0.0 if precip_mm > DRY_PRECIP_MM
  else 100.0 * dry_power(...) * (1.0 - DEPOSITION_WEIGHT * deposition(...))
```

Verdicts: `score >= 55` -> `"good"`, `score >= 30` -> `"fair"`, else `"poor"`.

`build_windows(hours)` scans at most `hours[:48]`. If fewer than `WINDOW_HOURS` rows are
provided, it returns `{"windows": [], "hoursChecked": len(hours), "note": NOTE}` without
raising. For every consecutive 3-hour block with all hours having `precipMm <= DRY_PRECIP_MM`,
the block score is the mean of its `hour_score` values rounded to the nearest integer and
clamped to `[0, 100]`. Surviving blocks are sorted by `score` descending then `start` time
ascending, and up to `MAX_WINDOWS` non-overlapping blocks (sharing no hour index) are
selected greedily. Each window returns `start`, `end`, `hours`, `score`, `verdict`, `rainMm`,
`pollenIndex`, and `reason`.

## 6. HTTP API

All responses are JSON with `Cache-Control: no-store` except static assets.

### `GET /api/health`

```json
{"ok": true, "version": "0.1.0",
 "sources": {"weather": "live", "geocode": "live", "grass": "unavailable", "traps": 0}}
```

### `GET /api/geocode?q=<name>`

```json
{"query": "Point Cook", "source": "open-meteo",
 "results": [{"name": "Point Cook", "state": "Victoria", "lat": -37.91482, "lon": 144.75089}]}
```

Maximum 5 results. Empty list on any upstream failure, with `source: "unavailable"`.

### `GET /api/estimate?lat=<f>&lon=<f>&label=<text>`

The main payload.

```json
{
  "label": "Point Cook",
  "lat": -37.91482, "lon": 144.75089,
  "generatedAt": "2026-11-30T06:30:00Z",
  "index": 6.4,
  "band": [5.1, 7.7],
  "level": "high",
  "anchored": false,
  "confidence": "wide",
  "reason": "Warm, dry and breezy with a shallow mixing layer.",
  "drivers": [
    {"key": "temperature", "label": "Warm air", "weight": 0.34, "value": 28.1, "unit": "C"},
    {"key": "humidity", "label": "Dry air", "weight": 0.29, "value": 38.0, "unit": "%"},
    {"key": "wind", "label": "Breeze", "weight": 0.21, "value": 18.4, "unit": "km/h"},
    {"key": "mixing", "label": "Shallow mixing layer", "weight": 0.16, "value": 520.0, "unit": "m"}
  ],
  "nearestTrap": null,
  "grass": {"source": "unavailable", "factor": null, "weight": 0.6},
  "hours": [{"time": "2026-11-30T00:00", "index": 5.2, "level": "moderate"}],
  "days": [{"date": "2026-11-30", "max": 6.4, "mean": 4.8, "level": "high"}],
  "plan": {
    "generatedFor": "2026-11-30",
    "hoursScanned": 48,
    "items": [
      {
        "key": "medicine",
        "time": "2026-11-30T07:00",
        "endTime": null,
        "title": "Take your hay fever medicine",
        "detail": "Take your medicine about 2 hours before the peak at 09:00. Follow your own doctor's plan.",
        "source": "ASCIA hay fever guidance"
      }
    ],
    "note": "This plan is an environmental estimate, not medical advice. Follow your own doctor's plan."
  },
  "sources": [
    {"name": "Open-Meteo forecast", "url": "https://open-meteo.com/", "fetchedAt": "...", "stale": false},
    {"name": "AusPollen trap store", "url": "local", "fetchedAt": null, "stale": true}
  ]
}
```

Rules:

- `hours` has 48 entries, in local time, starting at the current hour.
- `days` has 7 entries starting today.
- `plan` contains `generatedFor`, `hoursScanned`, four timed `items` (`medicine`,
  `ventilation`, `outdoor`, `cleanup`) sorted by `time` ascending, and a medical-disclaimer
  `note`.
- `drivers` has 2 to 4 entries, sorted by weight, weights sum to 1.0 over the listed set.
- `reason` is one sentence, at most 20 words, STE100.
- `level` and `confidence` are always text. `confidence` is `narrow`, `moderate` or `wide`.

Bad input returns HTTP 400 with `{"error": "..."}`. Upstream weather failure returns 503.

### `GET /api/traps`

```json
{"updatedAt": null, "count": 0, "stations": []}
```

Each station: `{"id","name","city","lat","lon","count","observedAt","source","url"}`.

### `POST /api/traps/import`

Body: `{"records": [{"name","lat","lon","count","observedAt","city","source","url"}]}`

Validate every record. Reject the whole batch with HTTP 400 and a message naming the bad
field when any record is invalid. Merge on `id` (slug of name plus rounded coordinates).
Return `{"imported": n, "total": m}`.

## 7. UI requirements

Follow the GUI v2 rules in the repo-builder skill.

- Dark first. Bento grid. One hero card, four supporting cards.
- Mobile first at 390 px. No horizontal overflow at 390 px.
- One primary action above the fold: a suburb search box with a search button.
- Every colour-coded state also carries a text label.
- Every chart has a text or table fallback. The hourly curve has a `<details>` table.
- Reduced motion is respected. No animation is required to read the page.
- Sound is off and absent. No autoplay.

Cards:

1. **Hero — Local index.** Big number, band, level chip, confidence word, one-sentence
   reason, the search box. Primary action lives here.
2. **Next 48 hours.** Inline SVG curve of `hours`, with a `<details>` data table.
3. **Seven days.** Small bar row of `days` maxima with text labels.
4. **What is driving it.** Driver list with weights as a stacked bar plus a plain list.
5. **Where the data came from.** Trap store size, nearest trap and distance, grass source,
   Open-Meteo fetch time, staleness notices.

Plus a small "Today's action" card: one suggested action derived from the index, a
`Mark done` button, XP and streak kept in `localStorage`, and an always-visible `Skip`.
XP and streak count only real logged actions.

Empty and failure states are first class:

- No trap reading: hero shows `uncalibrated` chip, band is visibly wide.
- Grass unavailable: the drivers card says so in text.
- Weather failure: the hero shows the error and a retry button, not a fake number.

## 8. Files

```
run.py
pollenlocal/__init__.py
pollenlocal/server.py      # stdlib ThreadingHTTPServer, routing, JSON, static
pollenlocal/model.py       # pure functions: emission, mixing, index, band, level, drivers
pollenlocal/weather.py     # Open-Meteo client, 10 s timeout, SQLite cache
pollenlocal/geocode.py     # Open-Meteo geocoding client
pollenlocal/grass.py       # Overpass attempt, 8 s timeout, honest fallback
pollenlocal/traps.py       # store load/save, nearest lookup, import validation
pollenlocal/store.py       # SQLite schema and helpers
static/index.html
static/app.js
static/styles.css
data/traps.json
tests/test_geo.py
tests/test_model.py
tests/test_traps.py
tests/test_api.py
docs/screenshots/
README.md
LICENSE
.gitignore
```

Python 3.11 or newer. Standard library only. No `requirements.txt` installs. `numpy` is not
allowed. Round output to 2 decimals.

## 9. Acceptance criteria

1. `py -3 -m unittest discover -s tests -v` passes, at least 30 assertions.
2. The server starts with `py -3 run.py --port 8765` and returns 200 for `/`, `/api/health`.
3. `/api/estimate` for `lat=-37.91482&lon=144.75089` returns a full payload with 48 hours and
   7 days, and its `sources` name every input.
4. `/api/estimate?lat=abc` returns 400. Out-of-range coordinates return 400.
5. With an empty trap store, `anchored` is false and the band is at least 2.0 wide.
6. After importing one record 2 km away, `anchored` is true and the band narrows.
7. Level labels match the thresholds in 5.7 for boundary values 0, 2.95, 3, 5.95, 6, 7.95, 8, 10.
8. `grainToIndex` matches the category table at 0, 19.9, 20, 49.9, 50, 99.9, 100, 150.
9. No network call happens in any unit test. Upstream clients are injected or monkeypatched.
10. The visual gate passes with no hard failures at Tier B.
11. README has the required sections and real screenshots.
12. `git status --porcelain` is clean after the final commit.

## 10. Limits to state in the README

- The index is a model estimate, not a measurement.
- Trap counts are sparse and must be imported. No station data ships with this repo.
- Grass cover depends on OSM availability and is often unavailable offline.
- The model is not validated against a held-out trap yet.
- No medical advice. Follow your own doctor's plan.