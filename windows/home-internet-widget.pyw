"""Home internet widget: a small panel on the Windows desktop with the figures of the home internet dashboard.
Tabs and rows can be clicked, a title goes back. It only shows; limits and blocks are changed in the dashboard.
Left alone for 5 minutes it returns to the Overview, so that website names do not stay on the desktop.
Drag to move, double-click an empty spot for the dashboard, right-click for the menu.
Undo: right-click, take the tick off "Start with Windows", then Close. Nothing else is changed on this PC."""
import ctypes, json, os, queue, sys, threading, time, tkinter as tk, tkinter.font, urllib.parse, urllib.request, webbrowser, winreg
from ctypes import wintypes as w
from datetime import datetime, timedelta

URL = os.environ.get("WIDGET_URL", "")               # otherwise asked for once, and kept in widget.json
STATE = os.environ.get("WIDGET_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget.json"))
RUN, KEY = r"Software\Microsoft\Windows\CurrentVersion\Run", "HomeInternetWidget"
DARK = dict(bg="#1c1c1b", line="#383835", ink="#ffffff", soft="#b5b3ab", bar="#3987e5", idle="#2d2d2b", hover="#292927", warn="#fab219")
LIGHT = dict(bg="#ffffff", line="#d9d8d4", ink="#0b0b0b", soft="#5c5b57", bar="#2a78d6", idle="#ecebe8", hover="#f3f2ef", warn="#8a5a00")
WIDTH, HEIGHT, PAD, ROWS = 340, 368, 14, 6
TABS = ("overview", "devices", "patterns", "apps", "websites", "blocking")
PERIODS = {"today": "Today", "yesterday": "Yesterday", "week": "7 days", "month": "This month", "d30": "30 days"}
OTHER = "Other websites and apps"
HOME = {"tab": "overview", "period": "today", "day": None, "dev": "", "app": "", "site": None, "skip": 0}
u32 = ctypes.WinDLL("user32"); L = ctypes.c_ssize_t
for f, res, args in (("FindWindowW", w.HWND, (w.LPCWSTR, w.LPCWSTR)), ("GetParent", w.HWND, (w.HWND,)), ("GetWindow", w.HWND, (w.HWND, w.UINT)), ("SetWindowLongPtrW", L, (w.HWND, ctypes.c_int, L)), ("GetWindowLongPtrW", L, (w.HWND, ctypes.c_int)),
                     ("SetWindowPos", w.BOOL, (w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT)), ("MonitorFromPoint", w.HMONITOR, (w.POINT, w.DWORD)), ("GetMonitorInfoW", w.BOOL, (w.HMONITOR, ctypes.c_void_p))):
    fn = getattr(u32, f); fn.restype, fn.argtypes = res, args

def size(b):
    return f"{b/1e9:.{2 if b < 1e10 else 1}f} GB" if b >= 1e9 else f"{b/1e6:.{1 if b < 1e7 else 0}f} MB" if b >= 1e6 else f"{max(1, round(b/1e3))} KB" if b > 0 else "0"

def speed(bytes_a_second):
    m = bytes_a_second * 8 / 1e6
    return f"{m:.0f}" if m >= 10 else f"{m:.1f}" if m >= .05 else "0"

def load():
    try:
        with open(STATE, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}

def save(**new):
    d = {**load(), **new}
    with open(STATE + ".new", "w", encoding="utf-8") as f: json.dump(d, f)
    os.replace(STATE + ".new", STATE)

def starts():
    """Whether Windows opens the widget when you sign in."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k: winreg.QueryValueEx(k, KEY); return True
    except OSError: return False

def set_starts(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        if on: winreg.SetValueEx(k, KEY, 0, winreg.REG_SZ, f'"{os.path.join(sys.base_prefix, "pythonw.exe")}" "{os.path.abspath(__file__)}"')
        elif starts(): winreg.DeleteValue(k, KEY)

def light():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k: return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError: return False

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def get(path):
    with OPEN.open(URL + path, timeout=8) as r: return json.load(r)

def name(day, d):
    x = day["devices"].get(d, {}); return x.get("name") or x.get("host") or ("Device " + x["ip"] if x.get("ip") else "Unknown device")

def add(pairs):
    """[(key, bytes)] -> [(key, total)], most first."""
    out = {}
    for k, v in pairs: out[k] = out.get(k, 0) + v
    return sorted(out.items(), key=lambda x: -x[1])

def figures(live, day):
    """What the Overview shows, from the two answers of the dashboard."""
    win = live["window"]; total = add((r[0], r[2] + r[3]) for r in day["rows"]); now, app = {}, {}
    for d, a, down, up in live["speed"]:
        now[d] = now.get(d, 0) + (down + up) / win
        if down + up > app.get(d, ("", 0))[1]: app[d] = a, down + up
    minute = dict(add((r[0], r[2] + r[3]) for r in live["minutes"])); last = live["now"] // 60
    return {"down": sum(r[2] for r in live["speed"]) / win, "up": sum(r[3] for r in live["speed"]) / win, "today": sum(v for _, v in total),
            "rows": [(d, name(day, d), v, now.get(d, 0), app.get(d, ("",))[0]) for d, v in total[:ROWS]], "more": (len(total) - ROWS, sum(v for _, v in total[ROWS:])),
            "minutes": [minute.get(last - 59 + i, 0) / 60 for i in range(60)], "last": live["last"] or 0, "late": live["now"] - (live["last"] or 0)}

def restricted(day, d):
    """How the internet of a device is restricted, in words; "" if it is not."""
    r = (day.get("internet") or {}).get(d)
    if not r: return ""
    hour = lambda t: clock(time.strptime(t, "%H:%M")).replace(":00 ", " ")
    return ("off" if r["level"] == "off" else f"at most {r['level']} Mbit/s") + (f", {hour(r['from'])} to {hour(r['to'])}" if r.get("from") else "") + ("" if day["limited"].get(d, {}).get("Internet") else " (not now)" if r.get("from") else "")

def period(which, day=None):
    """Start and end of a period, as local times. The same periods as in the dashboard."""
    m = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if which == "day": return day, day + timedelta(1)
    if which == "yesterday": return m - timedelta(1), m
    return {"today": m, "week": m - timedelta(6), "month": m.replace(day=1), "d30": m - timedelta(29)}[which], m + timedelta(1)

def dur(s):
    m = round(s / 60); return "under 1 min" if s < 60 else f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")

def clock(t, short=False): return (time.strftime("%I %p", t) if short else time.strftime("%I:%M %p", t)).lstrip("0")
def on(day): return f"{day:%a}, {day:%b} {day.day}"

class Reader(threading.Thread):
    """Gets what the open page needs, and gets it again when it is old. Runs beside the window, so that a slow answer never freezes it."""
    def __init__(self): super().__init__(daemon=True); self.need, self.out, self.stop, self.wake, self.at = [], queue.Queue(), False, threading.Event(), {}
    def run(self):
        while not self.stop:
            self.wake.clear(); pause = 1
            for path in list(self.need):
                if time.time() - self.at.get(path, 0) < (9.5 if path == "/api/live" else 300 if path.startswith("/api/days") else 60): continue
                try: self.out.put((path, get(path))); self.at[path] = time.time()
                except Exception as e: self.out.put((None, repr(e))); pause = 5; break           # whatever went wrong, say so in the panel and try again
            self.wake.wait(pause)

class Panel:
    def __init__(self):
        self.root = r = tk.Tk(); r.withdraw(); r.title("Home internet"); r.overrideredirect(True)
        self.s = r.winfo_fpixels("1i") / 96; self.got, self.error, self.closed, self.hits, self.past, self.did, self.skip, self.used = {}, "", False, [], [], None, False, time.time()
        self.at = dict(HOME); self.reader = Reader(); self.reader.need = self.paths()
        f = lambda n, bold=False: tk.font.Font(family="Segoe UI", size=-round(n * self.s), weight="bold" if bold else "normal")
        self.big, self.text, self.strong, self.small = f(26, True), f(13), f(13, True), f(11)
        self.c = c = tk.Canvas(r, highlightthickness=0, bd=0, width=self.px(WIDTH), height=self.px(HEIGHT)); c.pack()
        self.top, self.auto = tk.BooleanVar(value=bool(load().get("top"))), tk.BooleanVar()
        self.menu = m = tk.Menu(r, tearoff=0); m.add_command(label="Open the dashboard", command=self.browse)
        m.add_checkbutton(label="Keep on top of other windows", variable=self.top, command=lambda: (save(top=self.top.get()), self.place()))
        m.add_checkbutton(label="Start with Windows", variable=self.auto, command=lambda: set_starts(self.auto.get())); m.add_separator(); m.add_command(label="Close", command=self.close)
        for e, fn in (("<ButtonPress-1>", self.grab), ("<B1-Motion>", self.drag), ("<ButtonRelease-1>", self.drop), ("<Double-Button-1>", self.double), ("<Button-3>", self.ask), ("<Motion>", self.hover), ("<Leave>", self.hover), ("<MouseWheel>", self.wheel)): c.bind(e, fn)
        self.draw(); r.update_idletasks(); self.hwnd = u32.GetParent(r.winfo_id()) or r.winfo_id()
        old = load(); x, y = old.get("x"), old.get("y")
        if not all(isinstance(v, int) for v in (x, y)): x, y = r.winfo_screenwidth() - self.px(WIDTH + 16), self.px(16)
        self.x, self.y = self.inside(x, y); r.geometry(f"+{self.x}+{self.y}")
        # No taskbar button and no focus on a click
        u32.SetWindowLongPtrW(self.hwnd, -20, u32.GetWindowLongPtrW(self.hwnd, -20) | 0x80 | 0x08000000); self.hold()
        r.deiconify(); ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(w.HWND(self.hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4); self.place()
        self.reader.start(); self.tick()

    # ---------- the window ----------
    def hold(self):
        """The desktop owns the panel, so that "Show desktop" (Win+D) leaves it in place. A new Windows Explorer has a new desktop."""
        desk = u32.FindWindowW("Progman", None)
        if desk and u32.GetWindow(self.hwnd, 4) != desk: u32.SetWindowLongPtrW(self.hwnd, -8, desk)

    def px(self, n): return round(n * self.s)

    def inside(self, x, y):
        """The nearest place that is fully on a screen, also after a screen was unplugged."""
        class Info(ctypes.Structure): _fields_ = [("size", w.DWORD), ("all", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]
        i = Info(ctypes.sizeof(Info)); wide, high = self.px(WIDTH), self.px(HEIGHT)
        u32.GetMonitorInfoW(u32.MonitorFromPoint(w.POINT(x + wide // 2, y + high // 2), 2), ctypes.byref(i)); a = i.work
        return max(a.left, min(x, a.right - wide)), max(a.top, min(y, a.bottom - high))

    def place(self): u32.SetWindowPos(self.hwnd, -1 if self.top.get() else -2, 0, 0, 0, 0, 0x13); self.top.get() or u32.SetWindowPos(self.hwnd, 1, 0, 0, 0, 0, 0x13)

    # ---------- the mouse ----------
    def grab(self, e): self.from_, self.moved = (e.x_root, e.y_root, self.x, self.y), False
    def drag(self, e):
        dx, dy = e.x_root - self.from_[0], e.y_root - self.from_[1]; self.moved = self.moved or abs(dx) + abs(dy) > 5
        if self.moved: self.x, self.y = self.from_[2] + dx, self.from_[3] + dy; self.root.geometry(f"+{self.x}+{self.y}")
    def drop(self, e):
        skip, self.skip = self.skip, False
        if self.moved: self.x, self.y = self.inside(self.x, self.y); self.root.geometry(f"+{self.x}+{self.y}"); save(x=self.x, y=self.y)
        elif not skip:
            hit = self.under(e); self.did = hit and hit[1]
            if self.did: self.did()
        self.place()
    def double(self, e):
        """The second click of two must not press what the first one brought up. On an empty spot it opens the dashboard."""
        self.grab(e)
        if self.did is None and not (self.under(e) or [0, 0])[1]: self.browse()
        self.skip = self.did not in (self.earlier, self.later)
    def under(self, e): return next((h for h in reversed(self.hits) if h[0][0] <= e.x < h[0][2] and h[0][1] <= e.y < h[0][3]), None)
    def hover(self, e):
        self.used = time.time(); hit = self.under(e); self.c.delete("hover"); self.c.configure(cursor="hand2" if hit and hit[1] else "")
        if hit and hit[1]: self.c.tag_lower(self.c.create_rectangle(*hit[0], width=0, fill=self.k["hover"], tags="hover"))
        self.c.itemconfigure("tip", text=hit[2] if hit and hit[2] else self.tip)
    def wheel(self, e): self.used = time.time(); self.earlier() if e.delta > 0 else self.later()
    def earlier(self): self.scroll(-3)
    def later(self): self.scroll(3)
    def scroll(self, n):
        old = self.at["skip"]; self.at["skip"] = max(0, min(old + n, self.length - self.fits))
        if self.at["skip"] != old: self.draw()

    def ask(self, e):
        self.auto.set(starts()); self.root.focus_force()                       # without focus the menu would stay open after a click elsewhere
        try: self.menu.tk_popup(e.x_root, e.y_root)
        finally: self.menu.grab_release(); self.place()

    def browse(self): webbrowser.open(URL)
    def close(self): self.closed = True; self.reader.stop = True; self.reader.wake.set(); self.root.destroy()

    # ---------- going from page to page ----------
    def go(self, **to): self.past.append(dict(self.at)); self.at = {**self.at, "skip": 0, **to}; self.show()
    def back(self): self.at = self.past.pop() if self.past else dict(HOME); self.show()
    def tab(self, t): self.past = []; self.at = {**HOME, "tab": t, **({} if t == "overview" else {k: self.at[k] for k in ("period", "day")})}; self.show()
    def during(self, p, day=None): self.at = {**self.at, "period": p, "day": day, "skip": 0}; self.show()

    def paths(self):
        """What the open page needs from the dashboard."""
        a = self.at; t = a["tab"]; hours = lambda p, d=None: "from={}&to={}".format(*(int(-(-x.timestamp() // 3600)) for x in period(p, d)))
        h, plain = hours(a["period"], a["day"]), "&pfrom=0&pto=0&app="; data = f"/api/data?{h}{plain}"
        if t == "overview": return ["/api/live", f"/api/data?{hours('today')}{plain}"]
        if t == "devices": return [data, "/api/blocks"] if a["dev"] else [data]
        if t == "apps": return [data, f"/api/app?{h}{plain}{urllib.parse.quote(a['app'], safe='')}"] if a["app"] else [data]
        if t == "patterns": return [data, f"/api/days?offset={int(datetime.now().astimezone().utcoffset().total_seconds() // 60)}"]
        return [data, f"/api/sites?{h}" if t == "websites" else "/api/blocks"]

    def ready(self): return all(p in self.got for p in self.reader.need)

    def show(self):
        """Another page: at once if its figures are known, else when they arrive (or say so if that takes long)."""
        self.used = time.time(); self.reader.need = self.paths(); self.reader.wake.set(); at = self.at
        if self.ready(): self.draw()
        else: self.root.after(20, self.collect); self.root.after(400, lambda: self.at is at and not self.ready() and self.draw())

    def collect(self):
        new = False
        while not self.reader.out.empty():
            path, x = self.reader.out.get(); new = new or path is None or path in self.reader.need
            if path: self.got.pop(path, None); self.got[path] = x; self.error = ""
            else: self.error = x
        for p in [p for p in self.got if p not in self.reader.need][:-30]: del self.got[p]
        if new and (self.error or self.ready()): self.draw()
        if not self.ready() and not self.error: self.root.after(40, self.collect)
        return new

    def tick(self):
        if self.at["tab"] != "overview" and time.time() - self.used > 300: self.tab("overview")                 # left alone: back to the start page
        self.reader.need = self.paths()
        if self.collect():
            self.hold(); x, y = self.inside(self.x, self.y)
            if (x, y) != (self.x, self.y): self.root.geometry(f"+{x}+{y}"); self.x, self.y = x, y
        self.root.after(500, self.tick)

    # ---------- drawing ----------
    def fit(self, text, font, room):
        if font.measure(text) <= room: return text
        while text and font.measure(text + "…") > room: text = text[:-1]
        return text.rstrip() + "…"

    def put(self, x, y, text, font, color, anchor="w", go=None, tags=()):
        """Writes one line and tells how wide it is. go: what a click on it does."""
        p, n = self.px, font.measure(text); self.c.create_text(x, p(y), text=text, font=font, fill=self.k[color], anchor=anchor, tags=tags); x0 = x - n if anchor == "e" else x
        if go: self.hits.append(((x0 - p(5), p(y - 10), x0 + n + p(5), p(y + 10)), go, ""))
        return n

    def chart(self, base, high, values, tips=(), go=(), least=1, gap=1):
        c, p, wide = self.c, self.px, (self.right - self.left) / len(values); peak = max(max(values), least)
        for i, v in enumerate(values):
            a, b, h = round(self.left + i * wide), round(self.left + (i + 1) * wide), max(p(1), round(p(high) * v / peak))
            if tips or go: self.hits.append(((a, p(base - high - 2), b, p(base + 2)), go[i] if go else None, tips[i] if tips else ""))
            c.create_rectangle(a, p(base) - h, max(a + 1, b - p(gap)), p(base), width=0, fill=self.k["bar" if v > 0 else "idle"])

    def rows(self, y, items):
        """items: (label, note, value, share of the longest bar or None, click). As many as fit; the wheel or the arrows show the rest."""
        p, left, right, end = self.px, self.left, self.right, HEIGHT - 14; self.length, self.fits = len(items), int((end - y + 14) // 30)
        if self.length > self.fits: self.fits = int((end - y) // 30)
        first = self.at["skip"] = max(0, min(self.at["skip"], self.length - self.fits))
        for label, note, value, share, go in items[first:first + self.fits]:
            room = right - left - self.put(right, y, value, self.strong, "ink", "e") - p(8); full = self.small.measure(note)
            n = self.put(left, y, self.fit(label, self.text, max(room - full - p(7), room * .55) if note else room), self.text, "ink")
            if note: self.put(left + n + p(7), y, self.fit(note, self.small, room - n - p(7)), self.small, "soft")
            if share is not None: self.c.create_rectangle(left, p(y + 11), right, p(y + 14), width=0, fill=self.k["idle"]); self.c.create_rectangle(left, p(y + 11), left + max(p(2), round((right - left) * share)), p(y + 14), width=0, fill=self.k["bar"])
            if go: self.hits.append(((left - p(6), p(y - 12), right + p(6), p(y + 17)), go, ""))
            y += 30
        if self.length > self.fits:
            self.put(left, end, f"{first + 1}–{first + self.fits} of {self.length}", self.small, "soft")
            self.put(right, end, "Down ▼", self.small, "bar" if first + self.fits < self.length else "soft", "e", self.later); self.put(right - p(56), end, "Up ▲", self.small, "bar" if first else "soft", "e", self.earlier)
        return y

    def used_rows(self, pairs, label, go, note=lambda k: ""):
        most = max([v for _, v in pairs] + [1]); return [(label(k), note(k), size(v), v / most, (lambda k=k: go(k)) if go else None) for k, v in pairs]

    def draw(self):
        c, p = self.c, self.px; self.k = LIGHT if light() else DARK; c.delete("all"); c.configure(bg=self.k["bg"]); self.hits, self.tip, self.length, self.fits = [], "", 0, 0; self.left, self.right = p(PAD), p(WIDTH - PAD)
        live = self.got.get("/api/live"); late = self.at["tab"] == "overview" and live and live["last"] and live["now"] - live["last"] > 300
        note = "No answer from the server" if self.error else f"No new figures since {clock(time.localtime(live['last']))}" if late else ""
        self.put(self.left, 18, note or "Home internet", self.small, "warn" if note else "soft"); self.put(self.right, 18, "Open dashboard", self.small, "bar", "e", self.browse)
        names = [(t, t.capitalize()) for t in TABS]; free = (self.right - self.left - sum(self.small.measure(n) for _, n in names)) / (len(names) - 1); x = self.left
        for t, n in names:
            wide = self.small.measure(n); mine = t == self.at["tab"]; self.put(round(x), 40, n, self.small, "ink" if mine else "soft", go=lambda t=t: self.tab(t))
            if mine: c.create_rectangle(round(x), p(51), round(x) + wide, p(53), width=0, fill=self.k["bar"])
            x += wide + free
        c.create_line(self.left, p(53), self.right, p(53), fill=self.k["line"])
        if not self.ready(): return self.put(self.left, 76, "Loading…" if not self.error else "Trying again…", self.text, "soft")
        getattr(self, "page_" + self.at["tab"])(*(self.got[q] for q in self.reader.need))

    def periods(self):
        a = self.at
        if a["period"] == "day": return self.put(self.left, 70, f"{on(a['day'])}  ×", self.small, "bar", go=lambda: self.during("today"))
        x = self.left
        for k, n in PERIODS.items(): x += self.put(x, 70, n, self.small, "ink" if k == a["period"] else "soft", go=lambda k=k: self.during(k)) + self.px(14)

    def head(self, title, total=None):
        """Title of a page about one thing; a click on it goes back."""
        n = self.put(self.right, 93, size(total), self.strong, "ink", "e") if total is not None else 0
        self.put(self.left, 93, "‹  " + self.fit(title, self.strong, self.right - self.left - n - self.px(30)), self.strong, "ink", go=self.back)

    def when(self, base, hours):
        """Bars per hour for one day, or per day for a longer period. hours: [(hour since 1970, bytes)]"""
        a, b = period(self.at["period"], self.at["day"])
        if b - a <= timedelta(1, 7200): keys = [a + timedelta(hours=i) for i in range(24)]; key = lambda t: t.replace(minute=0); say = lambda k: clock(k.timetuple(), True)
        else: keys = [a + timedelta(i) for i in range((b - a).days)]; key = lambda t: t.replace(hour=0, minute=0); say = on
        got = dict(add((key(datetime.fromtimestamp(h * 3600)), v) for h, v in hours)); v = [got.get(k, 0) for k in keys]
        self.chart(base, 26, v, [f"{say(k)}: {size(x)}" for k, x in zip(keys, v)]); top = max(range(len(v)), key=v.__getitem__); self.tip = f"Most: {say(keys[top])}, {size(v[top])}" if v[top] else ""
        self.put(self.left, base + 10, self.tip, self.small, "soft", tags="tip")

    def page_overview(self, live, day):
        c, p, left, right = self.c, self.px, self.left, self.right; v = figures(live, day); old = bool(self.error or v["last"] and v["late"] > 300)
        x = left + self.put(left, 77, "–" if old else speed(v["down"]), self.big, "ink"); self.put(x + p(6), 82, "Mbit/s down" + ("" if old else f"  ·  {speed(v['up'])} up"), self.small, "soft"); self.put(right, 82, size(v["today"]) + " today", self.strong, "ink", "e")
        ago = lambda i: clock(time.localtime((live["now"] // 60 - 59 + i) * 60)); self.chart(130, 30, v["minutes"], [f"{ago(i)}: {speed(m)} Mbit/s" for i, m in enumerate(v["minutes"])], least=125000)
        self.tip = "Last hour"; self.put(left, 141, self.tip, self.small, "soft", tags="tip"); self.put(right, 141, f"at most {speed(max(v['minutes']))} Mbit/s", self.small, "soft", "e"); c.create_line(left, p(154), right, p(154), fill=self.k["line"]); y = 170
        most = max([r[2] for r in v["rows"]] + [1])
        for d, who, total, now, app in v["rows"]:
            room = right - left - self.put(right, y, size(total), self.strong, "ink", "e") - p(8); busy = now * 8 >= 1e5 and not old
            n = self.put(left, y, self.fit(who, self.text, room * (.5 if busy else 1)), self.text, "ink")
            if busy: much = f" {speed(now)} Mbit/s"; self.put(left + n + p(7), y, self.fit(app, self.small, room - n - p(7) - self.small.measure(much)) + much, self.small, "bar")
            c.create_rectangle(left, p(y + 11), right, p(y + 14), width=0, fill=self.k["idle"]); c.create_rectangle(left, p(y + 11), left + max(p(2), round((right - left) * total / most)), p(y + 14), width=0, fill=self.k["bar"])
            self.hits.append(((left - p(6), p(y - 12), right + p(6), p(y + 17)), lambda d=d: self.go(tab="devices", dev=d, period="today"), "")); y += 30
        if not v["rows"]: self.put(left, y, "Nothing used yet today", self.text, "soft")
        if v["more"][0] > 0: self.put(left, y - 1, f"{v['more'][0]} more device{'s' if v['more'][0] > 1 else ''}", self.small, "bar", go=lambda: self.tab("devices")); self.put(right, y - 1, size(v["more"][1]), self.small, "soft", "e")

    def page_devices(self, day, blocks=None):
        self.periods(); d, who = self.at["dev"], lambda k: name(day, k); level = lambda x: ", ".join(f"{a} {v}" for a, v in sorted(x.items(), reverse=True) if v != "none"); house = day["limit"].get("*", {})
        if not d:
            all_ = add((r[0], r[2] + r[3]) for r in day["rows"]); self.put(self.left, 93, self.fit("Limit for every device: " + (level(house) or "none"), self.small, self.right - self.left), self.small, "soft")
            return self.rows(114, self.used_rows(all_, who, lambda k: self.go(dev=k))) if all_ else self.nothing(114)
        mine = add((r[1], r[2] + r[3]) for r in day["rows"] if r[0] == d); self.head(who(d), sum(v for _, v in mine))
        net = restricted(day, d)
        shut = [w_ for w_, r in sorted(blocks["rules"].items()) if r.get(d, r.get("*", False))]; own = level({**house, **day["limit"].get(d, {})})
        self.put(self.left, 111, "This is the server itself" if d in day["me"] else "Limit: " + (own or "none"), self.small, "soft"); self.put(self.right, 111, "Websites  ›", self.small, "bar", "e", lambda: self.go(tab="websites", dev=d, app="", site=None)); y = 0
        if shut: self.put(self.left, 126, self.fit("Blocked: " + ", ".join(shut), self.small, self.right - self.left), self.small, "soft"); y = 14
        if net: self.put(self.left, 126 + y, self.fit("Internet " + net, self.small, self.right - self.left), self.small, "warn"); y += 14
        if not mine: return self.nothing(136 + y)
        self.when(150 + y, [(h, x + z) for h, e, x, z in day["hours"] if e == d]); self.rows(180 + y, self.used_rows(mine, str, lambda a: self.go(tab="apps", app=a, dev="")))

    def page_apps(self, day, one=None):
        self.periods(); a = self.at["app"]
        if not a:
            all_ = add((r[1], r[2] + r[3]) for r in day["rows"]); return self.rows(96, self.used_rows(all_, str, lambda k: self.go(app=k), lambda k: day["cat"].get(k, ""))) if all_ else self.nothing(96)
        who = add((r[0], r[2] + r[3]) for r in day["rows"] if r[1] == a); self.head(a, sum(v for _, v in who)); secs, best = {}, {}
        for d, _, lv, s in one["use"]: secs[d] = secs.get(d, 0) + s; best.setdefault(d, {}); best[d][lv] = best[d].get(lv, 0) + s
        def note(d):
            if not secs.get(d): return ""
            known = {k: s for k, s in best[d].items() if k >= 0}; q = one["levels"][max(known, key=known.get)] if one["video"] and known else ""
            return dur(secs[d]) + (f", {'mostly ' if len(known) > 1 else ''}{q[:1].lower() + q[1:]}" if q else "")
        self.put(self.left, 111, day["cat"].get(a, "") + (f", used for {dur(sum(secs.values()))}" if secs else ""), self.small, "soft")
        self.put(self.right, 111, "Websites  ›", self.small, "bar", "e", lambda: self.go(tab="websites", app=a, dev="", site=None))
        if not who: return self.nothing(136)
        self.when(150, [(h, x + z) for h, _, x, z in one["hours"]]); self.rows(180, self.used_rows(who, lambda d: name(day, d), lambda d: self.go(tab="devices", dev=d, app=""), note))

    def page_patterns(self, day, days):
        self.periods(); today = period("today")[0]; per = dict(add((r[0], r[3] + r[4]) for r in days["days"])); list_ = [today - timedelta(13 - i) for i in range(14)]
        v = [per.get((d - datetime(1970, 1, 1)).days, 0) for d in list_]; self.put(self.left, 95, "Last 14 days", self.strong, "ink"); self.put(self.right, 95, "click a day to see who", self.small, "soft", "e")
        self.chart(170, 58, v, [f"{on(d)}: {size(x)}" for d, x in zip(list_, v)], [lambda d=d: self.go(tab="devices", period="day", day=d) for d in list_], gap=4); wide = (self.right - self.left) / 14
        for i, d in enumerate(list_): self.c.create_text(round(self.left + (i + .5) * wide - self.px(2)), self.px(180), text=str(d.day), font=self.small, fill=self.k["soft"])
        a, b = period(self.at["period"], self.at["day"]); begin = max(a, datetime.fromtimestamp((day["first"] or 0) * 3600)); n = max(1, (min(b, datetime.now()) - begin.replace(hour=0, minute=0)).days + (min(b, datetime.now()) < b)); hour = [0] * 24
        for h, _, x, z in day["hours"]: hour[datetime.fromtimestamp(h * 3600).hour] += (x + z) / n
        say = lambda i: clock((2000, 1, 1, i, 0, 0, 0, 1, 0), True); self.put(self.left, 210, "By hour" if n == 1 else f"By hour, average of {n} days", self.strong, "ink"); self.chart(280, 52, hour, [f"{say(i)}: {size(x)}" for i, x in enumerate(hour)], gap=2)
        for i in (0, 6, 12, 18): self.put(round(self.left + i * (self.right - self.left) / 24), 290, say(i), self.small, "soft")
        top, night = max(range(24), key=hour.__getitem__), sum(hour[1:6]); self.tip = f"Busiest around {say(top)}, with {size(hour[top])}" if hour[top] else "Nothing used in this period"
        self.put(self.left, 316, self.tip, self.small, "soft", tags="tip"); self.put(self.left, 334, f"Between 1 and 6 AM: {size(night)}" + ("" if n == 1 else " a night"), self.small, "soft")

    def page_websites(self, day, web):
        self.periods(); d, a, s = (self.at[k] for k in ("dev", "app", "site")); shown = lambda x: x or "Connections without a name"; who = lambda k: name(day, k)
        if not web["on"] and not web["sites"]: return self.put(self.left, 96, "Websites are not being recorded", self.text, "soft")
        l = [r for r in web["sites"] if (not d or r[0] == d) and (not a or r[2] == a) and (a or s is not None or web["cat"].get(r[2]) != "Ads and trackers")]
        if s is not None:
            l = [r for r in l if r[1] == s]; self.head(shown(s), sum(r[3] + r[4] for r in l)); self.put(self.left, 111, l[0][2] if l else "", self.small, "soft"); last = {}
            for r in l: last[r[0]] = max(last.get(r[0], 0), r[6])
            stamp = lambda t: clock(time.localtime(t)) if t >= period("today")[0].timestamp() else on(datetime.fromtimestamp(t))
            return self.rows(134, self.used_rows(add((r[0], r[3] + r[4]) for r in l), who, lambda k: self.go(tab="devices", dev=k, app="", site=None), lambda k: "last " + stamp(last[k])))
        if d or a: self.head(who(d) if d else a, sum(r[3] + r[4] for r in l))
        first = {}
        for r in l: first.setdefault(r[1], r[2])
        y = 116 if d or a else 96; self.rows(y, self.used_rows(add((r[1], r[3] + r[4]) for r in l), shown, lambda k: self.go(site=k), lambda k: "" if a or first[k] == OTHER else first[k])) if l else self.nothing(y, "No websites recorded in this period")

    def page_blocking(self, day, b):
        rules = sorted(b["rules"].items()); y = 74; dev = [d for d in day["devices"] if d not in day["me"]]; items = [(name(day, d), "internet " + restricted(day, d), "", None, lambda d=d: self.go(tab="devices", dev=d)) for d in dev if restricted(day, d)]
        for what, r in rules:
            every, but = r.get("*", False), [name(day, d) for d in dev if not r.get(d, r.get("*", False))]; n = sum(x[2] for x in b["refused"] if x[0] == what)
            items.append((what, "every device" + (f", except {', '.join(but)}" if but else "") if every else ", ".join(name(day, d) for d in r if r[d]), f"{n:,}×" if n else "", None, None))
        self.put(self.left, y, "Blocked and restricted" if rules or items else "Nothing is blocked in the dashboard", self.strong, "ink"); self.put(self.right, y, "Change  ›", self.small, "bar", "e", self.browse)
        if rules: self.put(self.left, y + 17, "The number says how often it was stopped", self.small, "soft")
        if b["whole"]: self.put(self.left, y + 34, self.fit("Closed in the network settings: " + ", ".join(b["whole"]), self.small, self.right - self.left), self.small, "soft")
        self.rows(y + (58 if b["whole"] else 42), items)

    def nothing(self, y, text="Nothing used in this period"): self.put(self.left, y, text, self.text, "soft")

def ask():
    """The address of the dashboard, asked for once. Kept only if a dashboard answers there."""
    from tkinter import messagebox, simpledialog
    top = tk.Tk(); top.withdraw(); url = "http://"
    while True:
        url = simpledialog.askstring("Home internet widget", "Address of your dashboard, as you open it in the browser:", initialvalue=url, parent=top)
        if not url or url.strip() in ("", "http://"): top.destroy(); return ""
        url = url.strip().rstrip("/"); url = url if "://" in url else "http://" + url
        try:
            with OPEN.open(url + "/api/live", timeout=8) as r: json.load(r)
            save(url=url); top.destroy(); return url
        except (OSError, ValueError) as e: messagebox.showwarning("Home internet widget", f"No dashboard answers at {url}\n{e}\n\nIs Tailscale connected on this PC?", parent=top)

def main():
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateMutexW.restype = w.HANDLE; main.one = k.CreateMutexW(None, False, "HomeInternetWidget" + (os.path.basename(STATE) if "WIDGET_STATE" in os.environ else ""))
    if ctypes.get_last_error() == 183: return                                  # it is open already
    global URL
    URL = (URL or load().get("url") or ask()).rstrip("/")
    if not URL: return
    p = Panel(); p.root.mainloop(); p.reader.stop = True

if __name__ == "__main__": main()
