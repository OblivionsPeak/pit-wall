"""Pit Wall — local race command center for iRacing endurance teams.

Runs on the driver/host PC (localhost:4780). The engineer and anyone else on
the same network can open the page to watch live strategy. Live telemetry needs
the iRacing SDK; with the sim closed it runs a demo race so the UI is fully
exercisable.
"""

from __future__ import annotations

import json
import os
import sys
import threading

from flask import Flask, jsonify, render_template, request

import pitwall
import telemetry

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
app = Flask(__name__,
            template_folder=os.path.join(BASE_DIR, "templates"),
            static_folder=os.path.join(BASE_DIR, "static"))

_state_lock = threading.Lock()

DEFAULT_CONFIG = {
    "race_minutes": 120.0,
    "lap_time_s": 105.0,
    "fuel_per_lap_l": 2.8,
    "tank_l": 100.0,
    "pit_loss_s": 45.0,
    "fuel_mode": "normal",
    "max_continuous_hrs": 2.5,
    "drivers": [
        {"name": "Driver 1", "color": "#4fc3f7", "target_lap_s": None, "target_fpl": None},
        {"name": "Driver 2", "color": "#ffb020", "target_lap_s": None, "target_fpl": None},
    ],
}


def _load_sample_forecast():
    try:
        with open(os.path.join(BASE_DIR, "data", "sample_forecast.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data.get("forecast", [])
    except Exception:
        return []


_config = dict(DEFAULT_CONFIG)
_forecast = _load_sample_forecast()
_gripset = None
_plan = pitwall.build_plan(_config, _forecast, _gripset)
_source = telemetry.TelemetrySource(lambda: dict(_config))


def _rebuild_plan():
    global _plan
    _plan = pitwall.build_plan(_config, _forecast, _gripset)


@app.route("/")
def index():
    return render_template("pitwall.html")


@app.route("/api/config", methods=["GET", "POST"])
def api_config():
    global _config, _forecast, _gripset
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        with _state_lock:
            if isinstance(body.get("config"), dict):
                _config.update(body["config"])
            if isinstance(body.get("forecast"), list):
                _forecast = body["forecast"]
            if "gripset" in body:
                _gripset = body["gripset"] if isinstance(body["gripset"], dict) else None
            _rebuild_plan()
    return jsonify({"config": _config, "forecast": _forecast,
                    "gripset_applied": bool(_gripset)})


@app.route("/api/plan")
def api_plan():
    return jsonify(_plan)


@app.route("/api/state")
def api_state():
    frame = _source.get_frame()
    with _state_lock:
        live = pitwall.compute_live(_config, _plan, frame)
    return jsonify({
        "frame": frame,
        "live": live,
        "plan_summary": {
            "total_laps": _plan["stint_plan"]["total_laps"],
            "total_stints": _plan["stint_plan"]["total_stints"],
            "pit_stops": _plan["stint_plan"]["pit_stops"],
            "tire_stops": _plan["weather_plan"]["fuel"].get("tire_stops", 0),
            "crossover_wetness": _plan.get("crossover_wetness"),
            "gripset_applied": _plan.get("gripset_applied", False),
        },
    })


def main():
    print("Pit Wall -> http://localhost:4780  (open on any device on your LAN)")
    if getattr(sys, "frozen", False):
        import webbrowser
        threading.Timer(1.5, webbrowser.open, ("http://localhost:4780",)).start()
    # host 0.0.0.0 so tablets/laptops on the same network can view the pit wall
    app.run(host="0.0.0.0", port=4780, debug=False)


if __name__ == "__main__":
    main()
