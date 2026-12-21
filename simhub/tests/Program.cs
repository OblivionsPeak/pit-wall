// Plays what test_plugin.py asks for through the plugin's code and writes down what came out.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using iRacingSDK;
using Newtonsoft.Json.Linq;
using OpMoPitWall;

static class Program
{
    static readonly string SimHubFolder = Environment.GetEnvironmentVariable("SIMHUB") ?? @"C:\Program Files (x86)\SimHub\";

    [STAThread]
    static int Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += (s, e) =>
        {
            var file = Path.Combine(SimHubFolder, new AssemblyName(e.Name).Name + ".dll");
            return File.Exists(file) ? Assembly.LoadFrom(file) : null;
        };
        return Run(args);
    }

    static int Run(string[] args)
    {
        JToken result;
        switch (args[0])
        {
            case "play": result = Play((JObject)Cloud.Parse(File.ReadAllText(args[1]))); break;
            case "recording": result = Recording(args[1], int.Parse(args[3])); break;
            case "install": result = Install(args[1], (JObject)Cloud.Parse(File.ReadAllText(args[3]))); break;
            case "cloud": result = Requests(); break;
            case "page": Draw(args[1]); return 0;
            default: return 2;
        }
        File.WriteAllText(args[args[0] == "cloud" ? 1 : 2], result.ToString());
        return 0;
    }

    static Frame ToFrame(JObject o) => o == null ? null : new Frame
    {
        InCar = o.Yes("in_car"), OnPitRoad = o.Yes("on_pit_road"), Run = o.Str("run"), Session = o.Str("session"), Driver = o.Str("driver"), Tire = o.Str("tire"),
        RaceS = o.Num("race_s"), LeftS = o.Num("left_s"), LastLapS = o.Num("last_lap_s"), FuelL = o.Num("fuel_l"),
        Lap = o.Int("lap").Value, LapPct = o.Num("lap_pct").Value, Pos = o.Int("pos"), Inc = o.Int("inc"), Wet = o.Int("wet"),
    };

    static JObject FromFrame(Frame f) => f == null ? null : new JObject
    {
        ["in_car"] = f.InCar, ["on_pit_road"] = f.OnPitRoad, ["run"] = f.Run, ["session"] = f.Session, ["driver"] = f.Driver, ["tire"] = f.Tire,
        ["race_s"] = f.RaceS, ["left_s"] = f.LeftS, ["last_lap_s"] = f.LastLapS, ["fuel_l"] = f.FuelL,
        ["lap"] = f.Lap, ["lap_pct"] = f.LapPct, ["pos"] = f.Pos, ["inc"] = f.Inc, ["wet"] = f.Wet,
    };

    static JObject Play(JObject work) => new JObject
    {
        ["tracker"] = new JArray(work.List("tracker").Select(run =>
        {
            var tracker = new Tracker((JObject)run["plan"], run["previous"] as JObject);
            return new JArray(run.List("frames").Select(f =>
            {
                var record = tracker.Update(ToFrame(f), out var laps);
                return new JObject { ["record"] = record, ["laps"] = new JArray(laps) };
            }));
        })),
        ["values"] = new JArray(work.List("values").Select(v => Shown.Values(v["record"] as JObject, (JObject)v["plan"], v.Num("age")))),
        ["box"] = new JArray(work.List("box").Select(b => new JObject { ["lap"] = Shown.BoxAdvice((JObject)b["record"], b["row"] as JObject, b.Yes("more"), out var why), ["why"] = why })),
        ["sender"] = new JArray(work.List("sender").Select(Script)),
        ["newest"] = new JArray(work.List("newest").Select(n => Update.Newest((JArray)n["feed"], new Version(n.Str("current")))?.Version.ToString())),
        ["plain"] = new JArray(work.List("plain").Select(Cloud.Plain)),
    };

    // ---- several PCs and one shared database, second by second --------------------------------
    class FakeCloud : ICloud
    {
        public double Now = 1000, Claims;
        public bool Offline;
        public JObject Saved, Record;
        public readonly JArray Laps = new JArray();
        public int Sends;
        public double ServerNow => Now * 1000;
        void Check() { if (Offline) throw new Offline("offline"); }
        public JObject Plan(string id) { Check(); return Saved; }
        public JObject Live(string id) { Check(); return Record; }
        public double Send(string id, JObject record, double? since)
        {
            Check();
            var claim = since ?? ++Claims;
            if (claim < (Record.Num("since") ?? 0)) throw new NotCurrent();
            Record = (JObject)record.DeepClone();
            Record["since"] = claim; Record["at"] = ServerNow;
            Sends++;
            return claim;
        }
        public void SendLap(string id, string run, JObject row) { Check(); Laps.Add($"{run} {row.Int("lap")}"); }
    }

    static JArray Script(JObject script)
    {
        var cloud = new FakeCloud { Saved = (JObject)script["plan"] };
        var frames = script.List("pcs").ToArray();
        var broken = new bool[frames.Length];
        var senders = frames.Select((_, i) => new Sender(() => broken[i] ? throw new InvalidOperationException() : ToFrame(frames[i]), cloud, "p",
            new JObject { ["sender"] = "pc" + i }, () => cloud.Now, e => { })).ToArray();
        var seen = new JArray();
        foreach (var second in script.List("seconds"))
        {
            if (second["offline"] != null) cloud.Offline = second.Yes("offline");
            if (second["plan"] is JObject plan) cloud.Saved = plan;
            foreach (var change in second.List("set"))
            {
                var pc = change.Int("pc").Value;
                broken[pc] = change.Yes("broken");
                frames[pc] = change["frame"] as JObject;
            }
            var line = new JArray();
            foreach (var pc in second["step"].Select(x => (int)x))
            {
                var s = senders[pc].Step();
                line.Add(new JArray(s.Sim, s.InCar, s.Cloud, s.Text, senders[pc].Current != null));
            }
            seen.Add(new JObject { ["pcs"] = line, ["record"] = cloud.Record?.DeepClone(), ["sends"] = cloud.Sends, ["laps"] = cloud.Laps.DeepClone() });
            cloud.Now += 1;
        }
        return seen;
    }

    // ---- the web requests, with a pretend internet -----------------------------------------------
    class Internet : HttpMessageHandler
    {
        public readonly JArray Asked = new JArray();
        public readonly Queue<(int, string)> Replies = new Queue<(int, string)>();
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken stop)
        {
            Asked.Add($"{request.Method} {request.RequestUri.AbsoluteUri.Split('?')[0]} {request.RequestUri.Query} {request.Headers.Authorization} {(request.Content == null ? "" : await request.Content.ReadAsStringAsync())}");
            var (status, text) = Replies.Dequeue();
            if (status == 0) throw new HttpRequestException(request.RequestUri.AbsoluteUri);
            return new HttpResponseMessage((HttpStatusCode)status) { Content = new StringContent(text) };
        }
    }

    static JObject Requests()
    {
        var net = new Internet();
        typeof(Cloud).GetField("Http", BindingFlags.Static | BindingFlags.NonPublic).SetValue(null, new HttpClient(net));
        var cloud = new Cloud();
        var out_ = new JArray();
        void Do(Func<object> act, params (int, string)[] replies)
        {
            foreach (var r in replies) net.Replies.Enqueue(r);
            try { out_.Add(JToken.FromObject(act() ?? "nothing")); }
            catch (Exception e) { out_.Add($"{e.GetType().Name}: {e.Message} {(e.ToString().Contains("https://") ? "ADDRESS LEAKED" : "")}".Trim()); }
        }
        var record = new JObject { ["sender"] = "me", ["lap"] = 4 };
        Do(() => { cloud.SignIn("wrong"); return "in"; }, (400, "{}"));
        Do(() => { cloud.SignIn("right"); return cloud.RefreshToken; }, (200, @"{""idToken"":""T1"",""refreshToken"":""R1"",""expiresIn"":""3600""}"));
        Do(() => cloud.Live("p/1"), (200, "null"));
        Do(() => cloud.Live("p1"), (401, @"{""error"":""Auth token is expired""}"), (200, @"{""id_token"":""T2"",""refresh_token"":""R2"",""expires_in"":""3600""}"), (200, @"{""lap"":3}"));
        Do(() => cloud.Live("p1"), (0, ""));
        Do(() => cloud.Live("p1"), (503, ""));
        Do(() => cloud.Send("p1", record, null), (200, "{}"), (200, @"{""sender"":""me"",""since"":1790000000123}"));
        Do(() => cloud.Send("p1", record, null), (200, "{}"), (200, @"{""sender"":""other"",""since"":1790000000124}"));
        Do(() => cloud.Send("p1", record, 1790000000123), (200, "{}"));
        Do(() => cloud.Send("p1", record, 1790000000123), (401, @"{""error"":""Permission denied""}"));
        Do(() => { cloud.SendLap("p1", "1-2", new JObject { ["lap"] = 7 }); return "sent"; }, (200, "{}"));
        Do(() => cloud.Plans().Select(p => p.Str("id")), (200, @"{""documents"":[{""name"":""x/y/old"",""fields"":{""startUtc"":{""integerValue"":""1""}}},{""name"":""x/y/gone"",""fields"":{""archived"":{""booleanValue"":true}}}],""nextPageToken"":""N""}"),
            (200, @"{""documents"":[{""name"":""x/y/new"",""fields"":{""startUtc"":{""integerValue"":""2""}}}]}"));
        Do(() => cloud.Plan("p1"), (200, @"{""name"":""x"",""fields"":{""raceMinutes"":{""integerValue"":""1440""}}}"));
        Do(() => cloud.Live("p1"), (401, "expired"), (400, "{}"));
        return new JObject { ["asked"] = net.Asked, ["answers"] = out_ };
    }

    // ---- a real recording through SimHub's own iRacing reader ------------------------------------
    static JArray Recording(string file, int every)
    {
        var frames = new JArray();
        using (var map = MemoryMappedFile.CreateFromFile(file, FileMode.Open, null, 0, MemoryMappedFileAccess.Read))
        using (var view = map.CreateViewAccessor(0, 0, MemoryMappedFileAccess.CopyOnWrite))
        {
            int length = view.ReadInt32(36), first = view.ReadInt32(52), count = view.ReadInt32(140);
            var feed = Activator.CreateInstance(typeof(DataSample).Assembly.GetType("iRacingSDK.DataFeed"), BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic, null, new object[] { view }, null);
            var next = feed.GetType().GetMethod("GetNextDataSample", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            view.Write(4, 1); view.Write(12, 1); view.Write(32, 1);     // connected, session information is new, one buffer
            view.Write(view.ReadInt32(20) + view.ReadInt32(16) - 1, (byte)0);       // live memory ends the session information with a zero; a file doesn't
            for (var i = 0; i < count; i += every)
            {
                view.Write(48, i + 1); view.Write(52, first + i * length);      // move the "live" buffer along the recording
                frames.Add(FromFrame(PitWallPlugin.ReadFrame((DataSample)next.Invoke(feed, new object[] { 0, false }))));
            }
        }
        return frames;
    }

    /// <summary>Runs from a copy of the plugin's file that this process has loaded, like SimHub's.</summary>
    static JArray Install(string file, JObject work)
    {
        var used = Assembly.LoadFrom(file);
        var seen = new JArray(used.GetName().Version.ToString(3));
        foreach (var r in work.List("installs"))
        {
            try { Update.Install(file, File.ReadAllBytes(r.Str("data")), new Release { Version = new Version(r.Str("version")), Sha256 = r.Str("sha") }); }
            catch (Exception e) { seen.Add(e.Message); continue; }
            seen.Add(AssemblyName.GetAssemblyName(file).Version.ToString(3));
        }
        var folder = Path.GetDirectoryName(file);
        var overlay = Path.Combine(folder, "DashTemplates", "OpMo Pit Wall", "OpMo Pit Wall.djson");
        var mark = Update.InstallOverlay(folder, "");
        seen.Add(File.Exists(overlay));
        File.WriteAllText(overlay, "edited");
        seen.Add(Update.InstallOverlay(folder, "older mark") == "older mark" && File.ReadAllText(overlay) == "edited");
        File.Delete(overlay);
        seen.Add(Update.InstallOverlay(folder, mark) == mark && !File.Exists(overlay));
        seen.Add(Update.InstallOverlay(folder, "older mark") == mark && File.Exists(overlay));
        return seen;
    }

    // ---- a picture of the page -------------------------------------------------------------------
    static void Draw(string folder)
    {
        new Application();
        Save(Page.Icon(), Path.Combine(folder, "icon.png"));
        foreach (var signedIn in new[] { false, true })
        {
            var plugin = new PitWallPlugin();
            typeof(PitWallPlugin).GetField("settings", BindingFlags.Instance | BindingFlags.NonPublic).SetValue(plugin, new PitWallSettings());
            typeof(PitWallPlugin).GetProperty("SignedIn").GetSetMethod(true).Invoke(plugin, new object[] { signedIn });
            var page = new Page(plugin) { Background = new SolidColorBrush(Color.FromRgb(37, 37, 37)) };
            typeof(Page).GetMethod("Draw", BindingFlags.Instance | BindingFlags.NonPublic).Invoke(page, null);
            page.Measure(new Size(760, 480));
            page.Arrange(new Rect(0, 0, 760, 480));
            page.UpdateLayout();
            var picture = new RenderTargetBitmap(760, 480, 96, 96, PixelFormats.Pbgra32);
            picture.Render(page);
            Save(picture, Path.Combine(folder, signedIn ? "main.png" : "signin.png"));
        }
    }

    static void Save(ImageSource picture, string file)
    {
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create((BitmapSource)picture));
        using (var to = File.Create(file)) png.Save(to);
    }
}
