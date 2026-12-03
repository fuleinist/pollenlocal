<img src="docs/logo.png" alt="pollenlocal logo" width="180" />

# pollenlocal

One grass pollen number for your suburb, with the uncertainty shown next to it.

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![no dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![tests](https://img.shields.io/badge/tests-54%20passing-brightgreen)
![licence](https://img.shields.io/badge/licence-MIT-lightgrey)

![pollenlocal desktop view](docs/screenshots/hero-desktop.png)

## Why this exists

Australia has 25 pollen traps for a continent. The official product is a regional colour.
A suburb between two traps gets a green dot on a day that makes people ill. Search data
shows the demand has moved to a suburb question: "pollen count today near me", "pollen
count point cook", "pollen count ballarat". A regional average cannot answer that.

pollenlocal answers one question for one point. How bad is grass pollen here, now and for
the next seven days, and how sure are we?

## Features

- **Local index from 0 to 10** for any Australian suburb, with a confidence band and a text
  level.
- **Honest uncertainty.** Distance to the nearest trap, trap age and missing inputs widen
  the band. An uncalibrated estimate says so.
- **Trap anchoring.** Import real trap counts and the model blends them by distance, with a
  12 km decorrelation length.
- **48-hour hourly curve and a seven-day outlook.** Every chart has a text table fallback.
- **48-hour hay fever action plan.** Four timed, explainable actions for medicine,
  ventilation, outdoor time, and cleanup.
- **48-hour washing-line drying windows.** Up to three non-overlapping 3-hour dry blocks
  scored by drying power and wind-driven pollen deposition.
- **Driver breakdown.** Temperature, humidity, wind, mixing layer and rain, as weights that
  sum to 1.0.
- **Provenance card.** Each input names its source, its fetch time and its staleness.

## Quick start

```bash
py -3 run.py --port 8765
```

Open <http://127.0.0.1:8765>. Type an Australian suburb, then press **Check suburb**.

Run the tests:

```bash
py -3 -m unittest discover -s tests -v
```

Import trap counts:

```bash
curl -X POST http://127.0.0.1:8765/api/traps/import \
  -H "Content-Type: application/json" \
  -d '{"records":[{"name":"Melbourne","lat":-37.81,"lon":144.96,"count":64,"observedAt":"2026-11-30"}]}'
```

## Screenshots

Desktop, 1440 px:

![desktop](docs/screenshots/hero-desktop.png)

Mobile, 390 px:

<img src="docs/screenshots/hero-mobile.png" alt="pollenlocal mobile view" width="320" />

## Data sources

| Input | Source | Key |
|---|---|---|
| Hourly weather | [Open-Meteo forecast API](https://open-meteo.com/) | none |
| Suburb geocoding | [Open-Meteo geocoding API](https://open-meteo.com/en/docs/geocoding-api) | none |
| Grass cover | [OpenStreetMap Overpass API](https://overpass-api.de/) | none |
| Trap counts | Your own import, in AusPollen grains per cubic metre | none |

The trap store ships empty. No station readings are bundled with this repository. The
import endpoint accepts a JSON batch, and the model uses the nearest reading that is less
than seven days old.

## How it works

The model is four short steps, all in `pollenlocal/model.py`:

1. **Emission potential.** Warm, dry, breezy air lifts grass pollen. Rain washes it out.
2. **Mixing factor.** A shallow boundary layer concentrates grains near the ground.
3. **Grass weight.** Nearby grass area raises the local source strength.
4. **Trap anchor.** A nearby reading pulls the estimate toward the measured count.

Calibration with full grass cover:

| Case | Temperature | Humidity | Wind | Mixing layer | Index |
|---|---|---|---|---|---|
| Warm dry breeze | 28 C | 35 % | 18 km/h | 900 m | 7.7 |
| Cool humid night | 13 C | 85 % | 5 km/h | 300 m | 1.7 |
| Hot windy afternoon | 34 C | 20 % | 30 km/h | 2000 m | 5.8 |
| Warm dry, grass unknown | 28 C | 35 % | 18 km/h | 900 m | 4.6 |

The interface is a Tier B dashboard. It uses plain HTML, CSS and one ES module. There is no
build step, no framework and no CDN. The browser draws its charts as inline SVG.

## Limits

- The index is a model estimate, not a measurement.
- Trap counts are sparse and must be imported. This repository ships none.
- Grass cover depends on OSM availability. This host could not reach Overpass, so the
  screenshots show the honest unavailable state.
- The model is not validated against a held-out trap yet.
- This tool gives no medical advice. Follow your own doctor's plan.

## Licence

MIT. See [LICENSE](LICENSE).