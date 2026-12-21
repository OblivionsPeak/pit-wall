// Replaces this plugin's file with the newest published one. SimHub only loads plugins when it starts, so it counts from the next start.
using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;

namespace OpMoPitWall
{
    public class Release
    {
        public Version Version;
        public string Address, Sha256;
    }

    public static class Update
    {
        const string Feed = "https://api.github.com/repos/OblivionsPeak/pit-wall/releases?per_page=30";
        const string Asset = "OpMoPitWall.SimHub.dll";
        const string Overlay = "OpMo Pit Wall";
        static readonly HttpClient Http = MakeHttp();

        static HttpClient MakeHttp()
        {
            var http = new HttpClient { Timeout = TimeSpan.FromSeconds(30) };
            http.DefaultRequestHeaders.UserAgent.ParseAdd("OpMoPitWall");
            return http;
        }

        /// <summary>The newest release above current that carries the plugin, or null.</summary>
        public static Release Newest(JArray releases, Version current) => (
            from r in releases.OfType<JObject>()
            let tag = Regex.Match(r.Str("tag_name") ?? "", @"^live-v(\d+\.\d+\.\d+)$")
            where tag.Success && !r.Yes("draft") && !r.Yes("prerelease")
            let version = Version.Parse(tag.Groups[1].Value)
            where version > current
            from a in r.List("assets")
            let digest = Regex.Match(a.Str("digest") ?? "", "^sha256:([0-9a-f]{64})$")
            where a.Str("name") == Asset && digest.Success
            orderby version descending
            select new Release { Version = version, Address = a.Str("browser_download_url"), Sha256 = digest.Groups[1].Value }).FirstOrDefault();

        /// <summary>Fetch and install a version above current. Returns it, or null when there is none.</summary>
        public static Version Run(string file, Version current)
        {
            var release = Newest((JArray)Cloud.Parse(Http.GetStringAsync(Feed).GetAwaiter().GetResult()), current);
            if (release == null) return null;
            Install(file, Http.GetByteArrayAsync(release.Address).GetAwaiter().GetResult(), release);
            return release.Version;
        }

        public static void Install(string file, byte[] data, Release release)
        {
            using (var sha = SHA256.Create())
                if (BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant() != release.Sha256)
                    throw new InvalidDataException("The new version didn't download properly");
            string fresh = file + ".new", old = file + ".old";
            try
            {
                File.WriteAllBytes(fresh, data);
                var name = AssemblyName.GetAssemblyName(fresh);
                if (name.Name != Path.GetFileNameWithoutExtension(Asset) || new Version(name.Version.ToString(3)) != release.Version)
                    throw new InvalidDataException("The new version isn't what its release says");
                if (!CleanUp(file))
                    File.Delete(file);          // updated earlier in this run of SimHub: this file isn't the one in use
                else
                    File.Move(file, old);       // Windows lets a file in use be renamed, but not overwritten
                try { File.Move(fresh, file); }
                catch
                {
                    if (!File.Exists(file) && File.Exists(old)) File.Move(old, file);
                    throw;
                }
            }
            finally { File.Delete(fresh); }
        }

        /// <summary>Remove the version before this one. False = SimHub is still using it.</summary>
        public static bool CleanUp(string file)
        {
            try { File.Delete(file + ".old"); return true; }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return false; }
        }

        static string Hash(byte[] data) { using (var sha = SHA256.Create()) return Convert.ToBase64String(sha.ComputeHash(data)); }

        /// <summary>
        /// Puts the overlay in SimHub, or updates one nobody has edited. Returns the installed overlay's mark, to pass next time.
        /// Someone who deleted it gets it back only with a newer version.
        /// </summary>
        public static string InstallOverlay(string simHubFolder, string mark)
        {
            var folder = Path.Combine(simHubFolder, "DashTemplates", Overlay);
            var main = Path.Combine(folder, Overlay + ".djson");
            using (var zip = new ZipArchive(typeof(Update).Assembly.GetManifestResourceStream("overlay")))
            {
                var files = zip.Entries.ToDictionary(e => Path.Combine(folder, e.FullName.Split('/', '\\').Last()), e =>
                {
                    using (var from = e.Open()) using (var to = new MemoryStream()) { from.CopyTo(to); return to.ToArray(); }
                });
                var ours = Hash(files[main]);
                if (mark == ours) return mark;
                if (File.Exists(main) && Hash(File.ReadAllBytes(main)) is string now && now != mark && now != ours) return mark;      // edited: hands off
                Directory.CreateDirectory(folder);
                foreach (var f in files) File.WriteAllBytes(f.Key, f.Value);
                return ours;
            }
        }
    }
}
