// The team's Firebase project over plain HTTPS: helper/cloud.py in C#.
// Firebase takes the login for live data in the web address, so addresses must never reach a log or an error.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace OpMoPitWall
{
    public class BadPassword : Exception { public BadPassword() : base("That password isn't right.") { } }
    public class SignedOut : Exception { }
    public class Offline : Exception { public Offline(string text) : base(text) { } }
    public class NotCurrent : Exception { }

    public interface ICloud
    {
        double ServerNow { get; }
        JObject Plan(string id);
        JObject Live(string id);
        double Send(string id, JObject record, double? since);
        void SendLap(string id, string run, JObject row);
    }

    public class Cloud : ICloud
    {
        const string Key = "AIzaSyCijIR9SbNI23H6cnuK8GLFtEFNviCp-_U";       // public by design, like the one on the website
        const string Email = "pitwall@opmo.invalid";
        const string Auth = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=" + Key;
        const string Token = "https://securetoken.googleapis.com/v1/token?key=" + Key;
        const string Firestore = "https://firestore.googleapis.com/v1/projects/opmo-pit-wall/databases/(default)/documents";
        const string Db = "https://opmo-pit-wall-default-rtdb.firebaseio.com";
        static readonly DateTime Epoch = new DateTime(1970, 1, 1);
        static readonly HttpClient Http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        static readonly Stopwatch Clock = Stopwatch.StartNew();
        static JObject Now => new JObject { [".sv"] = "timestamp" };

        public string RefreshToken = "";
        readonly object login = new object();
        string id = "";
        double expires = -1, serverAheadMs;

        class Refused : Exception
        {
            public readonly int Status;
            public readonly string Text;
            public Refused(int status, string text) { Status = status; Text = text; }
        }

        static double LocalNow => (DateTime.UtcNow - Epoch).TotalMilliseconds;
        public double ServerNow => LocalNow + serverAheadMs;

        public static JToken Parse(string text)
        {
            using (var reader = new JsonTextReader(new StringReader(text)) { DateParseHandling = DateParseHandling.None })
                return JToken.ReadFrom(reader);
        }

        JToken Call(string method, string url, HttpContent body = null, string bearer = null)
        {
            Exception failure = new Offline("Can't reach the team database");
            try
            {
                using (var request = new HttpRequestMessage(new HttpMethod(method), url) { Content = body })
                {
                    if (bearer != null) request.Headers.TryAddWithoutValidation("Authorization", "Bearer " + bearer);
                    using (var reply = Http.SendAsync(request).GetAwaiter().GetResult())
                    {
                        var text = reply.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                        if (reply.Headers.Date is DateTimeOffset date) serverAheadMs = (date.UtcDateTime - Epoch).TotalMilliseconds - LocalNow;
                        var status = (int)reply.StatusCode;
                        if (status == 200) return Parse(string.IsNullOrEmpty(text) ? "null" : text);
                        failure = status == 400 || status == 401 || status == 403 || status == 404 ? new Refused(status, text) : (Exception)new Offline($"The team database answered {status}");
                    }
                }
            }
            catch (Exception e) when (e is HttpRequestException || e is OperationCanceledException || e is IOException || e is JsonException) { }
            throw failure;              // outside the catch, so the address isn't carried along
        }

        static HttpContent Body(JToken value) => new StringContent(value.ToString(Formatting.None), Encoding.UTF8, "application/json");

        void SignedIn(JToken reply, string idKey, string refreshKey, string expiresKey)
        {
            id = reply.Str(idKey);
            RefreshToken = reply.Str(refreshKey);
            expires = Clock.Elapsed.TotalSeconds + int.Parse(reply.Str(expiresKey)) - 600;
        }

        public void SignIn(string password)
        {
            lock (login)
            {
                try { SignedIn(Call("POST", Auth, Body(new JObject { ["email"] = Email, ["password"] = password, ["returnSecureToken"] = true })), "idToken", "refreshToken", "expiresIn"); }
                catch (Refused) { throw new BadPassword(); }
            }
        }

        string Login(string refused = null)
        {
            lock (login)
            {
                if (refused != null ? refused != id : Clock.Elapsed.TotalSeconds < expires) return id;
                var form = new FormUrlEncodedContent(new Dictionary<string, string> { ["grant_type"] = "refresh_token", ["refresh_token"] = RefreshToken });
                try { SignedIn(Call("POST", Token, form), "id_token", "refresh_token", "expires_in"); }
                catch (Refused) { throw new SignedOut(); }
                return id;
            }
        }

        /// <summary>attempt(token), renewing an expired login once.</summary>
        JToken WithLogin(Func<string, JToken> attempt)
        {
            var token = Login();
            try { return attempt(token); }
            catch (Refused e) when (e.Status == 401 && (e.Text.IndexOf("expired", StringComparison.OrdinalIgnoreCase) >= 0 || e.Text.Contains("UNAUTHENTICATED"))) { }
            return attempt(Login(token));
        }

        JToken Data(string method, string[] path, JToken body = null) => WithLogin(token =>
            Call(method, $"{Db}/{string.Join("/", path.Select(Uri.EscapeDataString))}.json?auth={token}", body == null ? null : Body(body)));

        JToken Documents(string path)
        {
            try { return WithLogin(token => Call("GET", Firestore + path, null, token)); }
            catch (Refused e) { throw new Offline($"Couldn't read the race plans ({e.Status})"); }
        }

        /// <summary>Firestore wraps every value in its type; this takes the wrapping off.</summary>
        public static JToken Plain(JObject value)
        {
            var p = value.Properties().First();
            switch (p.Name)
            {
                case "mapValue": return new JObject((p.Value["fields"] as JObject)?.Properties().Select(f => new JProperty(f.Name, Plain((JObject)f.Value))) ?? new JProperty[0]);
                case "arrayValue": return new JArray(p.Value.List("values").Select(Plain));
                case "integerValue": return long.Parse((string)p.Value);
                default: return p.Value.DeepClone();
            }
        }

        /// <summary>Every race that isn't archived, newest first.</summary>
        public List<JObject> Plans()
        {
            var found = new List<JObject>();
            for (var page = ""; page != null;)
            {
                var reply = Documents("/endurance_plans?pageSize=300&mask.fieldPaths=name&mask.fieldPaths=startUtc&mask.fieldPaths=archived&mask.fieldPaths=carName"
                                      + (page == "" ? "" : "&pageToken=" + Uri.EscapeDataString(page)));
                foreach (var doc in reply.List("documents"))
                {
                    var plan = (JObject)Plain(new JObject { ["mapValue"] = doc });
                    plan["id"] = doc.Str("name").Split('/').Last();
                    if (!plan.Yes("archived")) found.Add(plan);
                }
                page = reply.Str("nextPageToken");
            }
            return found.OrderByDescending(p => p.Num("startUtc") ?? 0).ToList();
        }

        public JObject Plan(string planId) => (JObject)Plain(new JObject { ["mapValue"] = Documents("/endurance_plans/" + Uri.EscapeDataString(planId)) });

        public JObject Live(string planId)
        {
            try { return Data("GET", new[] { "live", planId }) as JObject; }
            catch (Refused) { throw new Offline("The team database refused to open. Its rules may not be published yet."); }
        }

        /// <summary>Without since this claims the car. Returns the claim to pass next time.</summary>
        public double Send(string planId, JObject record, double? since)
        {
            try
            {
                var full = (JObject)record.DeepClone();
                full["since"] = since == null ? (JToken)Now : (long)since.Value;
                full["at"] = Now;
                Data("PUT", new[] { "live", planId }, full);
                if (since != null) return since.Value;
                var stored = Data("GET", new[] { "live", planId });
                if (stored.Str("sender") == record.Str("sender")) return stored.Num("since").Value;     // someone else may have claimed in between
            }
            catch (Refused) { }
            throw new NotCurrent();
        }

        public void SendLap(string planId, string run, JObject row)
        {
            var full = (JObject)row.DeepClone();
            full["at"] = Now;
            try { Data("PUT", new[] { "laps", planId, run, "l" + row.Int("lap") }, full); }
            catch (Refused) { throw new Offline("The team database refused a lap"); }
        }
    }
}
