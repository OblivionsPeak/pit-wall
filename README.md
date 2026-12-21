# Pit Wall

## Endurance planner (web page)

**https://oblivionspeak.github.io/pit-wall/**

Shared stint planning for the OpMo Endurance Team, for races up to 48 hours. Sign in with the team password.

1. **New race**.
2. Enter the start, hours, lap time, fuel per lap, tank and pit stop time. The stints appear as you type.
3. Add drivers, then drag across the hours each one can't drive.
4. Pick a driver for any stint to change it. That stint stays locked when the rest changes.
5. During the race, use **Re-plan the rest** if things go off plan.

### Live car

1. Each driver downloads **[OpMoPitWall.exe](https://github.com/OblivionsPeak/pit-wall/releases/latest)** and signs in with the team password. Windows may warn because it isn't signed: *More info > Run anyway*.
2. Before driving, pick the race and press **Start**. It only sends while you are in the car, and the next driver's app takes over by itself. It updates itself when it opens, never while it is sending.
3. Everyone else opens the race on the website and chooses **Live**.

**SimHub:** on any PC with Start pressed, driving or not, the team car's numbers are in SimHub as `External.OpMoPitWall.*` (fuel, laps of fuel, box lap, stint, next driver and more, from driver app 0.3.0). For a ready-made overlay, double-click [OpMo Pit Wall.simhubdash](https://github.com/OblivionsPeak/pit-wall/releases/latest). `simhub/make_overlay.py` builds it.

**Try a demo race** shows how it works without iRacing. Build it with `helper\build.bat`.

Changes save by themselves and everyone sees them. Times show in each person's own time zone.

Tests: `node --test tests/web/*.test.mjs`, and `tests/web/ui_check.py` for the page in Chrome (needs Playwright for Python). Database setup: `firebase/SETUP.md`.

## Local live app

**Race command center for iRacing endurance teams.** One screen that fuses live
telemetry, fuel strategy, driver rotation, and Tempest wet-weather planning —
with **plan-vs-actual** tracking and actionable pit calls.

Runs locally on the driver/host PC at **http://localhost:4780**. Because it binds
to your LAN, the engineer and anyone else on the same network can open that
address on a laptop or tablet to watch the pit wall live.

> Live telemetry needs iRacing running (the pyirsdk connection). With the sim
> closed, Pit Wall runs a **demo race** — laps tick, fuel burns, a rain band
> rolls through — so the whole board is exercisable without the sim.

## What it shows

- **Live** — speed, gear, position, lap, throttle/brake/RPM.
- **Fuel** — tank level, laps of fuel remaining, and **burn vs. plan** (are you
  over/under the planned L/lap?).
- **Pit window** — laps until the next stop (the sooner of fuel or the stint
  plan), current stint + driver, pace vs. target lap time.
- **Weather / tires** — live track wetness, the tire you *should* be on vs. the
  tire you're on, and the next crossover from the weather plan.
- **Stint plan** — the full fuel/rotation table, with the active stint highlighted.
- **Alerts** — ranked calls: `PIT THIS LAP — fuel`, `Switch to WET`, `Overburning
  +3.2L vs plan`, upcoming crossovers.

## Reused, proven pieces

- **Weather** — the Tempest Strategist engine (`strategy.py`, verbatim). Its
  wetness sim, tire windows, and wet fuel math drive the weather panel.
- **Stints** — a standalone port of the Endurance Planner fuel/rotation math.
- **Grip Lab** — load a `gripset.json` in Setup to replace the [GUESS] weather
  crossover + wet penalty with **measured** numbers.

## Run

```bat
run.bat
```

First launch builds `venv/` (Python 3.12) and installs deps, then serves on
:4780. Or grab **[PitWall.exe](https://github.com/OblivionsPeak/pit-wall/releases/tag/v1.0.0)**
— no Python needed; it opens the board automatically. (Unsigned: SmartScreen may
warn — *More info → Run anyway*.)

Open Setup to enter race length, pace, fuel, and tank, and to load a Grip Lab
gripset.

## Tests

```bash
python -m pytest tests -q
```

Covers the stint math (exact values), the plan-vs-actual reconciliation (fuel
delta, laps-of-fuel, tire mismatch, pit-now alerts), gripset overrides, and the
demo race.

## Scope / honesty

This is **v1**. The live telemetry path is built against the iRacing SDK but,
like any telemetry tool, its real acceptance test is a live race — the demo mode
lets you drive the whole UI, but numbers from your car during an actual stint are
what will shake out the last edge cases. Weather crossover defaults are [GUESS]
until you feed a Grip Lab gripset. Multi-car/opponent strategy is out of scope
for v1 — this is your car's pit wall.

MIT.
