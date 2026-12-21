// Stint tracking and every worked-out live value: helper/derive.py in C#.
// tests/cases/live.json and simhub/tests hold both to the same answers.
using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace OpMoPitWall
{
    public class Frame
    {
        public bool InCar, OnPitRoad;
        public string Run = "", Session = "", Driver = "", Tire;
        public double? RaceS, LeftS, LastLapS, FuelL;
        public int Lap;
        public double LapPct;
        public int? Pos, Inc, Wet;
    }

    public static class Json
    {
        public static double? Num(this JToken o, string key)
        {
            var v = (o as JObject)?[key];
            return v != null && (v.Type == JTokenType.Integer || v.Type == JTokenType.Float) ? (double)v : (double?)null;
        }
        public static int? Int(this JToken o, string key) => (int?)o.Num(key);
        public static string Str(this JToken o, string key) => (o as JObject)?[key] is JValue v && v.Type == JTokenType.String ? (string)v : null;
        public static bool Yes(this JToken o, string key) => (o as JObject)?[key] is JValue v && v.Type == JTokenType.Boolean && (bool)v;
        public static List<JObject> List(this JToken o, string key) => ((o as JObject)?[key] as JArray)?.OfType<JObject>().ToList() ?? new List<JObject>();
        public static double? Round(double? v, int places) => v == null ? (double?)null : Math.Round(v.Value, places);
    }

    public class Tracker
    {
        const double RefuelL = 0.5;         // a stop that adds less than this isn't a refuel
        public JObject Plan;
        JObject previous;
        string run, driver;
        Frame last;
        List<double> burns, lapTimes;
        double? lineFuel, pitFuel, stintS, stintFuel;
        bool lapPitted, unsure;
        JObject pending;
        int stintN, stintLap;

        public Tracker(JObject plan, JObject previous = null) { Plan = plan; this.previous = previous; }

        static HashSet<string> Words(string name) => new HashSet<string>(
            (name ?? "").ToLowerInvariant().Split((char[])null, StringSplitOptions.RemoveEmptyEntries).Select(w => w.Trim("0123456789".ToCharArray())).Where(w => w != ""));

        /// <summary>iRacing says "Ben Example2"; the plan may just say "Ben".</summary>
        public static bool SamePerson(string simName, string planName)
        {
            HashSet<string> sim = Words(simName), plan = Words(planName);
            return sim.Count > 0 && plan.Count > 0 && (sim.IsSubsetOf(plan) || plan.IsSubsetOf(sim));
        }

        void Begin(Frame f)
        {
            var prev = previous != null && previous.Str("run") == f.Run ? previous : null;
            previous = null;
            run = f.Run; last = null;
            burns = new List<double>(); lapTimes = new List<double>();
            lineFuel = null; lapPitted = f.OnPitRoad; pending = null;
            pitFuel = f.FuelL; driver = f.Driver;
            unsure = false;                 // a stop may have been missed, so the plan decides the stint number at pit exit
            if (prev != null && (f.Lap < Or(prev.Int("stintLap"), 1) || (f.Lap <= 1 && prev.Int("stintN") == 1)))
                prev = null;                // another run with the same number, or a change of driver on the grid
            if (prev != null && f.Lap - Or(prev.Int("lap"), f.Lap) > StintLaps(prev.Int("stintN")) / 2.0)
                prev = null;                // nobody was sending for most of a stint
            if (prev != null)
            {
                Stint(Or(prev.Int("stintN"), 1), Or(prev.Int("stintLap"), 1), prev.Num("stintS"), prev.Num("stintFuelL"));
                driver = prev.Str("driver"); pitFuel = prev.Num("fuelL");
                if (!f.OnPitRoad && IsNewStint(f))
                {
                    NewStint(f);
                    stintFuel = null;       // the stop itself was missed, so the starting fuel is unknown
                }
            }
            else if (f.Lap <= 1)
                Stint(1, 1, 0, f.FuelL);
            else
            {
                var row = Plan.List("stints").FirstOrDefault(s => s.Int("startLap") <= f.Lap && f.Lap <= s.Int("endLap"));
                unsure = f.OnPitRoad;
                if (row != null) Stint(row.Int("n").Value, row.Int("startLap").Value, row.Num("startS"), null);
                else Stint(1, 1, 0, null);
            }
        }

        static int Or(int? v, int other) => v == null || v == 0 ? other : v.Value;
        void Stint(int n, int lap, double? s, double? fuel) { stintN = n; stintLap = lap; stintS = s; stintFuel = fuel; }

        int StintLaps(int? n)
        {
            var row = Plan.List("stints").FirstOrDefault(s => s.Int("n") == n);
            return row == null ? 1000 : row.Int("endLap").Value - row.Int("startLap").Value + 1;
        }

        /// <summary>First seen in the pits: a full tank means the stint nearest this lap starts here.</summary>
        void LeaveFirstStop(Frame f)
        {
            var row = Plan.List("stints").OrderBy(s => Math.Abs(s.Int("startLap").Value - f.Lap)).FirstOrDefault();
            if (row != null && row.Int("n") > 1 && f.FuelL != null && f.FuelL >= 0.8 * row.Num("fuelL"))
            {
                Stint(row.Int("n").Value, f.Lap, f.RaceS, f.FuelL);
                driver = f.Driver;
            }
            else if (IsNewStint(f))
                NewStint(f);
        }

        bool IsNewStint(Frame f) => (f.FuelL != null && pitFuel != null && f.FuelL >= pitFuel + RefuelL) || f.Driver != driver;

        void NewStint(Frame f) { Stint(stintN + 1, f.Lap, f.RaceS, f.FuelL); driver = f.Driver; }

        void FollowPits(Frame f)
        {
            var was = last?.OnPitRoad ?? f.OnPitRoad;
            if (f.OnPitRoad)
            {
                lapPitted = true;
                if (!was) pitFuel = f.FuelL;
                else if (f.FuelL != null && pitFuel != null) pitFuel = Math.Min(pitFuel.Value, f.FuelL.Value);
            }
            else if (was)
            {
                if (f.Lap <= 1 && stintN == 1) { stintFuel = f.FuelL; driver = f.Driver; }      // leaving for the grid, not a stop
                else if (unsure) LeaveFirstStop(f);
                else if (IsNewStint(f)) NewStint(f);
                unsure = false;
            }
        }

        static void Keep5(List<double> list, double v) { list.Add(v); if (list.Count > 5) list.RemoveAt(0); }

        List<JObject> FollowLaps(Frame f)
        {
            var done = new List<JObject>();
            if (pending != null && last != null)
            {
                // The sim fills in the lap time just after the line, so the lap waits one frame for it.
                pending["timeS"] = Json.Round(f.LastLapS, 3);
                done.Add(pending);
                if (f.LastLapS > 0 && !pending.Yes("pit")) Keep5(lapTimes, f.LastLapS.Value);
                pending = null;
            }
            if (last != null && f.Lap > last.Lap)
            {
                var use = FuelPerLap(out _) ?? 0;
                var atLine = f.FuelL + f.LapPct * use;
                var clean = f.Lap == last.Lap + 1 && !lapPitted;
                if (clean && lineFuel - atLine > 0.05) Keep5(burns, (lineFuel - atLine).Value);
                pending = new JObject { ["lap"] = f.Lap - 1, ["driver"] = last.Driver, ["fuelL"] = Json.Round(atLine, 2), ["stintN"] = stintN, ["pit"] = lapPitted };
                lineFuel = atLine; lapPitted = f.OnPitRoad;
            }
            else if (last == null && f.LapPct < 0.02)
                lineFuel = f.FuelL;
            return done;
        }

        /// <summary>This driver's own number, else the car's. The page stores unreadable text as -1.</summary>
        double? Planned(string key, string who)
        {
            var own = Plan.List("drivers").FirstOrDefault(d => SamePerson(who, d.Str("name"))).Num(key);
            if (own > 0) return own;
            var car = Plan["car"].Num(key);
            return car > 0 ? car : null;
        }

        static double Median(List<double> list)
        {
            var s = list.OrderBy(v => v).ToList();
            return s.Count % 2 == 1 ? s[s.Count / 2] : (s[s.Count / 2 - 1] + s[s.Count / 2]) / 2;
        }

        double? FuelPerLap(out bool measured)
        {
            measured = burns.Count >= 2;
            return measured ? Median(burns) : Planned("fuelPerLapL", driver);
        }

        public JObject Update(Frame f, out List<JObject> laps)
        {
            if (f.Run != run) Begin(f);
            FollowPits(f);
            laps = FollowLaps(f);
            last = f;

            var use = FuelPerLap(out var measured);
            var planned = Planned("fuelPerLapL", f.Driver);
            double? lapsOfFuel = null, vsPlan = null;
            int? box = null;
            var toEnd = false;
            if (f.FuelL != null && use > 0)
            {
                lapsOfFuel = f.FuelL / use;
                var reserve = Plan["car"].Num("reserveLaps") ?? 1;
                box = f.Lap + Math.Max(0, (int)Math.Floor(lapsOfFuel.Value - (1 - f.LapPct) - reserve + 1e-9));
                var lapS = lapTimes.Count >= 2 ? Median(lapTimes) : Planned("lapTimeS", f.Driver) ?? f.LastLapS;
                if (f.LeftS != null && lapS > 0)
                {
                    var lastLap = f.Lap + Math.Max(0, (int)Math.Ceiling(f.LeftS.Value / lapS.Value - (1 - f.LapPct)));
                    if (box >= lastLap && lapsOfFuel >= lastLap - f.Lap + 1 - f.LapPct) { box = null; toEnd = true; }
                }
            }
            if (f.FuelL != null && stintFuel != null && planned != null)
                vsPlan = stintFuel - f.FuelL - planned * (f.Lap - stintLap + f.LapPct);
            return new JObject
            {
                ["v"] = 1, ["run"] = f.Run, ["session"] = f.Session, ["driver"] = f.Driver, ["state"] = f.OnPitRoad ? "pit" : "driving",
                ["raceS"] = Json.Round(f.RaceS, 0), ["leftS"] = Json.Round(f.LeftS, 0), ["lap"] = f.Lap, ["lastLapS"] = Json.Round(f.LastLapS, 3),
                ["pos"] = f.Pos, ["inc"] = f.Inc, ["fuelL"] = Json.Round(f.FuelL, 2), ["fuelPerLapL"] = Json.Round(use, 2), ["measured"] = measured,
                ["lapsOfFuel"] = Json.Round(lapsOfFuel, 1), ["tire"] = f.Tire, ["wet"] = f.Wet,
                ["stintN"] = stintN, ["stintLap"] = stintLap, ["stintS"] = Json.Round(stintS, 0), ["stintFuelL"] = Json.Round(stintFuel, 2),
                ["fuelVsPlanL"] = Json.Round(vsPlan, 1), ["boxLap"] = box, ["toEnd"] = toEnd,
            };
        }
    }
}
