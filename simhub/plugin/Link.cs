// Shows the team's live car in SimHub as External.OpMoPitWall.*: helper/simhub.py in C#.
// The plugin goes through the same door as the driver app, so every dash and overlay works with either.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Net.Http;
using System.Text;
using System.Threading;
using Microsoft.Win32;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace OpMoPitWall
{
    public static class Shown
    {
        const double OldS = 10, GoneS = 60, LPerGal = 3.785411784;     // the website uses the same numbers
        static readonly Dictionary<string, string> Why = new Dictionary<string, string>
        {
            ["fuel"] = "Fuel decides", ["plan"] = "As planned", ["driver"] = "Only to change drivers", ["finish"] = "Fuel lasts to the finish", ["unknown"] = "Not enough data yet",
        };

        /// <summary>The lap to box at the end of, and why. Same rule as boxAdvice() on the website.</summary>
        public static int? BoxAdvice(JObject record, JObject row, bool more, out string why)
        {
            var box = record.Int("boxLap");
            var planned = more && row != null && record.Str("session") == "Race" && row.Int("endLap") >= record.Int("lap") ? row.Int("endLap") : null;
            if (planned != null && record.Yes("toEnd")) { why = "driver"; return planned; }
            if (planned != null && (box == null || planned <= box)) { why = "plan"; return planned; }
            if (box != null) { why = "fuel"; return box; }
            why = record.Yes("toEnd") ? "finish" : "unknown";
            return null;
        }

        static string Name(JObject plan, string driverId)
        {
            var drivers = plan.List("drivers");
            var i = drivers.FindIndex(d => d.Str("id") == driverId);
            if (i < 0) return "Needs a driver";
            var name = (drivers[i].Str("name") ?? "").Trim();
            return name == "" ? $"Driver {i + 1}" : name;
        }

        static string Clock(double? s) => s == null ? "" : $"{(int)s / 3600}:{(int)s / 60 % 60:00}:{(int)s % 60:00}";
        static string Text(double v, string format) => v.ToString(format, CultureInfo.InvariantCulture);

        /// <summary>Everything SimHub gets. Always the same names; null and "" mean not known.</summary>
        public static JObject Values(JObject record, JObject plan, double? ageS)
        {
            if (ageS < 0) ageS = 0;
            string state;
            if (record == null || ageS == null || ageS > GoneS) { state = "none"; record = null; }
            else state = record.Str("state") == "out" ? "out" : ageS > OldS ? "old" : "live";
            var any = record != null;
            record = record ?? new JObject();

            var gallons = plan.Str("units") == "gal";
            var unit = gallons ? "gal" : "L";
            var places = gallons ? 2 : 1;
            var digits = gallons ? "0.00" : "0.0";
            double? Fuel(string key, int to) => Json.Round(gallons ? record.Num(key) / LPerGal : record.Num(key), to);

            var stints = plan.List("stints");
            var at = record.Str("session") == "Race" ? stints.FindIndex(s => s.Int("n") == record.Int("stintN")) : -1;
            var row = at < 0 ? null : stints[at];
            var next = at >= 0 && at + 1 < stints.Count ? stints[at + 1] : null;
            var why = "unknown";
            var lap = any ? BoxAdvice(record, row, next != null, out why) : null;
            var now = lap != null && lap == record.Int("lap");
            var driver = record.Str("driver");
            if (string.IsNullOrEmpty(driver)) driver = any ? "Unknown driver" : "";
            var inPits = record.Str("state") == "pit";
            var status = state == "none" ? "No live data" : state == "out" ? $"{driver} got out" : state == "old" ? $"{driver}, {(int)Math.Floor(ageS.Value)} s old" : inPits ? $"{driver}, in the pits" : driver;
            double? fuel = Fuel("fuelL", places), over = Fuel("fuelVsPlanL", places), lasts = record.Num("lapsOfFuel");
            var nextName = next == null ? "" : Name(plan, next.Str("driverId"));
            return new JObject
            {
                ["State"] = state, ["Live"] = state == "live", ["Demo"] = record.Yes("demo"), ["AgeSeconds"] = Json.Round(ageS, 0),
                ["Race"] = plan.Str("name") ?? "", ["Session"] = record.Str("session") ?? "", ["Driver"] = driver, ["InPits"] = inPits,
                ["Lap"] = record.Int("lap"), ["Position"] = record.Int("pos"), ["Incidents"] = record.Int("inc"), ["LastLapSeconds"] = record.Num("lastLapS"),
                ["TimeLeftSeconds"] = record.Num("leftS"), ["Tire"] = record.Str("tire") ?? "",
                ["FuelUnit"] = unit, ["Fuel"] = fuel, ["FuelPerLap"] = Fuel("fuelPerLapL", 2), ["FuelMeasured"] = record.Yes("measured"),
                ["LapsOfFuel"] = lasts, ["FuelVsPlan"] = over,
                ["Stint"] = record.Int("stintN"), ["StintStartLap"] = record.Int("stintLap"), ["StintPlannedEndLap"] = row.Int("endLap"),
                ["PlannedDriverMismatch"] = row != null && !string.IsNullOrEmpty(row.Str("driverId")) && !inPits && !Tracker.SamePerson(driver, Name(plan, row.Str("driverId"))),
                ["BoxLap"] = lap, ["LapsToBox"] = lap - record.Int("lap"), ["BoxNow"] = now, ["BoxReason"] = any ? why : "",
                ["NextDriver"] = nextName, ["NextStintStartLap"] = next.Int("startLap"), ["NextStintEndLap"] = next.Int("endLap"),
                // Ready to show as they are
                ["StatusText"] = (record.Yes("demo") ? "DEMO  " : "") + status,
                ["TimeLeftText"] = Clock(record.Num("leftS")),
                ["BoxText"] = !any ? "" : now ? "BOX THIS LAP" : lap != null ? $"Box lap {lap}" : why == "finish" ? "No more stops" : "Box lap -",
                ["BoxReasonText"] = any ? Why[why] : "",
                ["FuelText"] = fuel == null ? "-" : $"{Text(fuel.Value, digits)} {unit}",
                ["LapsOfFuelText"] = lasts == null ? "-" : $"{Text(lasts.Value, "0.0")} laps",
                ["FuelVsPlanText"] = over == null ? "-" : $"{Text(over.Value, $"+{digits};-{digits};+{digits}")} {unit}",
                ["NextText"] = next == null ? "" : $"Next: {nextName}, laps {next.Int("startLap")}-{next.Int("endLap")}",
            };
        }
    }

    public class Link
    {
        const double ReadEveryS = 5, PlanEveryS = 60, RetryS = 5;
        static readonly HttpClient Http = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(2) };
        readonly ICloud cloud;
        readonly string planId;
        readonly Sender sender;
        readonly Func<double> clock;
        readonly Action<Exception> log;
        JObject plan = new JObject(), record;
        double nextPlan, nextRead, nextTry;
        public volatile bool Connected;

        public Link(ICloud cloud, string planId, Sender sender, Func<double> clock, Action<Exception> log)
        {
            this.cloud = cloud; this.planId = planId; this.sender = sender; this.clock = clock; this.log = log;
        }

        static string Address
        {
            get
            {
                var set = Registry.GetValue(@"HKEY_CURRENT_USER\Software\SimHub", "HttpPort", null) as string;
                return $"http://127.0.0.1:{(int.TryParse(set, out var port) ? port : 8888)}/api/ExternalProperties";
            }
        }

        static bool Post(JObject message, string ending = "")
        {
            try
            {
                using (var body = new StringContent(message.ToString(Formatting.None), Encoding.UTF8, "application/json"))
                using (var reply = Http.PostAsync(Address + ending, body).GetAwaiter().GetResult())
                {
                    if (reply.IsSuccessStatusCode) return true;
                    throw new InvalidOperationException("SimHub refused: " + reply.Content.ReadAsStringAsync().GetAwaiter().GetResult());
                }
            }
            catch (Exception e) when (e is HttpRequestException || e is OperationCanceledException) { return false; }       // its web server isn't up yet
        }

        public void Step()
        {
            var now = clock();
            if (now < nextTry) return;
            var mine = sender.Current;
            try
            {
                if (mine != null) plan = sender.Plan ?? plan;       // straight from this PC's sim: fresher, and works without internet
                else
                {
                    if (now >= nextPlan) { nextPlan = now + PlanEveryS; plan = cloud.Plan(planId); }
                    if (now >= nextRead) { nextRead = now + ReadEveryS; record = cloud.Live(planId); }
                }
            }
            catch (Exception e) when (e is Offline || e is SignedOut) { }       // the values show their age
            var values = mine != null ? Shown.Values(mine.Item1, plan, clock() - mine.Item2)
                : Shown.Values(record, plan, record == null ? (double?)null : (cloud.ServerNow - (record.Num("at") ?? 0)) / 1000);
            Connected = Post(new JObject { ["app"] = "OpMoPitWall", ["values"] = values });
            if (!Connected) nextTry = now + RetryS;
        }

        public void Run(CancellationToken stop, Func<bool> resting)
        {
            while (!stop.WaitHandle.WaitOne(1000))
            {
                if (resting()) { Connected = false; continue; }     // the driver app fills the same values
                try { Step(); }
                catch (Exception e) { log(e); Connected = false; nextTry = clock() + 30; }
            }
            try { if (Connected) Post(new JObject { ["app"] = "OpMoPitWall" }, "/Disconnect"); }
            catch (Exception e) { log(e); }
            Connected = false;
        }
    }
}
