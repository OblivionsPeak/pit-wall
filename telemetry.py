"""Telemetry for Pit Wall.

Two modes, one interface:
  - live: read deep channels from iRacing via pyirsdk (lazy import).
  - demo: a synthesized race that advances in real time so the whole pit wall
    is exercisable without the sim. The demo deliberately runs a small fuel
    overburn and a mid-race rain band so the plan-vs-actual panels have
    something to show.

get_frame() always returns a unified frame dict (see _blank_frame for keys).
"""

from __future__ import annotations

import json
import math
import os
import threading
import time

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# irsdk_TrackWetness enum -> (label, approx 0..1). Mirrors tempest-strategist.
TRACK_WETNESS_ENUM = {
    0: ("unknown", 0.0), 1: ("dry", 0.0), 2: ("mostly_dry", 0.10),
    3: ("very_lightly_wet", 0.25), 4: ("lightly_wet", 0.40),
    5: ("moderately_wet", 0.55), 6: ("very_wet", 0.75), 7: ("extremely_wet", 0.95),
}


def _f(v, nd=3):
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _blank_frame() -> dict:
    return {
        "connected": False, "demo": True, "driver": "Demo Driver",
        "session_time_s": 0.0, "session_time_remain_s": 0.0,
        "lap": 0, "lap_dist_pct": 0.0,
        "last_lap_s": None, "best_lap_s": None, "current_lap_s": 0.0,
        "speed_kph": 0.0, "gear": 0, "rpm": 0.0, "throttle": 0.0, "brake": 0.0,
        "fuel_l": 0.0, "fuel_pct": 0.0, "fuel_use_per_hour": None,
        "position": None, "on_pit_road": False,
        "tire_temps_c": {"lf": None, "rf": None, "lr": None, "rr": None},
        "track_wetness_enum": 1, "track_wetness_01": 0.0, "precipitation": 0.0,
        "player_tire_compound": "slick",
    }


def _wetness_from_forecast(t_min: float) -> tuple[int, float, float]:
    """Rough live wetness for the demo: dry, a rain band 35-70 min, then drying."""
    if t_min < 35:
        w = 0.0
    elif t_min < 55:
        w = min(0.9, (t_min - 35) / 20.0 * 0.9)      # ramp up
    elif t_min < 70:
        w = 0.9
    else:
        w = max(0.0, 0.9 - (t_min - 70) / 40.0 * 0.9)  # dry out
    precip = 0.7 if 38 <= t_min < 62 else 0.0
    # map w -> nearest enum
    enum = 1
    for e, (_lbl, ev) in TRACK_WETNESS_ENUM.items():
        if e >= 1 and ev <= w + 1e-9:
            enum = e
    return enum, round(w, 3), precip


class DemoRace:
    """Deterministic-ish synthesized race, advanced by wall-clock elapsed time."""

    def __init__(self, config: dict):
        self.cfg = config
        self.start = time.time()

    def frame_at(self, elapsed_s: float) -> dict:
        cfg = self.cfg
        lap_s = float(cfg.get("lap_time_s", 105.0))
        fpl = float(cfg.get("fuel_per_lap_l", 2.8))
        tank = float(cfg.get("tank_l", 100.0))
        race_s = float(cfg.get("race_minutes", 120.0)) * 60.0
        t_min = elapsed_s / 60.0

        enum, w01, precip = _wetness_from_forecast(t_min)
        # wet laps are slower; overburn ~4% to make the fuel delta panel move
        eff_lap_s = lap_s * (1.0 + 0.28 * w01)
        burn = fpl * 1.04 * (1.0 - 0.08 * w01)

        # lap progression with a fixed pit every time the tank would run dry
        laps_per_tank = max(1, int((tank - fpl * 2) / burn))
        lap_f = elapsed_s / eff_lap_s
        lap = int(lap_f)
        frac = lap_f - lap
        stops = lap // laps_per_tank
        # each stop costs ~pit_loss; fold into fuel resets
        fuel_used_this_tank = (lap % laps_per_tank + frac) * burn
        fuel_l = max(0.5, tank - fuel_used_this_tank)
        on_pit = frac > 0.97 and (lap + 1) % laps_per_tank == 0

        f = _blank_frame()
        f.update({
            "connected": False, "demo": True,
            "session_time_s": round(elapsed_s, 1),
            "session_time_remain_s": round(max(0.0, race_s - elapsed_s), 1),
            "lap": lap, "lap_dist_pct": round(frac, 3),
            "last_lap_s": round(eff_lap_s, 2) if lap > 0 else None,
            "best_lap_s": round(lap_s * 1.002, 2) if lap > 0 else None,
            "current_lap_s": round(frac * eff_lap_s, 2),
            "speed_kph": round(200 + 60 * math.sin(frac * math.tau), 1),
            "gear": 1 + int(5 * frac) % 6,
            "rpm": round(6500 + 1500 * abs(math.sin(frac * math.tau)), 0),
            "throttle": round(max(0.0, math.sin(frac * math.tau)), 2),
            "brake": round(max(0.0, -math.sin(frac * math.tau)) * 0.6, 2),
            "fuel_l": round(fuel_l, 2), "fuel_pct": round(fuel_l / tank, 3),
            "fuel_use_per_hour": round(burn * 3600 / eff_lap_s, 2),
            "position": 3, "on_pit_road": on_pit,
            "tire_temps_c": {
                "lf": round(78 + 10 * w01 * -1 + 6 * frac, 1),
                "rf": round(82 + 6 * frac, 1),
                "lr": round(76 + 5 * frac, 1),
                "rr": round(80 + 5 * frac, 1),
            },
            "track_wetness_enum": enum, "track_wetness_01": w01, "precipitation": precip,
            "player_tire_compound": "wet" if w01 >= 0.4 else "slick",
        })
        return f


class TelemetrySource:
    def __init__(self, config_provider):
        self._config_provider = config_provider
        self._ir = None
        self._irsdk = None
        self._import_failed = False
        self._last_attempt = 0.0
        self._lock = threading.Lock()
        self._demo = None

    def _ensure_connected(self) -> bool:
        if self._import_failed:
            return False
        if self._irsdk is None:
            try:
                import irsdk
                self._irsdk = irsdk
            except ImportError:
                self._import_failed = True
                return False
        if self._ir is None:
            self._ir = self._irsdk.IRSDK()
        if self._ir.is_initialized and self._ir.is_connected:
            return True
        now = time.time()
        if now - self._last_attempt < 5.0:
            return False
        self._last_attempt = now
        try:
            if self._ir.is_initialized:
                self._ir.shutdown()
            return bool(self._ir.startup()) and self._ir.is_connected
        except Exception:
            return False

    def _read_live(self) -> dict | None:
        ir = self._ir
        try:
            ir.freeze_var_buffer_latest()
            enum = int(ir["TrackWetness"] or 1)
            _lbl, w01 = TRACK_WETNESS_ENUM.get(enum, ("unknown", 0.0))
            speed = _f(ir["Speed"]) or 0.0  # m/s
            f = _blank_frame()
            f.update({
                "connected": True, "demo": False,
                "driver": ir["DriverInfo"]["Drivers"][ir["DriverInfo"]["DriverCarIdx"]]["UserName"]
                if _safe(ir, "DriverInfo") else "Driver",
                "session_time_s": _f(ir["SessionTime"]) or 0.0,
                "session_time_remain_s": _f(ir["SessionTimeRemain"]) or 0.0,
                "lap": int(ir["Lap"] or 0), "lap_dist_pct": _f(ir["LapDistPct"]) or 0.0,
                "last_lap_s": _f(ir["LapLastLapTime"]), "best_lap_s": _f(ir["LapBestLapTime"]),
                "current_lap_s": _f(ir["LapCurrentLapTime"]) or 0.0,
                "speed_kph": round(speed * 3.6, 1), "gear": int(ir["Gear"] or 0),
                "rpm": _f(ir["RPM"], 0) or 0.0, "throttle": _f(ir["Throttle"]) or 0.0,
                "brake": _f(ir["Brake"]) or 0.0,
                "fuel_l": _f(ir["FuelLevel"]) or 0.0, "fuel_pct": _f(ir["FuelLevelPct"]) or 0.0,
                "fuel_use_per_hour": _f(ir["FuelUsePerHour"]),
                "position": int(ir["PlayerCarPosition"] or 0) or None,
                "on_pit_road": bool(ir["OnPitRoad"]),
                "tire_temps_c": {
                    "lf": _f(ir["LFtempCM"]), "rf": _f(ir["RFtempCM"]),
                    "lr": _f(ir["LRtempCM"]), "rr": _f(ir["RRtempCM"]),
                },
                "track_wetness_enum": enum, "track_wetness_01": w01,
                "precipitation": _f(ir["Precipitation"]) or 0.0,
                "player_tire_compound": "wet" if (w01 or 0) >= 0.4 else "slick",
            })
            return f
        except Exception:
            return None
        finally:
            try:
                ir.unfreeze_var_buffer_latest()
            except Exception:
                pass

    def get_frame(self) -> dict:
        with self._lock:
            if self._ensure_connected():
                live = self._read_live()
                if live is not None:
                    return live
            cfg = self._config_provider()
            if self._demo is None:
                self._demo = DemoRace(cfg)
            else:
                self._demo.cfg = cfg
            return self._demo.frame_at(time.time() - self._demo.start)


def _safe(ir, key) -> bool:
    try:
        return ir[key] is not None
    except Exception:
        return False
