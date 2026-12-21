// Decides when this PC speaks for the car. One Step() a second: helper/sender.py in C#.
using System;
using System.Collections.Generic;
using System.Threading;
using Newtonsoft.Json.Linq;

namespace OpMoPitWall
{
    public class Status
    {
        public bool Sim, InCar;
        public string Cloud = "ok", Text = "";      // ok | offline | other driver | signed out
    }

    public class Sender
    {
        const double SendEveryS = 3, PlanEveryS = 60;
        const double CheckEveryS = 10;              // how often a quiet PC looks whether the car is free again
        const double QuietMs = 15000;               // the database rules use the same number
        const double KeepMs = 300000;               // a race's last record is safe from other sessions this long

        readonly Func<Frame> read;
        readonly ICloud cloud;
        readonly string planId;
        readonly JObject about;
        readonly Func<double> clock;
        readonly Action<Exception> log;
        readonly Queue<KeyValuePair<string, JObject>> laps = new Queue<KeyValuePair<string, JObject>>();
        Tracker tracker;
        JObject record;
        double? since;
        bool silent;                                // someone newer is in the car: stay quiet until our driver gets in again
        double planAt, nextSend, nextCheck;
        string why = "";

        public volatile Status Status = new Status();
        public volatile Tuple<JObject, double> Current;         // (record, clock time) while our driver is the one in the car
        public volatile JObject Plan;
        public double? SentAt;

        public Sender(Func<Frame> read, ICloud cloud, string planId, JObject about, Func<double> clock, Action<Exception> log)
        {
            this.read = read; this.cloud = cloud; this.planId = planId; this.about = about; this.clock = clock; this.log = log;
        }

        void Say(string state, string text) => Status = new Status { Sim = Status.Sim, InCar = Status.InCar, Cloud = state, Text = text };

        public Status Step()
        {
            try { Pass(); }
            catch (SignedOut) { Say("signed out", "Sign in again"); }
            catch (Offline e) { nextSend = clock() + SendEveryS; Say("offline", e.Message); }
            catch (Exception e) { log(e); Say(Status.Cloud, "Small problem, trying again"); }       // a race must not end the plugin
            return Status;
        }

        void Pass()
        {
            var frame = read();
            Status = new Status { Sim = frame != null, InCar = frame != null && frame.InCar, Cloud = Status.Cloud, Text = Status.Cloud == "offline" ? Status.Text : "" };
            if (!Status.InCar) { GotOut(); return; }
            var now = clock();
            var due = now >= nextSend;
            if (tracker == null)
            {
                if (!due) return;
                // The last record carries the stint on from the driver before, or from before a restart.
                Plan = cloud.Plan(planId); planAt = now;
                var live = cloud.Live(planId);
                silent = !MayTake(frame, live, true);
                tracker = new Tracker(Plan, live);
                nextCheck = now + CheckEveryS;
            }
            else if (now - planAt >= PlanEveryS)
                RefreshPlan(now);
            var fresh = tracker.Update(frame, out var done);
            fresh.Merge(about);
            fresh["demo"] = false;
            record = fresh;
            foreach (var row in done) laps.Enqueue(new KeyValuePair<string, JObject>(record.Str("run"), row));
            if (silent && now >= nextCheck)
            {
                nextCheck = now + CheckEveryS;
                silent = !MayTake(frame, cloud.Live(planId), false);
                since = null;
            }
            if (silent) { Current = null; Say("other driver", why); return; }
            Current = Tuple.Create(record, now);
            if (!due) return;
            nextSend = now + SendEveryS;
            try { since = cloud.Send(planId, record, since); }
            catch (NotCurrent)
            {
                silent = true; why = "Another driver is sending"; Current = null;
                nextCheck = now + CheckEveryS;
                Say("other driver", why);
                return;
            }
            SentAt = now;
            Say("ok", "");
            SendLaps();
        }

        /// <summary>2 = a race as long as the planned one, 1 = some other race, 0 = not a race.</summary>
        static int Fit(string session, double? raceS, double? leftS, JObject plan)
        {
            if (session != "Race") return 0;
            var length = ((raceS ?? 0) + (leftS ?? 0)) / 60;
            var planned = plan.Num("raceMinutes") ?? 0;
            return planned != 0 && Math.Abs(length - planned) <= planned * 0.05 ? 2 : 1;
        }

        /// <summary>May this PC speak for the car, given what the database holds now?</summary>
        bool MayTake(Frame frame, JObject live, bool gettingIn)
        {
            why = "Another driver is sending";
            if (live == null || live.Count == 0) return true;
            if (live.Yes("demo")) return true;      // a real car always beats a demo
            var age = cloud.ServerNow - (live.Num("at") ?? 0);
            var isOut = live.Str("state") == "out";
            if ((live.Str("run") ?? "").Split('-')[0] == frame.Run.Split('-')[0])
                // Same event: only one of us can really be in the car, and that's whoever got in last.
                return gettingIn || isOut || age > QuietMs;
            why = "Another session is live for this race";
            var theirs = Fit(live.Str("session"), live.Num("raceS"), live.Num("leftS"), Plan);
            if (Fit(frame.Session, frame.RaceS, frame.LeftS, Plan) > theirs) return true;
            return age > (theirs > 0 ? KeepMs : QuietMs) || (theirs == 0 && (gettingIn || isOut));
        }

        void SendLaps()
        {
            while (laps.Count > 0)
            {
                cloud.SendLap(planId, laps.Peek().Key, laps.Peek().Value);
                laps.Dequeue();
            }
        }

        /// <summary>Keeps the last good plan while someone is half way through an edit, or the internet is down.</summary>
        void RefreshPlan(double now)
        {
            planAt = now;
            JObject plan;
            try { plan = cloud.Plan(planId); } catch (Offline) { return; }
            if (plan.List("stints").Count > 0) Plan = tracker.Plan = plan;
        }

        void GotOut()
        {
            Current = null;
            if (record != null && !silent && since != null)
            {
                var goodbye = (JObject)record.DeepClone();
                goodbye["state"] = "out";
                try { cloud.Send(planId, goodbye, since); }
                catch (Exception e) when (e is NotCurrent || e is Offline) { }      // the page shows the data's age either way
            }
            if (tracker != null)
            {
                tracker = null; record = null; since = null; silent = false;
                nextSend = 0;
            }
            else if (laps.Count > 0 && clock() >= nextSend)
                SendLaps();             // left over from when the internet was down
        }

        public void Run(CancellationToken stop)
        {
            while (!stop.WaitHandle.WaitOne(1000)) Step();
            try { GotOut(); } catch (Exception e) { log(e); }
        }
    }
}
