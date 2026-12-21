// The part SimHub talks to. All slow work happens on other threads; DataUpdate only copies a few numbers once a second.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Controls;
using System.Windows.Media;
using GameReaderCommon;
using iRacingSDK;
using Newtonsoft.Json.Linq;
using SimHub.Plugins;

namespace OpMoPitWall
{
    public class PitWallSettings
    {
        public string Login = "";           // encrypted for this Windows user
        public string PlanId = "";
        public DateTime? StartedUtc;        // null = stopped. Kept, because SimHub rebuilds its plugins when the game changes
        public string OverlayMark = "";
    }

    [PluginName("OpMo Pit Wall")]
    [PluginAuthor("Operation Motorsport")]
    [PluginDescription("Sends your car to the team's Live page while you drive, and shows the team car in SimHub")]
    public class PitWallPlugin : IPlugin, IDataPlugin, IWPFSettingsV2
    {
        public const string Site = "https://oblivionspeak.github.io/pit-wall/";
        static readonly TimeSpan StopsAfter = TimeSpan.FromHours(36);       // a 24 h race and its practice; then a forgotten Start ends
        static readonly TimeSpan UpdateEvery = TimeSpan.FromHours(1);
        const double FrameLastsS = 3;
        static readonly Stopwatch Time = Stopwatch.StartNew();
        static readonly object UpdateLock = new object();
        static DateTime updateChecked = DateTime.MinValue;                  // static: the same for every rebuild of the plugin
        static Version onDisk = Running;

        public static Version Running => new Version(typeof(PitWallPlugin).Assembly.GetName().Version.ToString(3));
        public static Version Waiting => onDisk > Running ? onDisk : null;  // installed, and used once SimHub restarts

        public PluginManager PluginManager { get; set; }
        public string LeftMenuTitle => "OpMo Pit Wall";
        public ImageSource PictureIcon => Page.Icon();
        public Control GetWPFSettingsControl(PluginManager pluginManager) => new Page(this);

        PitWallSettings settings;
        readonly Cloud cloud = new Cloud();
        CancellationTokenSource running, alive;
        Task[] parts = new Task[0];
        volatile Tuple<Frame, double> latest;
        double nextFrame;

        public Sender Sender { get; private set; }
        public Link Link { get; private set; }
        public bool SignedIn { get; private set; }
        public string PlanId => settings.PlanId;
        public static double Clock() => Time.Elapsed.TotalSeconds;
        static void Log(Exception e) => SimHub.Logging.Current.Error("OpMo Pit Wall", e);

        public void Init(PluginManager pluginManager)
        {
            settings = this.ReadCommonSettings("Settings", () => new PitWallSettings());
            cloud.RefreshToken = Unlock(settings.Login);
            SignedIn = cloud.RefreshToken != "";
            alive = new CancellationTokenSource();
            var stop = alive.Token;
            Task.Run(() => Background(stop));
            if (SignedIn && settings.PlanId != "" && settings.StartedUtc != null) Begin();
        }

        public void End(PluginManager pluginManager)
        {
            alive.Cancel();
            Halt();
            Task.WaitAll(parts, 3000);      // time for the goodbye record
            Save();
        }

        void Save() => this.SaveCommonSettings("Settings", settings);

        // ---- the sim ---------------------------------------------------------------
        public void DataUpdate(PluginManager pluginManager, ref GameData data)
        {
            var now = Clock();
            if (now < nextFrame || running == null) return;
            nextFrame = now + 1;
            try { latest = Tuple.Create(data.GameRunning && !data.GameReplay && data.NewData?.GetRawDataObject() is DataSample raw ? ReadFrame(raw) : null, now); }
            catch (Exception e) { latest = null; Log(e); nextFrame = now + 10; }
        }

        static double? Number(IDictionary<string, object> t, string name)
        {
            if (!t.TryGetValue(name, out var v) || !(v is IConvertible)) return null;
            var d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
            return double.IsNaN(d) || double.IsInfinity(d) ? (double?)null : d;
        }

        public static Frame ReadFrame(DataSample raw)
        {
            if (!raw.IsConnected || raw.Telemetry == null) return null;
            IDictionary<string, object> t = raw.Telemetry;
            var info = raw.SessionData;
            var session = (int)(Number(t, "SessionNum") ?? 0);
            double? total = Number(t, "SessionTimeTotal"), left = Number(t, "SessionTimeRemain"), lastLap = Number(t, "LapLastLapTime");
            var timed = total > 0 && total < 604800 && left != null;        // 604800 is iRacing's "no time limit"
            var car = Number(t, "PlayerCarIdx");
            var pos = (int?)Number(t, "PlayerCarPosition");
            return new Frame
            {
                InCar = Number(t, "IsOnTrack") == 1,
                Run = $"{info?.WeekendInfo?.SubSessionID ?? 0}-{session}",
                Session = info?.SessionInfo?.Sessions?.FirstOrDefault(s => s.SessionNum == session)?.SessionType ?? "",
                RaceS = timed ? total - left : null,
                LeftS = timed ? Math.Max(0, left.Value) : (double?)null,
                Lap = Math.Max(0, (int)(Number(t, "Lap") ?? 0)),
                LapPct = Math.Min(1, Math.Max(0, Number(t, "LapDistPct") ?? 0)),
                LastLapS = lastLap > 0 ? lastLap : null,
                FuelL = Number(t, "FuelLevel"),
                OnPitRoad = Number(t, "OnPitRoad") == 1,
                Driver = info?.DriverInfo?.Drivers?.FirstOrDefault(d => d.CarIdx == car)?.UserName ?? "",
                Pos = pos > 0 ? pos : null,
                Inc = (int?)Number(t, "PlayerCarTeamIncidentCount"),
                Tire = Tire(info?.Dictionnary, (int?)Number(t, "PlayerTireCompound")),
                Wet = (int?)Number(t, "TrackWetness"),
            };
        }

        /// <summary>SimHub's typed session data leaves the tire list out, so it comes from the untyped one.</summary>
        static string Tire(Dictionary<object, object> info, int? compound)
        {
            if (compound == null || info == null || !info.TryGetValue("DriverInfo", out var d) || !(d is IDictionary<object, object> drivers)
                || !drivers.TryGetValue("DriverTires", out var l) || !(l is IEnumerable<object> tires)) return null;
            foreach (var tire in tires.OfType<IDictionary<object, object>>())
                if (tire.TryGetValue("TireIndex", out var i) && Convert.ToString(i) == compound.ToString() && tire.TryGetValue("TireCompoundType", out var type))
                    return Convert.ToString(type).IndexOf("wet", StringComparison.OrdinalIgnoreCase) >= 0 ? "wet" : "dry";
            return null;
        }

        /// <summary>The driver app does the same job; when it's open this plugin rests, so only one of them speaks.</summary>
        public static bool AppIsOpen()
        {
            try
            {
                if (!Mutex.TryOpenExisting("OpMoPitWallHelper", out var found)) return false;
                found.Dispose();
                return true;
            }
            catch (UnauthorizedAccessException) { return true; }
        }

        Frame Read()
        {
            var now = latest;
            return now == null || Clock() - now.Item2 > FrameLastsS || AppIsOpen() ? null : now.Item1;
        }

        // ---- what the page can do. The slow ones are called off the window's thread --------
        public void SignIn(string password)
        {
            cloud.SignIn(password);
            settings.Login = Lock(cloud.RefreshToken);
            SignedIn = true;
            Save();
        }

        public List<JObject> Plans() => cloud.Plans();
        public bool Started => running != null;

        public void Start(string planId)
        {
            if (running != null) return;
            settings.PlanId = planId;
            settings.StartedUtc = DateTime.UtcNow;
            Save();
            Begin();
        }

        void Begin()
        {
            var about = new JObject { ["sender"] = Guid.NewGuid().ToString("N").Substring(0, 6), ["app"] = $"plugin {Running}" };
            var sender = new Sender(Read, cloud, settings.PlanId, about, Clock, Log);
            var link = new Link(cloud, settings.PlanId, sender, Clock, Log);
            Sender = sender; Link = link;
            running = new CancellationTokenSource();
            var stop = running.Token;
            parts = new[]
            {
                Task.Factory.StartNew(() => sender.Run(stop), TaskCreationOptions.LongRunning),
                Task.Factory.StartNew(() => link.Run(stop, AppIsOpen), TaskCreationOptions.LongRunning),
            };
        }

        void Halt()
        {
            running?.Cancel();
            running = null;
            latest = null;
        }

        public void Stop()
        {
            Halt();
            settings.StartedUtc = null;
            Save();
        }

        /// <summary>The team password changed, or this login was withdrawn.</summary>
        public void Forget()
        {
            Stop();
            settings.Login = cloud.RefreshToken = "";
            SignedIn = false;
            Save();
        }

        // ---- upkeep ------------------------------------------------------------------------
        void Background(CancellationToken stop)
        {
            var file = typeof(PitWallPlugin).Assembly.Location;
            try
            {
                if (Waiting == null) Update.CleanUp(file);
                var mark = Update.InstallOverlay(Path.GetDirectoryName(file), settings.OverlayMark);
                if (mark != settings.OverlayMark) { settings.OverlayMark = mark; Save(); }
            }
            catch (Exception e) { Log(e); }
            do
            {
                if (settings.StartedUtc != null && DateTime.UtcNow - settings.StartedUtc > StopsAfter) Stop();
                lock (UpdateLock)
                {
                    if (DateTime.UtcNow - updateChecked < UpdateEvery) continue;
                    updateChecked = DateTime.UtcNow;
                    try { onDisk = Update.Run(file, onDisk) ?? onDisk; }
                    catch (Exception e) { SimHub.Logging.Current.Info("OpMo Pit Wall: no update this time. " + e.Message); }
                }
            } while (!stop.WaitHandle.WaitOne(60000));
        }

        static string Lock(string login) => Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(login), null, DataProtectionScope.CurrentUser));

        static string Unlock(string hidden)
        {
            try { return string.IsNullOrEmpty(hidden) ? "" : Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(hidden), null, DataProtectionScope.CurrentUser)); }
            catch (Exception e) when (e is CryptographicException || e is FormatException) { return ""; }
        }
    }
}
