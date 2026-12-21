// The plugin's page in SimHub, and its menu icon.
using System;
using System.Diagnostics;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Newtonsoft.Json.Linq;
using SimHub.Plugins.Styles;

namespace OpMoPitWall
{
    public class Page : UserControl
    {
        static readonly Brush Plain = Brushes.White, Dim = Brushes.DarkGray, Good = Brushes.LightGreen, Bad = Brushes.Salmon, Tan = Brushes.Tan;
        readonly PitWallPlugin plugin;
        readonly PasswordBox password = new PasswordBox { Width = 260, HorizontalAlignment = HorizontalAlignment.Left };
        readonly SHButtonPrimary signIn = new SHButtonPrimary { Content = "Sign in", Margin = new Thickness(8, 0, 0, 0) };
        readonly ComboBox races = new ComboBox { Width = 360, HorizontalAlignment = HorizontalAlignment.Left };
        readonly SHButtonPrimary start = new SHButtonPrimary { Content = "Start", Margin = new Thickness(8, 0, 0, 0) };
        readonly SHButtonSecondary open = new SHButtonSecondary { Content = "Open live page", HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 12, 0, 0) };
        readonly StackPanel signInPart, mainPart;
        readonly TextBlock sim = Line(), you = Line(), team = Line(), values = Line(), message = Line(), version = Line();
        readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
        bool loading;

        static TextBlock Line() => new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 14, Margin = new Thickness(0, 3, 0, 3), Foreground = Plain };
        static TextBlock Note(string text) { var line = Line(); line.Text = text; line.Foreground = Dim; return line; }

        static UIElement Row(params UIElement[] parts)
        {
            var row = new StackPanel { Orientation = Orientation.Horizontal };
            foreach (var p in parts) row.Children.Add(p);
            return row;
        }

        static StackPanel Column(params UIElement[] parts)
        {
            var column = new StackPanel();
            foreach (var p in parts) column.Children.Add(p);
            return column;
        }

        static UIElement Fact(string name, TextBlock value)
        {
            var label = Note(name);
            label.Width = 110;
            return Row(label, value);
        }

        public Page(PitWallPlugin plugin)
        {
            this.plugin = plugin;
            signInPart = Column(Note("Team password"), Row(password, signIn));
            mainPart = Column(Note("Race"), Row(races, start), new Border { Height = 10 },
                Fact("iRacing", sim), Fact("You", you), Fact("Team link", team), Fact("SimHub values", values), open,
                Note("Press Start before you get in the car. It only sends while you are driving, and the next driver's PC takes over by itself. "
                     + "It stays on when SimHub restarts, and turns itself off after 36 hours."),
                Note("With Start on, the team car's numbers are in SimHub as External.OpMoPitWall.*, whether you are driving or not. The overlay is under Dash Studio, Overlays."));
            Content = new ScrollViewer
            {
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Content = new SHSection { Title = "OPMO PIT WALL", ShowSeparator = true, Content = Column(signInPart, mainPart, message, version) },
            };
            signIn.Click += (s, e) => SignIn();
            password.KeyDown += (s, e) => { if (e.Key == Key.Enter) SignIn(); };
            start.Click += (s, e) => Toggle();
            open.Click += (s, e) => { if (Chosen != null) Process.Start($"{PitWallPlugin.Site}#/live/{Chosen}"); };
            timer.Tick += (s, e) => Draw();
            Loaded += (s, e) => { timer.Start(); Draw(); if (plugin.SignedIn) LoadRaces(); };
            Unloaded += (s, e) => timer.Stop();
        }

        string Chosen => (races.SelectedItem as ComboBoxItem)?.Tag as string;

        void Say(string text, Brush color = null) { message.Text = text; message.Foreground = color ?? Dim; }

        async void SignIn()
        {
            var typed = password.Password;
            if (typed == "" || !signIn.IsEnabled) return;
            signIn.IsEnabled = false;
            Say("Signing in...");
            try
            {
                await Task.Run(() => plugin.SignIn(typed));
                password.Clear();
                Say("");
                LoadRaces();
            }
            catch (Exception e) { Say(e.Message, Bad); }
            signIn.IsEnabled = true;
            Draw();
        }

        async void LoadRaces()
        {
            if (loading) return;
            loading = true;
            while (plugin.SignedIn && IsLoaded)
            {
                try
                {
                    var found = await Task.Run(() => plugin.Plans());
                    var keep = Chosen ?? plugin.PlanId;
                    races.Items.Clear();
                    foreach (var p in found)
                        races.Items.Add(new ComboBoxItem { Tag = p.Str("id"), Content = string.Join(" - ", new[] { string.IsNullOrEmpty(p.Str("name")) ? "Unnamed race" : p.Str("name"), p.Str("carName") }.Where(x => !string.IsNullOrEmpty(x))) });
                    races.SelectedItem = races.Items.OfType<ComboBoxItem>().FirstOrDefault(i => (string)i.Tag == keep) ?? (plugin.Started ? null : races.Items.OfType<ComboBoxItem>().FirstOrDefault());
                    Say(found.Count == 0 ? "No races yet. Make one on the website first, then come back to this page." : "");
                    break;
                }
                catch (SignedOut) { SignedOutNow(); }
                catch (Exception e) { Say(e.Message + ". Trying again...", Bad); await Task.Delay(5000); }
            }
            loading = false;
            Draw();
        }

        void SignedOutNow()
        {
            plugin.Forget();
            Say("Sign in again. The team password may have changed.", Bad);
        }

        void Toggle()
        {
            if (plugin.Started) plugin.Stop();
            else if (Chosen != null) plugin.Start(Chosen);
            Draw();
        }

        static void Set(TextBlock line, string text, Brush color) { line.Text = text; line.Foreground = color; }

        void Draw()
        {
            if (plugin.Started && plugin.Sender.Status.Cloud == "signed out") SignedOutNow();
            signInPart.Visibility = plugin.SignedIn ? Visibility.Collapsed : Visibility.Visible;
            mainPart.Visibility = plugin.SignedIn ? Visibility.Visible : Visibility.Collapsed;
            start.Content = plugin.Started ? "Stop" : "Start";
            start.IsEnabled = plugin.Started || Chosen != null;
            races.IsEnabled = !plugin.Started;
            version.Text = PitWallPlugin.Waiting == null ? $"Version {PitWallPlugin.Running}. Updates install themselves." : $"Version {PitWallPlugin.Waiting} is installed. Restart SimHub to use it; there's no hurry.";
            version.Foreground = PitWallPlugin.Waiting == null ? Dim : Tan;
            if (!plugin.Started)
            {
                Set(sim, "Waiting for Start", Dim); Set(you, "", Dim); Set(team, "", Dim); Set(values, "", Dim);
                return;
            }
            if (PitWallPlugin.AppIsOpen())
            {
                Set(sim, "Resting: the OpMo Pit Wall app is open and does the same job", Tan); Set(you, "", Dim); Set(team, "", Dim); Set(values, "", Dim);
                return;
            }
            var s = plugin.Sender.Status;
            var sent = plugin.Sender.SentAt;
            Set(sim, s.Sim ? "Running" : "Not running", s.Sim ? Good : Dim);
            if (s.InCar) Set(you, s.Cloud == "ok" ? "In the car, sending" : "In the car", Good);
            else Set(you, "Not in the car, nothing is sent", Dim);
            Set(team, s.Text != "" ? s.Text : s.InCar && sent != null ? $"OK, {Math.Max(0, Math.Round(PitWallPlugin.Clock() - sent.Value))} s ago" : "Ready", s.Cloud == "ok" ? Good : s.Cloud == "other driver" ? Tan : Bad);
            Set(values, plugin.Link.Connected ? "Showing" : "Starting", plugin.Link.Connected ? Good : Dim);
        }

        /// <summary>The heart and soldier from the OpMo logo, white for SimHub's menu. 48 pixels shown at 24, so it stays sharp on scaled screens.</summary>
        public static ImageSource Icon() => BitmapFrame.Create(typeof(Page).Assembly.GetManifestResourceStream("icon"), BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
    }
}
