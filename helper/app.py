"""The window drivers see. All slow work happens on other threads."""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import queue
import secrets
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk

from . import settings, update
from .cloud import BadPassword, Cloud, Offline
from .sender import KEEP_MS, Sender, Status
from .sim import DemoSim, Sim
from .simhub import Link

VERSION = "0.3.0"
UPDATE_EVERY_MS = 3_600_000
SITE = "https://oblivionspeak.github.io/pit-wall/"
BG, PANEL, LINE, TEXT, DIM, TAN, RED, GREEN = "#0d1117", "#151b23", "#2d3540", "#e8ebef", "#a3adb8", "#c4a87a", "#ff8b84", "#7ee787"
SIM = {"on": ("Running", GREEN), "off": ("Not running", DIM)}
CLOUD = {"ok": GREEN, "offline": RED, "other driver": TAN, "signed out": RED}


class App:
    def __init__(self, root: tk.Tk, cloud=None, make_sim=Sim):
        self.root, self.cloud, self.make_sim = root, cloud or Cloud(), make_sim
        self.saved, self.plans, self.sender, self.link = settings.load(), [], None, None
        self.stop, self.jobs = threading.Event(), queue.Queue()
        self.sender_id = secrets.token_hex(3)
        self.starting, self.new_version, self.quiet_since = False, None, time.monotonic()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self._pump)
        if self.saved["login"]:
            self.say("Signing in...")
            self.work(lambda: self.cloud.resume(self.saved["login"]), self._resumed)
        else:
            self.show_sign_in()

    # ---- layout -----------------------------------------------------------------
    def _build(self):
        root = self.root
        root.title(f"OpMo Pit Wall {VERSION}")
        root.configure(bg=BG, padx=18, pady=14)
        root.resizable(False, False)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXT, arrowcolor=TEXT, bordercolor=LINE, padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", TEXT)], selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", TEXT)])
        for option, value in (("*TCombobox*Listbox.background", PANEL), ("*TCombobox*Listbox.foreground", TEXT)):
            root.option_add(option, value)
        self._label(root, "OpMo Pit Wall", size=15, bold=True).pack(anchor="w")

        self.sign_in = tk.Frame(root, bg=BG)
        self._label(self.sign_in, "Team password", DIM).pack(anchor="w")
        row = tk.Frame(self.sign_in, bg=BG)
        row.pack(fill="x")
        self.password = tk.Entry(row, show="*", width=30, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 11))
        self.password.pack(side="left", ipady=6)
        self.password.bind("<Return>", lambda _e: self.do_sign_in())
        self._button(row, "Sign in", self.do_sign_in, main=True).pack(side="left", padx=(8, 0))

        self.main = tk.Frame(root, bg=BG)
        self._label(self.main, "Race", DIM).pack(anchor="w")
        row = tk.Frame(self.main, bg=BG)
        row.pack(fill="x")
        self.race = ttk.Combobox(row, state="readonly", width=38, font=("Segoe UI", 10))
        self.race.pack(side="left")
        self.start_button = self._button(row, "Start", self.toggle, main=True)
        self.start_button.pack(side="left", padx=(8, 0))
        grid = tk.Frame(self.main, bg=BG)
        grid.pack(fill="x", pady=12)
        self.rows = {}
        for i, name in enumerate(("iRacing", "You", "Team link", "SimHub")):
            self._label(grid, name, DIM).grid(row=i, column=0, sticky="w", padx=(0, 20), pady=2)
            self.rows[name] = self._label(grid, "")
            self.rows[name].grid(row=i, column=1, sticky="w")
        row = tk.Frame(self.main, bg=BG)
        row.pack(fill="x")
        self._button(row, "Open live page", self.open_page).pack(side="left")
        self.demo_button = self._button(row, "Try a demo race", lambda: self.start(demo=True))
        self.demo_button.pack(side="right")

        self.message = self._label(root, "", DIM, wraplength=400, justify="left")
        self.message.pack(side="bottom", anchor="w", pady=(10, 0))

    def _label(self, parent, text, color=TEXT, size=10, bold=False, **more):
        return tk.Label(parent, text=text, bg=BG, fg=color, font=("Segoe UI", size, "bold" if bold else "normal"), **more)

    def _button(self, parent, text, action, main=False):
        return tk.Button(parent, text=text, command=action, relief="flat", bg=TAN if main else PANEL, fg="#17130b" if main else TEXT,
                         activebackground=LINE, activeforeground=TEXT, disabledforeground=DIM, padx=12, pady=5, cursor="hand2", font=("Segoe UI", 10, "bold" if main else "normal"))

    def say(self, text, color=DIM):
        self.message.config(text=text, fg=color)

    # ---- background work ------------------------------------------------------------
    def work(self, job, then):
        """Run job() on a thread, then then(result, error) on the window's thread."""
        def go():
            try:
                self.jobs.put((then, job(), None))
            except Exception as e:
                if not isinstance(e, (BadPassword, Offline)):
                    logging.getLogger("pitwall").exception("background job failed")
                self.jobs.put((then, None, e))
        threading.Thread(target=go, daemon=True).start()

    def _pump(self):
        while not self.jobs.empty():
            then, result, error = self.jobs.get()
            try:
                then(result, error)
            except Exception:           # one failed step must not freeze the window
                logging.getLogger("pitwall").exception("window step failed")
                self.say("Something went wrong. Try that again.", RED)
        self._show_status()
        if self.new_version and self._idle():
            return self._install_update()
        self.root.after(300, self._pump)

    # ---- updating ---------------------------------------------------------------------
    def check_updates(self):
        """Looks now and every hour. A version already fetched waits until nothing is being sent."""
        self.work(lambda: update.fetch(VERSION, sys.executable), self._update_fetched)

    def _update_fetched(self, version, _error):
        self.new_version = version          # a failed check is in the log; the driver can carry on without it
        if not version:
            self.root.after(UPDATE_EVERY_MS, self.check_updates)

    def _idle(self) -> bool:
        """Long enough after Stop for the goodbye record, and not while someone types the password."""
        return not self.sender and not self.starting and not self.password.get() and time.monotonic() - self.quiet_since > 3

    def _install_update(self):
        version, self.new_version = self.new_version, None
        try:
            update.install(sys.executable)
        except OSError:
            logging.getLogger("pitwall").exception("update failed")
            self.say(f"Version {version} is out, but it couldn't be installed. Download it from the website's Live page.", RED)
            self.root.after(300, self._pump)
            return
        self.close()

    # ---- signing in --------------------------------------------------------------------
    def show_sign_in(self):
        self.main.pack_forget()
        self.sign_in.pack(fill="x", pady=(10, 0))
        self.password.focus_set()

    def do_sign_in(self):
        password = self.password.get()
        if not password:
            return
        self.say("Signing in...")
        self.work(lambda: self.cloud.sign_in(password), self._signed_in)

    def _signed_in(self, _result, error):
        if error:
            return self.say(str(error), RED)
        self.password.delete(0, "end")
        self._remember()
        self.load_races()

    def _resumed(self, works, error):
        if error:                       # offline: keep the login and try again
            self.say(f"{error}. Trying again...", RED)
            self.root.after(5000, lambda: self.work(lambda: self.cloud.resume(self.saved["login"]), self._resumed))
        elif works:
            self.load_races()
        else:
            self.say("Sign in again. The team password may have changed.", RED)
            self.show_sign_in()

    def _remember(self):
        self.saved["login"] = self.cloud.refresh_token
        settings.save(self.saved)

    def load_races(self):
        self.say("Loading races...")
        self.work(self.cloud.plans, self._races)

    def _races(self, plans, error):
        if error:
            self.say(f"{error}. Trying again...", RED)
            self.root.after(5000, self.load_races)
            return
        self.sign_in.pack_forget()
        self.main.pack(fill="x", pady=(10, 0))
        self.plans = plans
        self.race["values"] = [" - ".join(x for x in (p.get("name") or "Unnamed race", p.get("carName")) if x) for p in plans]
        if plans:
            self.race.current(next((i for i, p in enumerate(plans) if p["id"] == self.saved["plan"]), 0))
            self.say("Press Start before you get in the car. Leave this running.")
        else:
            self.say("No races yet. Make one on the website first, then reopen this app.")
            self.start_button.config(state="disabled")
            self.demo_button.config(state="disabled")

    # ---- sending --------------------------------------------------------------------------
    def chosen(self):
        return self.plans[self.race.current()]["id"] if self.plans else None

    def toggle(self):
        self.finish() if self.sender else self.start()

    def start(self, demo=False):
        plan_id = self.chosen()
        if not plan_id or self.sender:
            return
        self.start_button.config(state="disabled")
        self.demo_button.config(state="disabled")
        self.starting = True
        self.say("Starting...")

        def prepare():
            if not demo:
                return self.make_sim()
            plan, live = self.cloud.plan(plan_id), self.cloud.live(plan_id)
            if live and not live.get("demo") and self.cloud.server_now() - live.get("at", 0) < KEEP_MS:
                raise Offline("Someone is driving in this race right now, so the demo would get in the way")
            if not plan.get("stints"):
                raise Offline("Open this race on the website and check that it shows a list of stints. Wait for Saved, then try again.")
            return DemoSim(plan)

        def ready(sim, error):
            self.starting = False
            self.start_button.config(state="normal")
            if error:
                self.demo_button.config(state="normal")
                return self.say(str(error), RED)
            self.saved["plan"] = plan_id
            self._remember()
            self.stop = threading.Event()
            self.sender = Sender(sim, self.cloud, plan_id, demo=demo, about={"sender": self.sender_id, "app": f"helper {VERSION}"})
            self.link = Link(self.cloud, plan_id, self.sender)
            for part in (self.sender, self.link):
                threading.Thread(target=part.run, args=(self.stop,), daemon=True).start()
            self.start_button.config(text="Stop")
            self.race.config(state="disabled")
            self.say("Demo race running. The team sees it marked as a demo." if demo else "Running. You can minimize this window.")
        self.work(prepare, ready)

    def finish(self):
        self.stop.set()
        self.sender, self.quiet_since = None, time.monotonic()
        self.start_button.config(text="Start")
        self.demo_button.config(state="normal")
        self.race.config(state="readonly")
        self.say("Stopped.")

    def _show_status(self):
        s = self.sender.status if self.sender else Status()
        if not self.sender:
            shown = (("Waiting for Start", DIM), ("", DIM), ("", DIM), ("", DIM))
        else:
            sent = self.sender.sent_at
            link = s.text or (f"OK, {max(0, round(time.monotonic() - sent))} s ago" if sent and s.car == "in" else "Ready")
            you = ("In the car, sending" if s.cloud == "ok" else "In the car", GREEN) if s.car == "in" else ("Not in the car, nothing is sent", DIM)
            simhub = ("Connected", GREEN) if self.link.connected else ("Not running", DIM)
            shown = (SIM[s.sim], you, (link, CLOUD[s.cloud]), simhub)
            if s.cloud == "signed out":
                self.finish()
                self.say("Sign in again. The team password may have changed.", RED)
                self.show_sign_in()
        for label, (text, color) in zip(self.rows.values(), shown):
            label.config(text=text, fg=color)

    def open_page(self):
        if self.chosen():
            webbrowser.open(f"{SITE}#/live/{self.chosen()}")

    def close(self):
        self.stop.set()
        self.root.withdraw()
        self.root.after(1500 if self.sender else 0, self.root.destroy)      # time for the goodbye record


def main():
    if "--selftest" in sys.argv:            # used after building: are all the parts inside?
        import irsdk  # noqa: F401
        tk.Tk().destroy()
        Cloud()
        return 0
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    give_up = time.monotonic() + (20 if "--updated" in sys.argv else 0)      # the version before this one may still be closing
    while True:
        only_me = kernel.CreateMutexW(None, False, "OpMoPitWallHelper")
        taken = ctypes.get_last_error() == 183          # already exists
        if not taken or time.monotonic() > give_up:
            break
        kernel.CloseHandle(ctypes.c_void_p(only_me))
        time.sleep(0.3)
    if taken:
        ctypes.windll.user32.MessageBoxW(None, "OpMo Pit Wall is already running.", "OpMo Pit Wall", 0x40)
        return 1
    settings.FOLDER.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(settings.FOLDER / "pitwall.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger("pitwall").addHandler(handler)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    app = App(root)
    if getattr(sys, "frozen", False):
        threading.Thread(target=update.clean_up, args=(sys.executable,), daemon=True).start()
        if "--updated" not in sys.argv:         # so a release with the wrong number inside can't restart forever
            app.check_updates()
    root.mainloop()
    return 0
