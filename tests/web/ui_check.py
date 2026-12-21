"""Drives the real page in Chrome. Run: .venv-test/Scripts/python tests/web/ui_check.py [screenshot folder]"""
import functools, http.server, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

DOCS = Path(__file__).parents[2] / "docs"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
expect.set_options(timeout=10000)


class Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}
    def log_message(self, *a): pass


# In-memory stand-in for Firebase, shared between tabs through localStorage.
FAKE_SDK = """
const K='fake-db', load=()=>JSON.parse(localStorage[K]||'{}'), subs=new Set();
const put=d=>{localStorage[K]=JSON.stringify(d); subs.forEach(f=>f());};
addEventListener('storage',()=>subs.forEach(f=>f()));
const metadata={get fromCache(){return !!window.offlineTest}};
const snap=(id,d)=>({id,exists:()=>!!d,data:()=>d,metadata});
let user=null; const users=new Set();
export const initializeApp=()=>({}), getFirestore=()=>({}), initializeAuth=()=>({}), indexedDBLocalPersistence=1, browserLocalPersistence=2;
export const onAuthStateChanged=(a,cb)=>{users.add(cb);cb(sessionStorage.user||null);return()=>users.delete(cb)};
export const signInWithEmailAndPassword=async(a,e,p)=>{if(p!=='right')throw{code:'auth/invalid-credential'};sessionStorage.user=e;users.forEach(f=>f(e))};
export const signOut=async()=>{delete sessionStorage.user;users.forEach(f=>f(null))};
export const collection=(d,c)=>({all:1}), doc=(d,c,id)=>({id:id??'p'+Object.keys(load()).length});
addEventListener('online',()=>subs.forEach(f=>f()));
export const onSnapshot=(r,o,cb)=>{const f=()=>{const d=load();cb(r.all?{metadata,empty:!Object.keys(d).length,docs:Object.entries(d).map(([i,x])=>snap(i,x))}:snap(r.id,d[r.id]))};subs.add(f);f();return()=>subs.delete(f)};
export const runTransaction=async(d,fn)=>{if(window.offlineTest)throw{code:'unavailable'};return fn({get:async r=>snap(r.id,load()[r.id]),set:(r,x)=>put({...load(),[r.id]:x})})};
// Live data. Its server clock runs an hour ahead of this PC.
const live=new Set(), lv=()=>JSON.parse(localStorage['fake-live']||'{}');
addEventListener('storage',()=>live.forEach(f=>f()));
export const getDatabase=()=>({}), ref=(d,path)=>path, forceWebSockets=()=>{}, goOnline=()=>{window.liveOn=true}, goOffline=()=>{window.liveOn=false};
export const onValue=(path,cb)=>{const f=()=>cb({val:()=>path==='.info/serverTimeOffset'?3600000:path==='.info/connected'?!window.offlineTest:lv()[path]??null});live.add(f);f();return()=>live.delete(f)};
"""

def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=SHOTS / f"{name}.png", full_page=True)


ERRORS = {}        # site address -> browser errors, shown when a check fails


class Site:
    def __init__(self, play, url, team=False, **options):
        self.url, self.errors, self.team = url, ERRORS.setdefault(url, []), team
        self.browser = play.chromium.launch(channel="chrome")
        self.ctx = self.browser.new_context(viewport={"width": options.pop("width", 1400), "height": 900}, timezone_id="America/New_York", **options)
        config = "{projectId:'x'}" if team else "null"
        self.ctx.route("**/js/firebase-config.js", lambda r: r.fulfill(content_type="text/javascript", body=f"export const FIREBASE_CONFIG={config}"))
        if team:
            self.ctx.route("https://www.gstatic.com/**", lambda r: r.fulfill(content_type="text/javascript", body=FAKE_SDK, headers={"access-control-allow-origin": "*"}))

    def open(self, hash=""):
        page = self.ctx.new_page()
        page.set_default_timeout(15000)
        page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        page.on("requestfailed", lambda r: self.errors.append(f"{r.url} {r.failure}"))
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(self.url + hash)
        return page

    def done(self):
        assert not self.errors, self.errors
        self.browser.close()


def fill(page, label, value): page.get_by_label(label, exact=True).fill(value)


def new_race(page, drivers=("Ann", "Ben", "Cat", "Dee")):
    """Returns how many clicks it took."""
    page.get_by_role("button", name="New race").click()
    fill(page, "Race name", "Daytona 24")
    fill(page, "Start (your time)", "2027-01-23T13:30")
    fill(page, "Hours", "24"); fill(page, "Lap time", "1:45.0"); fill(page, "Fuel per lap", "2.8"); fill(page, "Tank", "100"); fill(page, "Pit stop (s)", "45")
    n = 1
    for i, name in enumerate(drivers):
        page.get_by_role("button", name="Add driver").click(); n += 1
        page.get_by_label(f"Driver {i + 1} name", exact=True).fill(name)
    return n


rows = lambda page: page.locator("#stints tbody tr")
who = lambda page, n: rows(page).nth(n - 1).get_by_role("combobox")
picked = lambda page, n: who(page, n).evaluate("s => s.selectedOptions[0].textContent")
status = lambda page: page.locator("#status")


def device(play, url):
    s = Site(play, url); page = s.open()
    shot(page, "races-empty")
    n = new_race(page)
    assert n <= 14, n
    expect(rows(page)).to_have_count(24)
    expect(rows(page).nth(0)).to_contain_text("Sat 13:30")
    expect(status(page)).to_have_text("Saved on this device only")
    shot(page, "plan-desktop")
    # A plan saved before stints were stored gains them when opened.
    page.evaluate("""() => { const k = 'opmo-pitwall.plans', all = JSON.parse(localStorage[k]);
        for (const p of Object.values(all)) delete p.stints; localStorage[k] = JSON.stringify(all); }""")
    page.reload()
    expect(rows(page)).to_have_count(24)
    for _ in range(30):         # wait_for_function needs eval, which the page's own policy forbids
        saved = page.evaluate("Object.values(JSON.parse(localStorage['opmo-pitwall.plans']))[0].stints?.length")
        if saved == 24: break
        page.wait_for_timeout(100)
    assert saved == 24, saved
    expect(page.get_by_label("Driver 2 name", exact=True)).to_have_value("Ben")

    # Picking a driver locks the stint through later changes; three in a row is allowed.
    for i in (5, 6, 7): who(page, i).select_option(label="Cat")
    fill(page, "Fuel per lap", "3")
    assert [picked(page, i) for i in (5, 6, 7)] == ["Cat"] * 3
    expect(page.locator("#drivers")).to_contain_text("3 stints in a row")
    rows(page).nth(4).get_by_role("button", name="Unlock stint 5").click()
    expect(rows(page).nth(4).get_by_role("button", name="Lock stint 5")).to_be_visible()
    fill(page, "Fuel per lap", "2.8")

    # Dragging across hours takes a driver out of them.
    cells = page.get_by_role("group", name="Hours Ann can drive").get_by_role("button")
    a, b = cells.nth(0).bounding_box(), cells.nth(11).bounding_box()
    page.mouse.move(a["x"] + 3, a["y"] + 8); page.mouse.down()
    page.mouse.move(b["x"] + 3, b["y"] + 8, steps=12); page.mouse.up()
    expect(cells.nth(5)).to_have_attribute("aria-pressed", "false")
    assert "Ann" not in [picked(page, i) for i in range(1, 12)]
    cells.nth(0).focus(); page.keyboard.press("Enter")
    expect(cells.nth(0)).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("ArrowRight")
    expect(cells.nth(1)).to_be_focused()

    # A bad number is named and the table goes away rather than lying.
    fill(page, "Tank", "")
    expect(page.locator("#problems")).to_contain_text("Tank size")
    expect(rows(page)).to_have_count(0)
    fill(page, "Tank", "100")
    expect(rows(page)).to_have_count(24)

    # Text is only ever text.
    page.get_by_label("Driver 1 name", exact=True).fill("<img src=x onerror=alert(1)>")
    expect(who(page, 1)).to_contain_text("<img src=x")
    assert page.locator("main img").count() == 0

    # Typing keeps the cursor where it is.
    page.get_by_label("Driver 1 name", exact=True).fill("")
    page.get_by_label("Driver 1 name", exact=True).press_sequentially("Anna", delay=5)
    expect(page.get_by_label("Driver 1 name", exact=True)).to_have_value("Anna")

    # A mistyped personal pace is named, never quietly ignored.
    page.get_by_text("Own pace").first.click()
    page.get_by_label("Own lap time").first.fill("1:75")
    expect(page.locator("#problems")).to_contain_text("Own lap time for Anna")
    page.get_by_label("Own lap time").first.fill("")
    expect(rows(page)).to_have_count(24)

    # Units change what is shown, not the plan.
    page.get_by_text("More settings").click()
    page.get_by_label("Fuel unit", exact=True).select_option("gal")
    expect(page.get_by_label("Tank", exact=True)).to_have_value("26.42")
    expect(rows(page)).to_have_count(24)
    page.get_by_label("Fuel unit", exact=True).select_option("L")

    # Rain advises on tyres and leaves the stints alone.
    before = page.locator("#stints tbody").inner_text()
    page.get_by_role("button", name="Add rain").click()
    expect(page.locator("#rain")).to_contain_text("wets")
    assert page.locator("#stints tbody").inner_text() == before

    # Re-plan the rest keeps what already ran, and can be undone.
    page.get_by_text("Re-plan the rest", exact=True).click()
    fill(page, "Next stint", "4"); fill(page, "Starts on lap", "95"); fill(page, "At race time", "3:20")
    page.get_by_role("button", name="Re-plan", exact=True).click()
    expect(rows(page).nth(3)).to_contain_text("95")
    expect(rows(page).nth(3)).to_contain_text("Sat 16:50")
    expect(who(page, 2)).to_be_disabled()
    shot(page, "plan-replanned")
    page.get_by_role("link", name="All races").click()
    page.get_by_role("button", name="Copy").click()
    page.get_by_role("link", name="(copy)").click()
    expect(who(page, 2)).to_be_enabled()          # a copy is a fresh race
    page.get_by_role("link", name="All races").click()
    page.get_by_role("button", name="Archive Daytona 24 (copy)").click()
    page.locator("#races a").first.click()
    page.get_by_role("button", name="Undo re-plan").click()
    expect(who(page, 2)).to_be_enabled()

    # Race list: copy and archive.
    page.get_by_role("link", name="All races").click()
    page.get_by_role("button", name="Copy").click()
    expect(page.locator("#races li")).to_have_count(2)
    shot(page, "races")
    page.get_by_role("button", name="Archive").first.click()
    expect(page.locator("#races li")).to_have_count(1)
    s.done()


def phone(play, url):
    s = Site(play, url, width=390, has_touch=True, is_mobile=True); page = s.open()
    new_race(page)
    expect(rows(page)).to_have_count(24)
    shot(page, "plan-phone")
    wide = page.evaluate("document.documentElement.scrollWidth")
    assert wide <= 390, f"page scrolls sideways: {wide}"
    s.done()


def team(play, url):
    s = Site(play, url, team=True); one = s.open()
    fill(one, "Team password", "wrong"); one.get_by_role("button", name="Sign in").click()
    expect(one.get_by_role("alert")).to_contain_text("password isn't right")
    shot(one, "signin")
    fill(one, "Team password", "right"); one.get_by_role("button", name="Sign in").click()
    new_race(one)
    expect(status(one)).to_have_text("Saved")
    link = one.url
    two = s.open(); fill(two, "Team password", "right"); two.get_by_role("button", name="Sign in").click()
    two.goto(link)
    expect(two.get_by_label("Tank", exact=True)).to_have_value("100")

    # A teammate's edit simply appears.
    fill(one, "Tank", "90")
    expect(two.get_by_label("Tank", exact=True)).to_have_value("90")

    # Offline typing is kept and sent on return.
    one.evaluate("window.offlineTest = true")
    fill(one, "Tank", "80")
    expect(status(one)).to_have_text("Not saved yet")
    one.evaluate("window.offlineTest = false; dispatchEvent(new Event('online'))")
    expect(status(one)).to_have_text("Saved")
    expect(two.get_by_label("Tank", exact=True)).to_have_value("80")

    # Both edit: nobody's work is lost without being asked.
    one.evaluate("window.offlineTest = true")
    fill(one, "Tank", "70")
    expect(status(one)).to_have_text("Not saved yet")
    fill(two, "Tank", "60")
    expect(status(two)).to_have_text("Saved")
    expect(one.get_by_role("alert")).to_contain_text("Someone else changed this plan")
    expect(one.get_by_label("Tank", exact=True)).to_have_value("70")
    # The warning and status stay in view however far down the table someone is working.
    rows(one).last.scroll_into_view_if_needed()
    expect(one.get_by_role("alert")).to_be_in_viewport()
    expect(status(one)).to_be_in_viewport()
    shot(one, "clash")
    # Leaving with unsaved work says so, and the work is still there on return.
    one.get_by_role("link", name="All races").click()
    expect(one.locator("#notice")).to_contain_text("Not saved yet: Daytona 24")
    one.locator("#notice").get_by_role("link").click()
    expect(one.get_by_label("Tank", exact=True)).to_have_value("70")
    one.evaluate("window.offlineTest = false")
    one.get_by_role("button", name="Keep mine").click()
    expect(two.get_by_label("Tank", exact=True)).to_have_value("70")

    # Offline: creating says so, and a plan we can't reach isn't called missing.
    two.get_by_role("link", name="All races").click()
    two.evaluate("window.offlineTest = true")
    two.get_by_role("button", name="New race").click()
    expect(two.get_by_role("alert")).to_contain_text("Check your internet")
    expect(two.locator("#races li")).to_have_count(1)
    two.evaluate("location.hash = '#/plan/other'")
    expect(two.locator("main")).to_contain_text("Can't reach the team's plans")
    two.evaluate("window.offlineTest = false; dispatchEvent(new Event('online'))")
    expect(two.locator("main")).to_contain_text("That plan isn't here")
    s.done()


def live(play, url):
    s = Site(play, url, team=True); page = s.open()
    fill(page, "Team password", "right"); page.get_by_role("button", name="Sign in").click()
    new_race(page)
    expect(status(page)).to_have_text("Saved")
    plan_id = page.url.rsplit("/", 1)[1]
    base = {"v": 1, "run": "81-2", "session": "Race", "driver": "Ben Example2", "state": "driving", "raceS": 4900, "leftS": 81500, "lap": 47, "lastLapS": 105.2,
            "pos": 3, "inc": 4, "fuelL": 61.2, "fuelPerLapL": 2.84, "measured": True, "lapsOfFuel": 21.5, "tire": "dry", "wet": 1, "stintN": 2, "stintLap": 37,
            "stintS": 3800, "stintFuelL": 98, "fuelVsPlanL": 0.8, "boxLap": 67, "toEnd": False, "demo": False, "since": 1}
    def send(age=0, **more):
        page.evaluate("""([id, r, age]) => { localStorage['fake-live'] = JSON.stringify({[`live/${id}`]: {...r, at: Date.now() + 3600000 - age * 1000}});
            dispatchEvent(new Event('storage')); }""", [plan_id, {**base, **more}, age])
    main = page.locator("main")
    page.get_by_role("link", name="Live", exact=True).click()
    expect(main).to_contain_text("Nobody is sending")
    shot(page, "live-empty")
    send()
    for text in ("Ben Example2", "61.2 L", "21.5 laps", "47", "1:45.2", "22:38:20", "P3", "4x", "+0.8 L", "2.84"): expect(main).to_contain_text(text)
    expect(page.locator("#box")).to_contain_text("67")
    expect(main).to_have_attribute("data-live", "live")
    shot(page, "live-desktop")

    # The next driver's app takes over; someone the plan didn't expect is pointed out.
    send(driver="Dee Other", since=2, fuelL=40, boxLap=59)
    expect(main).to_contain_text("Dee Other"); expect(main).to_contain_text("40 L")
    expect(page.locator("#box")).to_contain_text("59")
    expect(page.locator("#who")).to_contain_text("The plan has Ben")
    send(driver="Dee Other", state="pit"); expect(page.locator("#who")).to_contain_text("in the pits"); expect(page.locator("#who")).not_to_contain_text("The plan has")
    send(boxLap=47); expect(page.locator("#box")).to_contain_text("This lap")

    # Silence: greyed, then gone.
    send(age=20); expect(main).to_have_attribute("data-live", "old"); expect(main).to_contain_text("61.2 L")
    send(age=70); expect(main).to_have_attribute("data-live", "none"); expect(main).not_to_contain_text("61.2 L")
    expect(main).to_contain_text("Last heard from Ben Example2")
    send(state="out"); expect(main).to_contain_text("got out")
    send(demo=True); expect(main).to_contain_text("Demo")
    send(session="Practice"); expect(main).to_contain_text("Practice"); expect(page.get_by_role("button", name="Re-plan the rest from this stint")).to_be_hidden()
    send(driver="<img src=x onerror=alert(1)>"); expect(main).to_contain_text("<img src=x"); assert page.locator("main img").count() == 0
    send(fuelL=None, lapsOfFuel=None, boxLap=None, lastLapS=None, pos=None, fuelVsPlanL=None, leftS=None, tire=None, inc=None, fuelPerLapL=None)
    expect(main).not_to_contain_text("null"); expect(main).not_to_contain_text("NaN")

    page.set_viewport_size({"width": 390, "height": 800}); send()
    shot(page, "live-phone")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.set_viewport_size({"width": 1400, "height": 900})

    # Re-plan: fills the form in and leaves the decision to them.
    page.get_by_role("button", name="Re-plan the rest from this stint").click()
    expect(page.get_by_label("Next stint", exact=True)).to_have_value("2")
    expect(page.get_by_label("Starts on lap", exact=True)).to_have_value("37")
    expect(page.get_by_label("At race time", exact=True)).to_have_value("1:03:20")
    expect(page.get_by_label("Next stint", exact=True)).to_be_in_viewport()
    expect(page.get_by_role("button", name="Undo re-plan")).to_be_hidden()
    assert page.evaluate("window.liveOn") is False
    page.get_by_role("button", name="Re-plan", exact=True).click()
    expect(rows(page).nth(1)).to_contain_text("37-")
    s.done()


def run(check):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=DOCS))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as play:
            check(play, url)
        return f"PASS {check.__name__}"
    except Exception as e:
        return f"FAIL {check.__name__}: {type(e).__name__} {str(e)[:900]}\nBrowser: {ERRORS.get(url)}"
    finally:
        server.shutdown()


with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(run, [device, phone, team, live]))
print("\n".join(results))
sys.exit(any(r.startswith("FAIL") for r in results))
