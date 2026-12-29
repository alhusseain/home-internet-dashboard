#!/usr/bin/env python3
"""Usage dashboard. Reads traffic.db, never changes it; names and settings are kept separately.
Answers only devices that connect through Tailscale, so only the owner's own devices can open it."""
import gzip, ipaddress, json, os, re, socket, sqlite3, sys, threading, time
from itertools import groupby
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import limits, stats
from apps import CATALOG, CATEGORY, OTHER, SHARED, SUFFIX, category, clean_site

DB = os.environ.get("TRAFFIC_DB", "/var/lib/homenet/traffic.db")
STATE = os.environ.get("STATE_DIRECTORY", ".")
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

def load(name, default):
    try:
        with open(os.path.join(STATE, name), encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return default

def save(name, value):
    p = os.path.join(STATE, name)
    with open(p + ".new", "w", encoding="utf-8") as f: json.dump(value, f)
    os.replace(p + ".new", p)


CHANGE = threading.Lock()
CLEARED = 20                                     # seconds, as in collector.py

class Reader:
    def __enter__(self): self.db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10); return self
    def __exit__(self, *a): self.db.close()
    def __call__(self, sql, *args): return self.db.execute(sql, args).fetchall()

def data(start, end, pstart, pend, only=""):
    """Everything for one period, plus totals of the period before it."""
    with Reader() as q:
        rows = q("select dev, app, sum(down), sum(up) from traffic where hour >= ? and hour < ? group by dev, app", start, end)
        prev = q("select dev, app, sum(down + up) from traffic where hour >= ? and hour < ? group by dev, app", pstart, pend)
        hours = q("select hour, dev, sum(down), sum(up) from traffic where hour >= ? and hour < ? and ? in ('', app) group by hour, dev", start, end, only)
        names = load("names.json", {})
        devices = {d: {"ip": ip, "seen": seen, "name": names.get(d, ""), "host": host or "", "first": first} for d, ip, seen, host, first in q("select dev, ip, seen, host, first from device")}
        first = q("select min(hour) from traffic")[0][0]
        placed = {}
        for d, a, level in q("select dev, app, level from limited"):
            if d in devices: placed.setdefault(d, {})[a] = level
    # "limit" is what was chosen, "limited" what is in place; the server itself (me) cannot be limited
    me = [d for d, x in devices.items() if x["host"] == socket.gethostname()]
    return {"rows": rows, "prev": prev, "hours": hours, "devices": devices, "first": first, "cat": {r[1]: category(r[1]) for r in rows + prev},
            "limit": limits.wanted(os.path.join(STATE, "limits.json")), "limited": placed, "levels": {k: v * 450 / 1e6 for k, v in limits.LEVELS.items()}, "me": me,
            "internet": limits.internet(os.path.join(STATE, "internet.json")), "speeds": [*limits.SPEEDS]}

def days(offset, count=62):
    """Per day, device and app. day = days since 1970 in the viewer's time zone."""
    cfg = load("settings.json", {})
    with Reader() as q:
        out = q("select (hour*3600+?)/86400 d, dev, app, sum(down), sum(up) from traffic where hour > ? group by d, dev, app", offset * 60, int(time.time() // 3600) - count * 24)
        since = q("select coalesce(sum(down + up), 0) from traffic where hour >= ?", cfg["base_hour"])[0][0] if cfg.get("base_hour") else 0
    return {"days": out, "settings": cfg, "since_base": since}

def one_app(app, start, end, pstart, pend):
    """Who used one app, when, for how long, and at what quality or pace."""
    with Reader() as q:
        hours = q("select hour, dev, down, up from traffic where app = ? and hour >= ? and hour < ?", app, start, end)
        prev = q("select dev, sum(down + up) from traffic where app = ? and hour >= ? and hour < ? group by dev", app, pstart, pend)
        rows = q("select dev, t, down, up, video, first, last, busy from slot where app = ? and t >= ? and t < ? order by dev, t", app, start * 3600, end * 3600)
        since = q("select min(t) from slot")[0][0]
        told = {(d, t // 60): lv for d, t, lv in q("select dev, t, level from quality where app = ? and t >= ? and t < ?", app, start * 3600, end * 3600)}
    return {"app": app, "hours": hours, "prev": prev, "since": since, **stats.report(rows, app, category(app), told)}

def websites(start, end, most=4000):
    """Per device and website: app, bytes, connections and the last time."""
    cfg = load("sites.json", {}); given = cfg.get("apps") or {}
    gone = [(x["site"], x["dev"], x["at"] + CLEARED) for x in cfg.get("clear") or []]          # taken off the list; the recorder deletes them within seconds
    with Reader() as q:
        rows = q("select dev, site, app, sum(down), sum(up), sum(visits), max(last) from site where hour >= ? and hour < ? " + "and not (site = ? and ? in ('', dev) and last <= ?) " * len(gone) +
                 "group by dev, site, app order by sum(down + up) desc limit ?", start, end, *(v for x in gone for v in x), most)
        since = q("select min(hour) from site")[0][0]
        done = [x for x in gone if x[2] + 40 < time.time() and not q("select 1 from site where site = ? and ? in ('', dev) and last <= ? limit 1", *x)]
    if done:                                                                                   # deleted: drop the note about it too
        with CHANGE:
            now = load("sites.json", {}); now["clear"] = [x for x in now.get("clear") or [] if (x["site"], x["dev"], x["at"] + CLEARED) not in done]
            if not now["clear"]: del now["clear"]
            save("sites.json", now)
    rows = [(d, s, given.get(s, a), *x) for d, s, a, *x in rows]
    return {"sites": rows, "since": since, "on": cfg.get("on") is not False, "given": given, "apps": sorted(CATEGORY), "cat": {r[2]: category(r[2]) for r in rows}}

WHOLE = "/etc/homenet-blocked"                     # closed for everyone by whole-house.sh, in the network settings

def blockable(text):
    """The app or website that is meant. An app's own website (reddit.com) means the app; ValueError if it is neither."""
    text = text.strip().lower(); names = {a.lower(): a for a in [*(load("sites.json", {}).get("apps") or {}).values(), *CATEGORY] if a != OTHER}
    if text in names: return names[text]
    near = [a for low, a in names.items() if len(text) > 2 and re.search(r"\b" + re.escape(text) + r"\b", low)]
    if len(near) == 1: return near[0]
    page = clean_site(re.sub(r"^[a-z]+://", "", text).split("/")[0].split(":")[0].removeprefix("www.")); a = SUFFIX.get(page)
    return a if a and a != OTHER and a not in SHARED and CATALOG[CATEGORY[a]][a].split()[0] == page else page

def blocking():
    """What is closed for which device, how often it was stopped, and what can be chosen."""
    with Reader() as q:
        try: refused = q("select what, dev, n, last from refused")
        except sqlite3.OperationalError: refused = []                                          # the recorder has not started yet
        sites = [r[0] for r in q("select site from site where site != '' group by site order by sum(down + up) desc limit 500")]
    try:
        with open(WHOLE, encoding="utf-8") as f: whole = f.read().split()
    except OSError: whole = []
    return {"rules": limits.blocks(os.path.join(STATE, "blocks.json")), "refused": refused, "whole": whole, "apps": sorted((a for a in CATEGORY if a != OTHER), key=str.lower), "sites": sites}

def app_times(start, end):
    """Seconds in use per app and device."""
    out = {}
    with Reader() as q:
        rows = q("select app, dev, t, down, up, video, first, last, busy from slot where t >= ? and t < ? and first is not null order by app, dev, t", start * 3600, end * 3600)
        since = q("select min(t) from slot")[0][0]
    for app, part in groupby(rows, key=lambda r: r[0]):
        for s in stats.used([r[1:] for r in part]):
            x = out.setdefault(app, {}); x[s["dev"]] = x.get(s["dev"], 0) + s["end"] - s["start"]
    return {"times": out, "since": since}

def live(window=30):
    now = int(time.time())
    with Reader() as q:
        speed = q("select dev, app, sum(down), sum(up) from live where t > ? group by dev, app", now - window)
        minutes = q("select t/60, dev, sum(down), sum(up) from live where t >= ? group by 1, 2", (now // 60 - 59) * 60)
        last = q("select max(t) from live")[0][0]
    return {"now": now, "last": last, "window": window, "speed": speed, "minutes": minutes}

def number(v, low, high):
    v = float(v)
    if not low <= v <= high: raise ValueError("out of range")
    return v


class Handler(BaseHTTPRequestHandler):
    hosts = set()
    def reply(self, code, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode()
        head = {"Content-Type": kind + "; charset=utf-8", "Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self' 'unsafe-inline'"}
        if len(body) > 1000 and "gzip" in (self.headers.get("Accept-Encoding") or ""): body = gzip.compress(body, 5); head["Content-Encoding"] = "gzip"
        head["Content-Length"] = str(len(body))
        self.send_response(code)
        for k, v in head.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def allowed(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
        if host in self.hosts or host.endswith(".ts.net"): return True
        self.reply(403, {"error": "wrong address"}); return False

    def do_GET(self):
        if not self.allowed(): return
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                with open(PAGE, "rb") as f: return self.reply(200, f.read(), "text/html")
            if u.path == "/api/data": return self.reply(200, data(int(q["from"]), int(q["to"]), int(q["pfrom"]), int(q["pto"]), q.get("app", "")))
            if u.path == "/api/days": return self.reply(200, days(int(number(q["offset"], -840, 840))))
            if u.path == "/api/live": return self.reply(200, live())
            if u.path == "/api/blocks": return self.reply(200, blocking())
            if u.path == "/api/apps": return self.reply(200, app_times(int(q["from"]), int(q["to"])))
            if u.path == "/api/sites": return self.reply(200, websites(int(q["from"]), int(q["to"])))
            if u.path == "/api/app": return self.reply(200, one_app(q["app"], int(q["from"]), int(q["to"]), int(q["pfrom"]), int(q["pto"])))
        except (KeyError, ValueError): return self.reply(400, {"error": "bad request"})
        except sqlite3.Error as e: return self.reply(503, {"error": str(e)})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed(): return
        if self.headers.get("Content-Type") != "application/json": return self.reply(404, {"error": "not found"})
        try:
            b = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 2000)))
            if self.path == "/api/name":
                known, dev, name = load("names.json", {}), str(b["dev"])[:40], str(b["name"]).strip()[:40]
                if name: known[dev] = name
                else: known.pop(dev, None)
                save("names.json", known)
            elif self.path == "/api/limit":
                dev, what = b["dev"], b.get("app", "YouTube"); every = dev == limits.ALL       # "*" = the default for every device
                reset = every and b.get("reset") is True; level = "" if reset else b["level"]    # reset: devices give up their own choice
                with Reader() as q:
                    if not isinstance(dev, str) or not (every or q("select 1 from device where dev = ?", dev)): raise ValueError("unknown device")
                if (level and level not in limits.LEVELS and (every or level != limits.NONE)) or what not in limits.APPS: raise ValueError("unknown level or app")
                with CHANGE:
                    now = limits.wanted(os.path.join(STATE, "limits.json"))
                    for d in ([d for d in now if d != limits.ALL] if reset else [dev]): now.setdefault(d, {}).pop(what, None)
                    if level: now[dev][what] = level
                    save("limits.json", {d: x for d, x in now.items() if x})
            elif self.path == "/api/internet":       # all internet of one device: off, slower, or "" for normal; always or between two times
                dev, level = b["dev"], b["level"]; rule = {"level": level}
                with Reader() as q: host = q("select coalesce(host, '') from device where dev = ?", dev) if isinstance(dev, str) else []
                if not host or host[0][0] == socket.gethostname(): raise ValueError("unknown device")
                if level not in ("", limits.OFF, *limits.SPEEDS): raise ValueError("unknown level")
                if b.get("from") or b.get("to"):
                    rule.update({k: time.strftime("%H:%M", time.strptime(b[k], "%H:%M")) for k in ("from", "to")}, zone=ZoneInfo(b["zone"]).key)
                    if rule["from"] == rule["to"]: raise ValueError("the same time twice")
                with CHANGE:
                    now = limits.internet(os.path.join(STATE, "internet.json")); now.pop(dev, None)
                    if level: now[dev] = rule
                    save("internet.json", now)
            elif self.path == "/api/block":          # close or open an app or website, for one device or for all ("*")
                dev, on, every = b["dev"], b["on"], b["dev"] == limits.ALL
                with Reader() as q: host = q("select coalesce(host, '') from device where dev = ?", dev) if isinstance(dev, str) else []
                if not isinstance(on, bool) or not (every or host and host[0][0] != socket.gethostname()): raise ValueError("unknown device")
                with CHANGE:
                    now = limits.blocks(os.path.join(STATE, "blocks.json")); what = b["what"] if b["what"] in now else blockable(b["what"]); rule = now.pop(what, {})
                    if every: rule = {limits.ALL: True} if on else {}
                    elif on == (rule.get(limits.ALL) is True): rule.pop(dev, None)              # the same as for every device
                    else: rule[dev] = on
                    if rule: now[what] = rule
                    if len(now) > 500: raise ValueError("too many")
                    save("blocks.json", now)
            elif self.path == "/api/sites":          # record websites or not; which app a website belongs to
                with CHANGE:
                    now = load("sites.json", {})
                    if "on" in b:
                        if not isinstance(b["on"], bool): raise ValueError("yes or no")
                        now["on"] = b["on"]
                    elif "clear" in b:           # take a website off the list, for one device or for all
                        page, dev, gone = b["clear"], b.get("dev", ""), now.get("clear") or []
                        if not (isinstance(page, str) and 0 < len(page) < 254 and isinstance(dev, str) and len(dev) < 41) or len(gone) > 200: raise ValueError("not a website")
                        now["clear"] = [x for x in gone if (x["site"], x["dev"]) != (page, dev)] + [{"site": page, "dev": dev, "at": int(time.time())}]
                    else:
                        page, name, given = clean_site(b["site"]), str(b["app"]).strip()[:40], now.setdefault("apps", {})
                        if name: given[page] = name
                        else: given.pop(page, None)
                        if len(given) > 2000: raise ValueError("too many")
                    save("sites.json", now)
            elif self.path == "/api/settings":
                new = {"allowance": number(b["allowance"], 0, 1e5), "renew": int(number(b["renew"], 1, 31))}
                if b.get("used") not in (None, ""): new |= {"base_gb": number(b["used"], 0, 1e5), "base_hour": int(time.time() // 3600)}
                else: new |= {k: v for k, v in load("settings.json", {}).items() if k.startswith("base_")}
                save("settings.json", new)
            else: return self.reply(404, {"error": "not found"})
        except (ValueError, KeyError, TypeError, AttributeError): return self.reply(400, {"error": "bad request"})
        except sqlite3.Error as e: return self.reply(503, {"error": str(e)})
        self.reply(200, {"ok": True})

    def log_message(self, *a): pass


class Server(ThreadingHTTPServer):
    """Home devices use the server as their gateway, so their packets can reach its Tailscale address
    as well. Listening on that address is therefore not enough: check where each visitor comes from."""
    def verify_request(self, request, client):
        ip = ipaddress.ip_address(client[0])
        return ip in ipaddress.ip_network("100.64.0.0/10") or ip.is_loopback


class Forward(BaseHTTPRequestHandler):
    """On the home network the server's name leads here. Shows nothing, only points to the private address."""
    target = ""
    def do_GET(self):
        self.send_response(302); self.send_header("Location", self.target); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", "0"); self.end_headers()
    do_HEAD = do_GET
    def log_message(self, *a): pass

class HomeServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    def __init__(self, card, port):
        super().__init__(("::", port), Forward, bind_and_activate=False)
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, card.encode())
        self.server_bind(); self.server_activate()

def forward_home(name, port):
    Forward.target = f"http://{name}/"
    for card in filter(None, (os.environ.get("LAN_CARD"), os.environ.get("WIFI_CARD"))):
        try: threading.Thread(target=HomeServer(card, port).serve_forever, daemon=True).start()
        except OSError as e: print("no forwarding on", card, e, file=sys.stderr, flush=True)


if __name__ == "__main__":
    addr, port = sys.argv[1], int(sys.argv[2])
    Handler.hosts = {addr, os.uname().nodename.lower() if hasattr(os, "uname") else "localhost", "localhost"}
    if len(sys.argv) > 3: Handler.hosts |= {sys.argv[3].lower(), sys.argv[3].lower().split(".")[0]}; forward_home(sys.argv[3], int(os.environ.get("HOME_PORT", 80)))
    Server((addr, port), Handler).serve_forever()
